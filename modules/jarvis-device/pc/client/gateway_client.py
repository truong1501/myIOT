"""Talk to a running gateway from a PC.

Usage: python modules/jarvis-device/pc/client/gateway_client.py --text "Thời tiết Hà Nội ngày mai thế nào?"
       python modules/jarvis-device/pc/client/gateway_client.py --file tests/Recording.m4a
Needs GATEWAY_TOKEN and optionally GATEWAY_URL in the environment.
"""
import argparse
import asyncio
import json
import sys
import os
import time
from pathlib import Path

import websockets

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "hub" / "jarvis-gateway" / "tools"))  # bench_latency helpers
from bench_latency import OPENAI_RATE, RESULTS, save_wav
from bench_voice import decode

FRAME = OPENAI_RATE * 2 // 50


async def stream_file(ws, pcm):
    audio = pcm + b"\0" * (OPENAI_RATE * 2 * 15)
    start = time.perf_counter()
    for i in range(0, len(audio), FRAME):
        await ws.send(audio[i:i + FRAME])
        await asyncio.sleep(max(0, start + (i + FRAME) / (OPENAI_RATE * 2) - time.perf_counter()))


async def main(args):
    url = os.environ.get("GATEWAY_URL", "ws://127.0.0.1:8765")
    headers = {"Authorization": f"Bearer {os.environ['GATEWAY_TOKEN']}"}
    output = bytearray()
    async with websockets.connect(url, additional_headers=headers, max_size=None) as ws:
        start = time.perf_counter()
        if args.text:
            await ws.send(json.dumps({"type": "text", "text": args.text}))
            sender = None
        else:
            sender = asyncio.create_task(stream_file(ws, decode(args.file)))
        try:
            async with asyncio.timeout(args.timeout):
                async for message in ws:
                    if isinstance(message, bytes):
                        output += message
                        continue
                    event = json.loads(message)
                    print(f"{time.perf_counter() - start:6.2f}s {json.dumps(event, ensure_ascii=False)}")
                    if event["type"] == "turn_done":
                        break
        finally:
            if sender:
                sender.cancel()
    RESULTS.mkdir(exist_ok=True)
    save_wav(RESULTS / "gateway_reply.wav", bytes(output), OPENAI_RATE)
    print(f"audio {len(output) / (OPENAI_RATE * 2):.1f}s saved to gateway_reply.wav")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--text")
    parser.add_argument("--file")
    parser.add_argument("--timeout", type=float, default=40)
    asyncio.run(main(parser.parse_args()))
