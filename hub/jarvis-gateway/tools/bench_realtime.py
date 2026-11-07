"""Measure OpenAI Realtime speech-to-speech latency using the WAV samples from bench_latency.py.

Usage: python tests/bench_latency.py --speech openai --providers openai   (creates the samples)
       python tests/bench_realtime.py
"""
import asyncio
import base64
import json
import statistics
import time
import wave

import websockets

from bench_latency import OPENAI_RATE, OPENAI_VOICE, PHRASES, RESULTS, SYSTEM, VAD_SILENCE, load_env, save_wav, speech_end_seconds

MODELS = [("gpt-realtime-2.1-mini", "low"), ("gpt-realtime-mini", None)]
FRAME = OPENAI_RATE * 2 // 50
TRAILING_SILENCE = 5  # seconds of silence sent so server VAD can trigger
INSTRUCTIONS = (SYSTEM + " Người dùng luôn nói tiếng Việt. Chỉ trả lời đúng câu vừa nghe."
                " Nếu không nghe rõ, hãy hỏi lại, không tự đoán nội dung.")


def session_config(effort):
    session = {
        "type": "realtime",
        "output_modalities": ["audio"],
        "instructions": INSTRUCTIONS,
        "audio": {
            "input": {
                "format": {"type": "audio/pcm", "rate": OPENAI_RATE},
                "turn_detection": {"type": "server_vad", "silence_duration_ms": int(VAD_SILENCE * 1000),
                                   "create_response": True},
            },
            "output": {"format": {"type": "audio/pcm", "rate": OPENAI_RATE}, "voice": OPENAI_VOICE},
        },
    }
    if effort:
        session["reasoning"] = {"effort": effort}
    return session


async def run_once(env, model, effort, pcm, out_path):
    """Returns timings in seconds from end of speech, the spoken transcript and token usage."""
    speech_end = speech_end_seconds(pcm, OPENAI_RATE)
    audio = pcm + b"\0" * (OPENAI_RATE * 2 * TRAILING_SILENCE)
    connect_start = time.perf_counter()
    async with websockets.connect(
        f"wss://api.openai.com/v1/realtime?model={model}",
        additional_headers={"Authorization": f"Bearer {env['OPENAI_API_KEY']}"}, max_size=None) as ws:
        await ws.send(json.dumps({"type": "session.update", "session": session_config(effort)}))
        connect = time.perf_counter() - connect_start
        start = time.perf_counter()

        async def sender():
            for i in range(0, len(audio), FRAME):
                await ws.send(json.dumps({
                    "type": "input_audio_buffer.append",
                    "audio": base64.b64encode(audio[i:i + FRAME]).decode(),
                }))
                await asyncio.sleep(max(0, start + (i + FRAME) / (OPENAI_RATE * 2) - time.perf_counter()))

        task = asyncio.create_task(sender())
        result = {"connect": connect, "vad": None, "first_audio": None, "transcript": "", "usage": None}
        output = bytearray()
        try:
            async with asyncio.timeout(len(audio) / (OPENAI_RATE * 2) + 20):
                async for raw in ws:
                    msg = json.loads(raw)
                    kind = msg.get("type")
                    now = time.perf_counter() - start - speech_end
                    if kind == "error":
                        raise RuntimeError(json.dumps(msg, ensure_ascii=False)[:400])
                    if kind == "input_audio_buffer.speech_stopped" and result["vad"] is None:
                        result["vad"] = now
                    elif kind == "response.output_audio.delta":
                        if result["first_audio"] is None:
                            result["first_audio"] = now
                        output += base64.b64decode(msg["delta"])
                    elif kind == "response.output_audio_transcript.delta":
                        result["transcript"] += msg["delta"]
                    elif kind == "response.done":
                        result["usage"] = msg["response"].get("usage")
                        break
        finally:
            task.cancel()
    save_wav(out_path, bytes(output), OPENAI_RATE)
    return result


async def main():
    env = load_env()
    clips = []
    for i in range(len(PHRASES)):
        with wave.open(str(RESULTS / f"openai_tts_sample_{i}.wav"), "rb") as f:
            clips.append(f.readframes(f.getnframes()))

    report = {}
    for model, effort in MODELS:
        print(f"== {model} effort={effort}")
        runs = []
        for i, (phrase, pcm) in enumerate(zip(PHRASES, clips)):
            try:
                run = await run_once(env, model, effort, pcm, RESULTS / f"realtime_{model}_{i}.wav")
            except Exception as e:
                print(f"  ERROR {e}")
                runs.append({"error": str(e)})
                continue
            runs.append(run)
            print(f"  first audio {run['first_audio']:.3f}s  vad {run['vad']:.3f}s  connect {run['connect']:.3f}s  "
                  f"{run['transcript'][:80]}")
        report[model] = runs
        good = [r["first_audio"] for r in runs if r.get("first_audio") is not None]
        if good:
            print(f"  median first audio {statistics.median(good):.3f}s, max {max(good):.3f}s, n={len(good)}")
    (RESULTS / "realtime.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    asyncio.run(main())
