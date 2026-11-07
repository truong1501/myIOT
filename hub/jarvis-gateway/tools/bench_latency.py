"""Measure STT -> LLM -> TTS latency for Vietnamese. Keys come from ~/.jarvis.env.

Usage: python tools/bench_latency.py [--rounds 3] [--llm-only] [--speech soniox|openai] [--providers openai,gemini]
Results and sample audio are written to tools/results/ (gitignored).
"""
import argparse
import array
import asyncio
import json
import os
import re
import statistics
import time
import wave
import base64
from pathlib import Path

import httpx
import websockets

ENV_FILE = Path.home() / ".jarvis.env"
RESULTS = Path(__file__).parent / "results"
RATE = 16000
FRAME_BYTES = RATE * 2 // 50  # 20 ms of 16-bit mono
SILENCE_THRESHOLD = 300

TTS_URL = "wss://tts-rt.soniox.com/tts-websocket"
STT_URL = "wss://stt-rt.soniox.com/transcribe-websocket"
TTS_MODEL = "tts-rt-v2"
STT_MODEL = "stt-rt-v5"
VOICE = "Adrian"

OPENAI_RATE = 24000
OPENAI_TTS = "gpt-4o-mini-tts"
OPENAI_VOICE = "marin"
OPENAI_STT = "gpt-live-transcribe"
VAD_SILENCE = 0.4  # seconds of silence a client VAD waits before committing

LLM_MODELS = [
    ("openai", "gpt-5.4-mini"),
    ("openai", "gpt-5.4-nano"),
    ("gemini", "gemini-3.8-flash"),
    ("gemini", "gemini-3.5-flash-lite"),
]

SYSTEM = "Bạn là trợ lý giọng nói. Trả lời bằng tiếng Việt, tối đa hai câu ngắn, không dùng markdown."
PHRASES = [
    "Tại sao nước hồ cá lại bị đục?",
    "Nhiệt độ bao nhiêu là phù hợp cho cá bảy màu?",
    "Bao lâu thì nên thay nước cho hồ cá một lần?",
    "Hãy giải thích ngắn gọn Wi-Fi là gì.",
    "Kể cho tôi một sự thật thú vị về đại dương.",
]
SENTENCE_END = re.compile(r"[.!?:\n]")


def load_env():
    env = {}
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            name, value = line.split("=", 1)
            env[name.strip()] = value.strip().strip('"')
    return env


def wav_payload(data):
    """Return PCM after the data chunk; streamed WAV headers may carry bogus sizes."""
    pos = data.find(b"data")
    return data[pos + 8:] if pos >= 0 else data


async def tts_stream(ws, text, stream_id):
    """Send one sentence on an open connection. Returns (seconds to first audio, audio)."""
    await ws.send(json.dumps({
        "model": TTS_MODEL, "language": "vi", "voice": VOICE,
        "audio_format": "wav", "sample_rate": RATE, "stream_id": stream_id,
    }))
    start = time.perf_counter()
    await ws.send(json.dumps({"text": text, "text_end": True, "stream_id": stream_id}))
    first, audio = None, bytearray()
    while True:
        msg = json.loads(await ws.recv())
        if msg.get("error_code"):
            raise RuntimeError(f"TTS: {msg.get('error_type')}: {msg.get('error_message')}")
        if msg.get("audio"):
            first = first or time.perf_counter() - start
            audio += base64.b64decode(msg["audio"])
        if msg.get("terminated"):
            return first, wav_payload(bytes(audio))


def tts_connect(env):
    return websockets.connect(
        TTS_URL, additional_headers={"Authorization": f"Bearer {env['SONIOX_API_KEY']}"}, max_size=None)


def save_wav(path, pcm, rate=RATE):
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes(pcm)


