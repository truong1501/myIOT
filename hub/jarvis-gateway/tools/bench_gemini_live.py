"""Measure Gemini Live with a real recording and read-only tools. Costs a little Gemini credit.

Usage: python tools/bench_gemini_live.py ../../_archive/Recording.m4a [--rounds 5] [--model gemini-3.8-live]
"""
import argparse
import asyncio
import base64
import json
import statistics
import sys
import time
from pathlib import Path

import av
import httpx
import websockets

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "gateway"))
from main import load_config, load_env
from tools import Tools

from bench_latency import RESULTS, save_wav, speech_end_seconds

URL = "wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"
INPUT_RATE = 16000
OUTPUT_RATE = 24000
FRAME = INPUT_RATE * 2 // 50
TRAILING_SILENCE = 6
READ_ONLY = {"get_device_state", "get_gold_price", "get_weather"}  # never control devices from a benchmark
QUESTIONS = [
    "Nhiệt độ nước hồ cá bây giờ là bao nhiêu?",
    "Giá vàng SJC hôm nay mua vào bán ra bao nhiêu?",
    "Thời tiết Hà Nội ngày mai thế nào?",
    "Tìm trên mạng xem cây thủy sinh trân châu ngọc trai hợp với nhiệt độ nước bao nhiêu?",
    "Rong đuôi chó trong hồ thủy sinh cần chăm sóc thế nào?",
    "Tin công nghệ nổi bật hôm nay là gì?",
]


def decode(path):
    resampler = av.AudioResampler(format="s16", layout="mono", rate=INPUT_RATE)
    pcm = bytearray()
    with av.open(str(path)) as container:
        for frame in container.decode(audio=0):
            for out in resampler.resample(frame):
                pcm += bytes(out.planes[0])[: out.samples * 2]
    return bytes(pcm)


def setup_message(model, config, tools):
    declarations = [
        {"name": t["name"], "description": t["description"], "parameters": t["parameters"]}
        for t in tools.definitions() if t["name"] in READ_ONLY
    ]
    return {"setup": {
        "model": f"models/{model}",
        "generationConfig": {"responseModalities": ["AUDIO"]},
        "systemInstruction": {"parts": [{"text": f"{config['instructions']}\n{tools.device_prompt()}"}]},
        "tools": [{"googleSearch": {}}, {"functionDeclarations": declarations}],
        "inputAudioTranscription": {},
        "outputAudioTranscription": {},
    }}


async def turn(ws, tools, start, result):
    """Read one model turn, answering tool calls along the way."""
    async for raw in ws:
        msg = json.loads(raw)
        now = time.perf_counter() - start
        if "usageMetadata" in msg:
            result["usage"] = msg["usageMetadata"]
        if "toolCall" in msg:
            responses = []
            for call in msg["toolCall"]["functionCalls"]:
                result["tools"].append(call["name"])
                output = await tools.call(call["name"], json.dumps(call.get("args") or {}))
                result["tool_output"].append(output[:160])
                responses.append({"id": call.get("id"), "name": call["name"], "response": {"output": json.loads(output)}})
            await ws.send(json.dumps({"toolResponse": {"functionResponses": responses}}))
        content = msg.get("serverContent")
        if not content:
            continue
        if content.get("inputTranscription", {}).get("text"):
            result["heard"] += content["inputTranscription"]["text"]
        if content.get("outputTranscription", {}).get("text"):
            result["said"] += content["outputTranscription"]["text"]
        for part in content.get("modelTurn", {}).get("parts", []):
            if "inlineData" in part:
                result["first_audio"] = result["first_audio"] if result["first_audio"] is not None else now
                result["audio"] += base64.b64decode(part["inlineData"]["data"])
            if part.get("executableCode") or part.get("groundingMetadata"):
                result["tools"].append("googleSearch")
        if content.get("groundingMetadata"):
            result["tools"].append("googleSearch")
        # A turn can complete right after a tool call, before the spoken answer starts.
        if content.get("turnComplete") and (result["audio"] or not result["tools"]):
            return


