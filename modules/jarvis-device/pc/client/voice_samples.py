"""Save the same Vietnamese sentence in several Gemini Live voices, to choose `gemini_voice` by ear.

Usage: python tests/voice_samples.py [Voice1 Voice2 ...]
Each sample costs a little Gemini credit. Files go to tests/results/voice_<name>.wav.
"""
import asyncio
import base64
import json
import sys
from pathlib import Path

import websockets

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "hub" / "jarvis-gateway" / "gateway"))
from gemini_live import URL
from main import load_config, load_env
sys.path.insert(1, str(Path(__file__).resolve().parents[4] / "hub" / "jarvis-gateway" / "tools"))  # bench_latency helpers

from bench_latency import RESULTS, save_wav

VOICES = ["Aoede", "Kore", "Leda", "Zephyr", "Puck", "Charon", "Fenrir", "Orus"]
SENTENCE = "Chào bạn, nhiệt độ nước hồ cá đang là hai mươi bảy độ. Bạn có muốn mình bật quạt không?"
RATE = 24000


async def sample(env, config, voice):
    async with websockets.connect(URL, additional_headers={"x-goog-api-key": env["GEMINI_API_KEY"]}, max_size=None) as ws:
        await ws.send(json.dumps({"setup": {
            "model": f"models/{config['gemini_model']}",
            "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": {
                "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}}},
            "systemInstruction": {"parts": [{"text": "Đọc nguyên văn câu người dùng gửi bằng tiếng Việt, không thêm gì."}]},
        }}))
        reply = json.loads(await asyncio.wait_for(ws.recv(), 15))
        if "setupComplete" not in reply:
            raise RuntimeError(str(reply)[:200])
        await ws.send(json.dumps({"realtimeInput": {"text": SENTENCE}}))
        audio = bytearray()
        async with asyncio.timeout(30):
            async for raw in ws:
                content = json.loads(raw).get("serverContent", {})
                for part in content.get("modelTurn", {}).get("parts", []):
                    if "inlineData" in part:
                        audio += base64.b64decode(part["inlineData"]["data"])
                if content.get("turnComplete"):
                    break
    save_wav(RESULTS / f"voice_{voice}.wav", bytes(audio), RATE)
    return len(audio) / (RATE * 2)


async def main(voices):
    env, config = load_env(), load_config()
    RESULTS.mkdir(exist_ok=True)
    for voice in voices:
        try:
            print(f"{voice}: {await sample(env, config, voice):.1f}s")
        except Exception as e:
            print(f"{voice}: ERROR {type(e).__name__}: {str(e)[:200]}")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:] or VOICES))
