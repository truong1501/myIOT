"""Shows how the wake word model scores your voice, to choose a phrase, a threshold or a mic.

Say a phrase, pause two seconds, repeat. Each line is the peak score of one try; the client wakes at WAKE_THRESHOLD.
Audio stays in memory on this PC and is not saved or sent. Close the running client first.
Usage: python tests/wake_check.py [--seconds 60] [--mic N]
"""
import argparse
import time

import numpy as np
import sounddevice as sd
from openwakeword.model import Model

from pc_client import WAKE_BLOCK, WAKE_MODEL, WAKE_RATE, WAKE_THRESHOLD

SHOW_ABOVE = 0.02
PAUSE_FRAMES = 12  # about one second under the display level ends a try


def level_db(frame):
    rms = np.sqrt(np.mean((frame.astype(np.float64) / 32768) ** 2))
    return 20 * np.log10(max(rms, 1e-6))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seconds", type=int, default=60)
    parser.add_argument("--mic", type=int)
    args = parser.parse_args()
    model = Model(wakeword_models=[WAKE_MODEL], inference_framework="onnx")
    print(f"Micro: {sd.query_devices(args.mic, 'input')['name']}. Ngưỡng hiện tại: {WAKE_THRESHOLD}")
    print(f"Hãy nói trong {args.seconds} giây.\n", flush=True)
    end = time.monotonic() + args.seconds
    peak = quiet = 0
    loudest = -120
    with sd.InputStream(samplerate=WAKE_RATE, blocksize=WAKE_BLOCK, channels=1, dtype="int16", device=args.mic) as stream:
        while time.monotonic() < end:
            frame, _ = stream.read(WAKE_BLOCK)
            loudest = max(loudest, level_db(frame))
            score = float(model.predict(frame[:, 0])[WAKE_MODEL])
            if score > SHOW_ABOVE:
                peak, quiet = max(peak, score), 0
            elif peak:
                quiet += 1
                if quiet >= PAUSE_FRAMES:
                    print(f"điểm {peak:.2f}  {'THỨC' if peak >= WAKE_THRESHOLD else 'không thức'}", flush=True)
                    peak = 0
    print(f"\nÂm lượng lớn nhất nghe được: {loudest:.0f} dB")


if __name__ == "__main__":
    main()
