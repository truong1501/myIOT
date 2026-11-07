"""Talk to the gateway with the PC microphone and speakers. Press Ctrl+C to stop.

Usage: python modules/jarvis-device/pc/client/pc_client.py [--wake] [--idle SECONDS] [--barge-in] [--list] [--mic N] [--speaker N]
Without --barge-in the mic is muted during playback so the speakers do not trigger it.
Use --barge-in with a headset to interrupt the assistant by talking.
With --idle it stops after that many seconds of silence; saying "kết thúc phiên" stops it at once.
With --wake it sleeps until "Hey Jarvis" and goes back to sleep instead of stopping.
"""
import argparse
import asyncio
import json
import sys
import threading
import time
from pathlib import Path
import winsound

import sounddevice as sd
import websockets

sys.path.insert(0, str(Path(__file__).resolve().parents[4] / "hub" / "jarvis-gateway" / "tools"))  # bench_latency helpers
from bench_latency import load_env

RATE = 24000
BLOCK = RATE // 50  # 20 ms
MUTE_TAIL = 0.3  # seconds the mic stays muted after playback, to skip room echo
DEFAULT_URL = "ws://100.114.77.19:8765"
WAKE_RATE = 16000
WAKE_BLOCK = 1280  # 80 ms, what the wake word model expects
WAKE_MODEL = "hey_jarvis"
WAKE_THRESHOLD = 0.3
WAKE_IDLE_SECONDS = 30


class Speaker:
    def __init__(self):
        self.buffer = bytearray()
        self.lock = threading.Lock()
        self.last_played = 0.0

    def add(self, data):
        with self.lock:
            self.buffer += data

    def clear(self):
        with self.lock:
            self.buffer.clear()

    def callback(self, out, frames, _time, _status):
        needed = frames * 2
        with self.lock:
            chunk = bytes(self.buffer[:needed])
            del self.buffer[:needed]
        if chunk:
            self.last_played = time.monotonic()
        out[:] = chunk + b"\0" * (needed - len(chunk))

    def active(self):
        return bool(self.buffer) or time.monotonic() - self.last_played < MUTE_TAIL


async def run(args):
    env = load_env()
    url = env.get("GATEWAY_URL", DEFAULT_URL)
    headers = {"Authorization": f"Bearer {env['GATEWAY_TOKEN']}"}
    loop = asyncio.get_running_loop()
    mic = asyncio.Queue()
    speaker = Speaker()
    last_active = time.monotonic()
    timers = 0

    def on_mic(data, _frames, _time, _status):
        block = bytes(data)
        if not args.barge_in and speaker.active():
            block = b"\0" * len(block)
        loop.call_soon_threadsafe(mic.put_nowait, block)

    # The mic opens before connecting, so words said right after the wake word wait in the queue.
    with sd.RawInputStream(samplerate=RATE, blocksize=BLOCK, channels=1, dtype="int16",
                           device=args.mic, callback=on_mic), \
         sd.RawOutputStream(samplerate=RATE, blocksize=BLOCK, channels=1, dtype="int16",
                            device=args.speaker, callback=speaker.callback):
        async with websockets.connect(url, additional_headers=headers, max_size=None) as ws:
            print(f"Đã kết nối {url}. Hãy nói; nhấn Ctrl+C để dừng.\n")

            async def send_mic():
                while True:
                    await ws.send(await mic.get())

            async def receive():
                nonlocal last_active, timers
                async for message in ws:
                    last_active = time.monotonic()
                    if isinstance(message, bytes):
                        speaker.add(message)
                        continue
                    event = json.loads(message)
                    kind = event["type"]
                    if kind == "clear":
                        speaker.clear()
                    elif kind == "transcript":
                        label = "Bạn" if event["role"] == "user" else "AI "
                        print(f"{label}: {event['text']}")
                    elif kind == "state":
                        print(f"[{event['state']}]")
                    elif kind == "turn_done":
                        timers = event.get("timers", 0)
                    elif kind == "end_session":
                        while speaker.active():  # let the goodbye finish
                            await asyncio.sleep(0.1)
                        return
                    elif kind == "error":
                        print(f"LỖI: {event['message']}")

            async def watch_idle():
                """Ends the session after silence, unless a timer needs it to stay open."""
                while timers or speaker.active() or time.monotonic() - last_active < args.idle:
                    await asyncio.sleep(1)

            tasks = [asyncio.create_task(send_mic()), asyncio.create_task(receive())]
            if args.idle:
                tasks.append(asyncio.create_task(watch_idle()))
            try:
                done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    task.result()
            finally:
                for task in tasks:
                    task.cancel()


def wait_for_wake(model, mic):
    model.reset()
    with sd.InputStream(samplerate=WAKE_RATE, blocksize=WAKE_BLOCK, channels=1, dtype="int16", device=mic) as stream:
        while True:
            frame, _ = stream.read(WAKE_BLOCK)
            if model.predict(frame[:, 0])[WAKE_MODEL] >= WAKE_THRESHOLD:
                return


def wake_loop(args):
    """Audio stays on this PC until the wake word is heard; only then does a session open."""
    from openwakeword.model import Model  # only this mode needs it

    args.idle = args.idle or WAKE_IDLE_SECONDS
    model =Model(wakeword_models=[WAKE_MODEL], inference_framework="onnx")
    while True:
        print('[ngủ] Hãy nói "Hey Jarvis".', flush=True)
        wait_for_wake(model, args.mic)
        threading.Thread(target=winsound.Beep, args=(880, 120), daemon=True).start()
        try:
            asyncio.run(run(args))
        except (OSError, websockets.WebSocketException) as e:
            print(f"Mất kết nối ({type(e).__name__}).", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--barge-in", action="store_true")
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--mic", type=int)
    parser.add_argument("--speaker", type=int)
    parser.add_argument("--wake", action="store_true", help='chờ "Hey Jarvis" thay vì nghe liên tục')
    parser.add_argument("--idle", type=int, help="số giây im lặng trước khi dừng")
    parsed = parser.parse_args()
    if parsed.list:
        print(sd.query_devices())
    else:
        try:
            wake_loop(parsed) if parsed.wake else asyncio.run(run(parsed))
        except KeyboardInterrupt:
            print("\nĐã dừng.")
        except (OSError, websockets.WebSocketException) as e:
            raise SystemExit(f"Mất kết nối tới gateway ({type(e).__name__}).")
