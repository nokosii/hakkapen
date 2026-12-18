"""Synthesise the voice test clips that are not in voice/tests/e2e/fixtures (spends 1 xAI call per clip).

Run once from voice (its lock has the xAI plugin), keys from the git-ignored env file:
    HAKKAGPT_V2_E2E_ENV_FILE=../.env.v2-e2e uv run --locked python ../testui/e2e/make_clips.py stop barge
"""
import asyncio
import os
import sys
import wave
from pathlib import Path

from dotenv import dotenv_values
from livekit import rtc
from livekit.agents.utils import http_context

from hakka_voice.agent import build_tts
from hakka_voice.config import VoiceSettings

CLIPS = {"stop": "停！", "barge": "那改說一下客家擂茶怎麼做。"}
OUT = Path(__file__).resolve().parent / "clips"
RATE = 16000


async def synth(text: str) -> bytes:
    values = dotenv_values(os.environ["HAKKAGPT_V2_E2E_ENV_FILE"])
    settings = VoiceSettings(HAKKAGPT_INTERNAL_SERVICE_TOKEN="unused", XAI_API_KEY=values["XAI_API_KEY"],
                             XAI_VOICE=values.get("XAI_VOICE") or "eve")
    tts = build_tts(settings)
    frames = []
    try:
        async with http_context.open(), tts.stream() as stream:
            stream.push_text(text)
            stream.end_input()
            async for audio in stream:
                frames.append(audio.frame)
    finally:
        await tts.aclose()
    merged = rtc.combine_audio_frames(frames)
    resampler = rtc.AudioResampler(merged.sample_rate, RATE, num_channels=merged.num_channels)
    out = [*resampler.push(merged), *resampler.flush()]
    return b"".join(bytes(frame.data) for frame in out)


async def main(names):
    for name in names:
        pcm = await synth(CLIPS[name])
        with wave.open(str(OUT / f"{name}.wav"), "wb") as target:
            target.setnchannels(1)
            target.setsampwidth(2)
            target.setframerate(RATE)
            target.writeframes(pcm)
        print(name, len(pcm) / 2 / RATE, "s")


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:]))