def speech_end_seconds(pcm, rate=RATE):
    """Time of the last sample above the silence threshold."""
    samples = array.array("h", pcm[: len(pcm) // 2 * 2])
    for i in range(len(samples) - 1, -1, -1):
        if abs(samples[i]) > SILENCE_THRESHOLD:
            return i / rate
    return len(samples) / rate


async def openai_tts_once(client, env, text):
    """Returns (seconds to first audio, PCM at OPENAI_RATE)."""
    start = time.perf_counter()
    first, audio = None, bytearray()
    async with client.stream(
        "POST", "https://api.openai.com/v1/audio/speech",
        headers={"Authorization": f"Bearer {env['OPENAI_API_KEY']}"},
        json={"model": OPENAI_TTS, "voice": OPENAI_VOICE, "input": text, "response_format": "pcm",
              "instructions": "Đọc bằng tiếng Việt tự nhiên, rõ ràng, thân thiện."},
    ) as resp:
        if resp.status_code != 200:
            detail = (await resp.aread()).decode("utf-8", "replace")[:300]
            raise RuntimeError(f"TTS HTTP {resp.status_code}: {detail}")
        async for chunk in resp.aiter_bytes():
            first = first or time.perf_counter() - start
            audio += chunk
    return first, bytes(audio)


async def openai_stt_once(env, pcm):
    """Stream PCM in real time, commit after a simulated client VAD wait.

    Returns (seconds from end of speech to final transcript, including the VAD wait; transcript).
    """
    speech_end = speech_end_seconds(pcm, OPENAI_RATE)
    frame = OPENAI_RATE * 2 // 50
    stop = int((speech_end + VAD_SILENCE) * OPENAI_RATE) * 2
    audio = (pcm + b"\0" * (OPENAI_RATE * 2))[:stop]
    async with websockets.connect(
        "wss://api.openai.com/v1/realtime?intent=transcription",
        additional_headers={"Authorization": f"Bearer {env['OPENAI_API_KEY']}"}, max_size=None) as ws:
        await ws.send(json.dumps({"type": "session.update", "session": {"type": "transcription", "audio": {"input": {
            "format": {"type": "audio/pcm", "rate": OPENAI_RATE},
            "transcription": {"model": OPENAI_STT, "languages": ["vi"]},
            "turn_detection": None,
        }}}}))
        start = time.perf_counter()

        async def sender():
            for i in range(0, len(audio), frame):
                await ws.send(json.dumps({
                    "type": "input_audio_buffer.append",
                    "audio": base64.b64encode(audio[i:i + frame]).decode(),
                }))
                await asyncio.sleep(max(0, start + (i + frame) / (OPENAI_RATE * 2) - time.perf_counter()))
            await ws.send(json.dumps({"type": "input_audio_buffer.commit"}))

        task = asyncio.create_task(sender())
        try:
            async with asyncio.timeout(len(audio) / (OPENAI_RATE * 2) + 20):
                async for raw in ws:
                    msg = json.loads(raw)
                    kind = msg.get("type")
                    if kind in ("error", "conversation.item.input_audio_transcription.failed"):
                        raise RuntimeError(f"STT: {json.dumps(msg, ensure_ascii=False)[:300]}")
                    if kind == "conversation.item.input_audio_transcription.completed":
                        return time.perf_counter() - start - speech_end, msg["transcript"].strip()
        finally:
            task.cancel()
    return None, ""


async def openai_speech(env, report, rounds):
    async with httpx.AsyncClient(timeout=30) as client:
        print("TTS: reused HTTP connection")
        clips = []
        await openai_tts_once(client, env, "Xin chào.")  # warm up the connection
        for i, phrase in enumerate(PHRASES):
            seconds, pcm = await openai_tts_once(client, env, phrase)
            report["tts_warm"].append(seconds)
            clips.append(pcm)
            save_wav(RESULTS / f"openai_tts_sample_{i}.wav", pcm, OPENAI_RATE)
            print(f"  {seconds:.3f}s  {phrase}")

    print("TTS: new connection each time")
    for i in range(rounds):
        async with httpx.AsyncClient(timeout=30) as client:
            seconds, _ = await openai_tts_once(client, env, PHRASES[i % len(PHRASES)])
        report["tts_cold"].append(seconds)

    print(f"STT: streaming test speech in real time, VAD wait {VAD_SILENCE}s")
    for phrase, pcm in zip(PHRASES, clips):
        seconds, text = await openai_stt_once(env, pcm)
        report["stt"].append(seconds)
        report["samples"].append({"said": phrase, "heard": text})
        print(f"  {seconds if seconds is None else round(seconds, 3)}s  {text}")


async def stt_once(env, pcm):
    """Stream PCM in real time. Returns (seconds from end of speech to endpoint, transcript)."""
    speech_end = speech_end_seconds(pcm)
    padded = pcm + b"\0" * (RATE * 2 * 4)  # 4 s of silence so the endpoint can trigger
    async with websockets.connect(
        STT_URL, additional_headers={"Authorization": f"Bearer {env['SONIOX_API_KEY']}"}) as ws:
        await ws.send(json.dumps({
            "model": STT_MODEL, "audio_format": "pcm_s16le", "sample_rate": RATE, "num_channels": 1,
            "language_hints": ["vi"], "enable_endpoint_detection": True, "max_endpoint_delay_ms": 500,
        }))
        start = time.perf_counter()

        async def sender():
            for i in range(0, len(padded), FRAME_BYTES):
                await ws.send(padded[i:i + FRAME_BYTES])
                await asyncio.sleep(max(0, start + (i + FRAME_BYTES) / (RATE * 2) - time.perf_counter()))
            await ws.send("")

        task = asyncio.create_task(sender())
        text = ""
        try:
            async for raw in ws:
                msg = json.loads(raw)
                if msg.get("error_code"):
                    raise RuntimeError(f"STT: {msg.get('error_type')}: {msg.get('error_message')}")
                for token in msg.get("tokens", []):
                    if token["text"] == "<end>":
                        return time.perf_counter() - start - speech_end, text.strip()
                    if token.get("is_final"):
                        text += token["text"]
                if msg.get("finished"):
                    return None, text.strip()
        finally:
            task.cancel()
    return None, text.strip()


def openai_request(env, model, prompt):
    return "https://api.openai.com/v1/chat/completions", {"Authorization": f"Bearer {env['OPENAI_API_KEY']}"}, {
        "model": model, "stream": True, "max_completion_tokens": 300,
        "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}],
    }


def gemini_request(env, model, prompt):
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:streamGenerateContent?alt=sse"
    return url, {"x-goog-api-key": env["GEMINI_API_KEY"]}, {
        "systemInstruction": {"parts": [{"text": SYSTEM}]},
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"maxOutputTokens": 300, "thinkingConfig": {"thinkingLevel": "minimal"}},
    }


def delta_text(provider, event):
    if provider == "openai":
        choices = event.get("choices") or [{}]
        return choices[0].get("delta", {}).get("content") or ""
    candidates = event.get("candidates") or [{}]
    parts = candidates[0].get("content", {}).get("parts", [])
    return "".join(p.get("text", "") for p in parts if not p.get("thought"))


async def llm_once(client, env, provider, model, prompt):
    """Returns (first token s, first sentence s, full reply)."""
    build = openai_request if provider == "openai" else gemini_request
    url, headers, body = build(env, model, prompt)
    start = time.perf_counter()
    first = sentence = None
    text = ""
    async with client.stream("POST", url, headers=headers, json=body) as resp:
        if resp.status_code != 200:
            detail = (await resp.aread()).decode("utf-8", "replace")[:300]
            raise RuntimeError(f"HTTP {resp.status_code}: {detail}")
        async for line in resp.aiter_lines():
            if not line.startswith("data:") or line.endswith("[DONE]"):
                continue
            chunk = delta_text(provider, json.loads(line[5:]))
            if chunk:
                first = first or time.perf_counter() - start
                text += chunk
                if sentence is None and SENTENCE_END.search(text):
                    sentence = time.perf_counter() - start
    return first, sentence or time.perf_counter() - start, text


def summary(values):
    values = [v for v in values if v is not None]
    if not values:
        return None
    return {"n": len(values), "median": round(statistics.median(values), 3), "max": round(max(values), 3)}


async def main(rounds, llm_only, speech, providers):
    env = load_env()
    RESULTS.mkdir(exist_ok=True)
    report = {"tts_warm": [], "tts_cold": [], "stt": [], "llm": {}, "samples": []}

    if speech == "openai" and not llm_only:
        await openai_speech(env, report, rounds)
    elif not llm_only:
        print("TTS: generating test speech on one open connection")
        clips = []
        async with tts_connect(env) as ws:
            for i, phrase in enumerate(PHRASES):
                seconds, pcm = await tts_stream(ws, phrase, f"phrase-{i}")
                report["tts_warm"].append(seconds)
                clips.append(pcm)
                save_wav(RESULTS / f"tts_sample_{i}.wav", pcm)
                print(f"  {seconds:.3f}s  {phrase}")

        print("TTS: new connection each time")
        for i in range(rounds):
            start = time.perf_counter()
            async with tts_connect(env) as ws:
                await tts_stream(ws, PHRASES[i % len(PHRASES)], "cold")
            report["tts_cold"].append(time.perf_counter() - start)

        print("STT: streaming test speech in real time")
        for phrase, pcm in zip(PHRASES, clips):
            seconds, text = await stt_once(env, pcm)
            report["stt"].append(seconds)
            report["samples"].append({"said": phrase, "heard": text})
            print(f"  {seconds if seconds is None else round(seconds, 3)}s  {text}")

    async with httpx.AsyncClient(timeout=30) as client:
        for provider, model in LLM_MODELS:
            if provider not in providers:
                continue
            name = f"{provider}/{model}"
            entry = {"first_token": [], "first_sentence": [], "errors": [], "replies": []}
            report["llm"][name] = entry
            print(f"LLM: {name}")
            for i in range(rounds):
                prompt = PHRASES[i % len(PHRASES)]
                try:
                    first, sentence, text = await llm_once(client, env, provider, model, prompt)
                    entry["first_token"].append(first)
                    entry["first_sentence"].append(sentence)
                    entry["replies"].append(text)
                    print(f"  token {first:.3f}s  sentence {sentence:.3f}s")
                except Exception as e:
                    entry["errors"].append(str(e))
                    print(f"  ERROR {e}")

    stt = summary(report["stt"])
    tts = summary(report["tts_warm"])
    print("\n=== Medians (seconds) ===")
    print(f"STT end of speech -> endpoint: {stt}")
    print(f"TTS first audio, open connection: {tts}")
    print(f"TTS first audio incl. connecting: {summary(report['tts_cold'])}")
    for name, entry in report["llm"].items():
        sentence = summary(entry["first_sentence"])
        total = None
        if stt and tts and sentence:
            total = round(stt["median"] + sentence["median"] + tts["median"], 3)
        print(f"{name}: token {summary(entry['first_token'])}, sentence {sentence}, "
              f"errors {len(entry['errors'])}, end of speech -> first audio {total}")

    (RESULTS / "latency.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--llm-only", action="store_true")
    parser.add_argument("--speech", choices=["soniox", "openai"], default="soniox")
    parser.add_argument("--providers", default="openai,gemini")
    args = parser.parse_args()
    asyncio.run(main(args.rounds, args.llm_only, args.speech, args.providers.split(",")))