def new_result():
    return {"heard": "", "said": "", "first_audio": None, "tools": [], "tool_output": [], "usage": None, "audio": bytearray()}


async def connect(env, model, config, tools):
    ws = await websockets.connect(URL, additional_headers={"x-goog-api-key": env["GEMINI_API_KEY"]}, max_size=None)
    await ws.send(json.dumps(setup_message(model, config, tools)))
    reply = json.loads(await asyncio.wait_for(ws.recv(), 15))
    if "setupComplete" not in reply:
        raise RuntimeError(str(reply)[:300])
    return ws


async def voice_round(env, model, config, tools, pcm):
    speech_end = speech_end_seconds(pcm, INPUT_RATE)
    audio = pcm + b"\0" * (INPUT_RATE * 2 * TRAILING_SILENCE)
    connect_start = time.perf_counter()
    ws = await connect(env, model, config, tools)
    connect_time = time.perf_counter() - connect_start
    result = new_result()
    start = time.perf_counter()

    async def sender():
        for i in range(0, len(audio), FRAME):
            await ws.send(json.dumps({"realtimeInput": {"audio": {
                "data": base64.b64encode(audio[i:i + FRAME]).decode(), "mimeType": f"audio/pcm;rate={INPUT_RATE}"}}}))
            await asyncio.sleep(max(0, start + (i + FRAME) / (INPUT_RATE * 2) - time.perf_counter()))

    task = asyncio.create_task(sender())
    try:
        await asyncio.wait_for(turn(ws, tools, start + speech_end, result), TRAILING_SILENCE + speech_end + 25)
    finally:
        task.cancel()
        await ws.close()
    result["connect"] = connect_time
    return result


async def text_round(env, model, config, tools, question):
    ws = await connect(env, model, config, tools)
    result = new_result()
    start = time.perf_counter()
    await ws.send(json.dumps({"realtimeInput": {"text": question}}))
    try:
        await asyncio.wait_for(turn(ws, tools, start, result), 45)
        result["total"] = time.perf_counter() - start
    finally:
        await ws.close()
    return result


def input_tokens(result):
    return (result["usage"] or {}).get("totalTokenCount")


async def main(args):
    env = load_env()
    config = load_config()
    RESULTS.mkdir(exist_ok=True)
    pcm = decode(args.path)
    async with httpx.AsyncClient(timeout=20) as http_client:
        tools = Tools(config, env, http_client)
        print(f"== voice, {args.model}, {args.rounds} rounds")
        firsts = []
        for i in range(args.rounds):
            try:
                r = await voice_round(env, args.model, config, tools, pcm)
            except Exception as e:
                print(f"  ERROR {type(e).__name__}: {str(e)[:300]}")
                continue
            if r["first_audio"] is not None:
                firsts.append(r["first_audio"])
            save_wav(RESULTS / f"gemini_voice_{i}.wav", bytes(r["audio"]), OUTPUT_RATE)
            print(f"  first audio {r['first_audio']}s, connect {r['connect']:.2f}s, tokens {input_tokens(r)}")
            print(f"    nghe: {r['heard']}\n    nói: {r['said'][:220]}")
        if firsts:
            print(f"  median {statistics.median(firsts):.3f}s, max {max(firsts):.3f}s")

        print("== text, tools")
        for question in QUESTIONS:
            try:
                r = await text_round(env, args.model, config, tools, question)
            except Exception as e:
                print(f"  ERROR {question}: {type(e).__name__}: {str(e)[:300]}")
                continue
            print(f"HỎI: {question}\n  first {r['first_audio']}s, total {r.get('total'):.1f}s, tools {r['tools']}, tokens {input_tokens(r)}")
            for output in r["tool_output"]:
                print(f"  kết quả: {output}")
            print(f"  nói: {r['said'][:320]}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("path", type=Path)
    parser.add_argument("--rounds", type=int, default=5)
    parser.add_argument("--model", default="gemini-3.8-live")
    asyncio.run(main(parser.parse_args()))
