"""Run a real voice recording through OpenAI STT and Realtime.

Usage: python tools/bench_voice.py ../../_archive/Recording.m4a [--rounds 3]
"""
import argparse
import array
import asyncio
import math
from pathlib import Path

import av

from bench_latency import OPENAI_RATE, RESULTS, load_env, openai_stt_once, save_wav, speech_end_seconds
from bench_realtime import MODELS, run_once


def decode(path):
    """Decode any audio file to 16-bit mono PCM at OPENAI_RATE."""
    resampler = av.AudioResampler(format="s16", layout="mono", rate=OPENAI_RATE)
    pcm = bytearray()
    with av.open(str(path)) as container:
        for frame in container.decode(audio=0):
            for out in resampler.resample(frame):
                pcm += bytes(out.planes[0])[: out.samples * 2]
        for out in resampler.resample(None):
            pcm += bytes(out.planes[0])[: out.samples * 2]
    return bytes(pcm)


def loudness_profile(pcm):
    """RMS for each 0.5 s, to see pauses and the noise floor."""
    samples = array.array("h", pcm[: len(pcm) // 2 * 2])
    step = OPENAI_RATE // 2
    return [round(math.sqrt(sum(s * s for s in samples[i:i + step]) / max(1, len(samples[i:i + step]))))
            for i in range(0, len(samples), step)]


async def main(path, rounds):
    env = load_env()
    pcm = decode(path)
    RESULTS.mkdir(exist_ok=True)
    print(f"duration {len(pcm) / (OPENAI_RATE * 2):.2f}s, speech end {speech_end_seconds(pcm, OPENAI_RATE):.2f}s")
    print("rms per 0.5s:", loudness_profile(pcm))

    print("== STT gpt-live-transcribe")
    for _ in range(rounds):
        seconds, text = await openai_stt_once(env, pcm)
        print(f"  {seconds if seconds is None else round(seconds, 3)}s  {text}")

    for model, effort in MODELS:
        print(f"== {model} effort={effort}")
        for i in range(rounds):
            run = await run_once(env, model, effort, pcm, RESULTS / f"voice_{model}_{i}.wav")
            print(f"  first audio {run['first_audio']:.3f}s  vad {run['vad']}  {run['transcript']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("path", type=Path)
    parser.add_argument("--rounds", type=int, default=3)
    args = parser.parse_args()
    asyncio.run(main(args.path, args.rounds))
