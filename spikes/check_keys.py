"""Tries every API key in .env with one small real request. Run it with: make check-keys

It spends about 2 LLM requests, 60 characters of each voice and 5 seconds of listening. Every
provider without a key is skipped. The voices are saved in spikes/out/, to listen to them.
"""

from __future__ import annotations

import asyncio
import dataclasses
import sys
import wave
from pathlib import Path

import httpx
import numpy as np
from rapidfuzz import fuzz

from ccp_agent.audio.echo import FRAME_MS
from ccp_agent.providers.llm import BASE_URLS, HttpLLM, Reply
from ccp_agent.providers.stt import AzureSTT
from ccp_common import voices
from ccp_common.config import Settings

OUT = Path(__file__).resolve().parent / "out"
LINE = "آج ہم لاگ ان فلو پر بات کریں گے اور فیصلہ کریں گے۔"


async def llm(s: Settings, client: httpx.AsyncClient, provider: str, model: str) -> str:
    if not model:
        key = getattr(s, f"{provider}_api_key")
        reply = await client.get(f"{BASE_URLS[provider]}/models", headers={"Authorization": f"Bearer {key}"})
        reply.raise_for_status()
        names = [m["id"].removeprefix("models/") for m in reply.json()["data"]]
        raise RuntimeError("the key works, but LLM_MODEL is empty. Choose one: " + ", ".join(names))
    ask = [{"role": "user", "content": "Say in one short Urdu sentence that you are ready."}]
    async for piece in HttpLLM(s, client).stream(provider, model, ask, max_tokens=300):
        if isinstance(piece, Reply):
            if not piece.text.strip():
                raise RuntimeError(f"{model} gave an empty answer")
            return f"{model}: {piece.text.strip()} ({piece.tokens} tokens)"
    raise RuntimeError("no answer")


async def speak(s: Settings, client: httpx.AsyncClient, provider: str, voice: str) -> tuple[bytes, str]:
    pcm = b"".join([chunk async for chunk in voices.synthesize(s, provider, voice, LINE, client)])
    OUT.mkdir(exist_ok=True)
    path = OUT / f"voice-{provider}.wav"
    with wave.open(str(path), "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(voices.SAMPLE_RATE)
        file.writeframes(pcm)
    return pcm, f"{len(pcm) / 2 / voices.SAMPLE_RATE:.1f} s of speech in {path.relative_to(OUT.parent.parent)}"


async def listen(s: Settings, pcm: bytes) -> str:
    """Azure hears its own voice, which shows that listening works. It says nothing about real speakers."""
    heard, errors = [], []
    stt = AzureSTT(s, lambda *_: None, lambda text, *_: heard.append(text), errors.append)
    await stt.start()
    sound = np.frombuffer(pcm, dtype=np.int16).astype(np.float32)
    times = np.arange(0, len(sound), voices.SAMPLE_RATE / 16000)
    speech = np.interp(times, np.arange(len(sound)), sound).astype(np.int16).tobytes()
    speech += bytes(16000 * 2)  # a second of silence ends the sentence
    size = 16000 * FRAME_MS // 1000 * 2
    for at in range(0, len(speech) - size + 1, size):
        stt.push(speech[at : at + size])
        await asyncio.sleep(FRAME_MS / 2000)
    for _ in range(50):
        if heard or errors:
            break
        await asyncio.sleep(0.2)
    await stt.close()
    if not heard:
        raise RuntimeError(errors[0] if errors else "nothing was heard")
    text = " ".join(heard)
    return f"heard “{text}” ({fuzz.ratio(text, LINE):.0f}% like what was said)"


async def main() -> int:
    s = dataclasses.replace(Settings.load(), tts_replay=False, llm_replay=False)
    failed, speech = 0, b""

    async def check(name: str, ready: bool, work) -> None:
        nonlocal failed
        if not ready:
            print(f"skipped  {name}: not set up in .env")
            return
        try:
            print(f"works    {name}: {await work()}")
        except Exception as exc:  # each key is reported on its own
            failed += 1
            print(f"FAILED   {name}: {type(exc).__name__}: {str(exc)[:1500]}")

    async with httpx.AsyncClient() as client:

        async def azure_voice() -> str:
            nonlocal speech
            speech, said = await speak(s, client, "azure", s.azure_tts_voice)
            return said

        async def elevenlabs_voice() -> str:
            if not s.elevenlabs_voice_id:
                raise RuntimeError("the key is there, but ELEVENLABS_VOICE_ID is empty")
            return (await speak(s, client, "elevenlabs", s.elevenlabs_voice_id))[1]

        for provider, model in ((s.llm_provider, s.llm_model), (s.llm_fallback_provider, s.llm_fallback_model)):
            ready = bool(getattr(s, f"{provider}_api_key", ""))
            await check(f"{provider} answers", ready, lambda p=provider, m=model: llm(s, client, p, m))
        await check("Azure voice", bool(s.azure_speech_key and s.azure_speech_region), azure_voice)
        await check("Azure listening", bool(speech), lambda: listen(s, speech))
        await check("ElevenLabs voice", bool(s.elevenlabs_api_key), elevenlabs_voice)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
