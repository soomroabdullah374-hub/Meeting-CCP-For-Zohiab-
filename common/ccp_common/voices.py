"""Text to speech over HTTP. Used by the agent and by the panel's Test voice button."""

from __future__ import annotations

import math
import struct
from collections.abc import AsyncIterator

import httpx

from . import expression
from .config import Settings

SAMPLE_RATE = 24000  # 16-bit mono PCM everywhere


class VoiceError(RuntimeError):
    pass


async def synthesize(
    s: Settings, provider: str, voice_id: str, text: str, client: httpx.AsyncClient
) -> AsyncIterator[bytes]:
    """Yield PCM. `text` may hold emotion tags; the adapter for each provider handles them."""
    if not expression.plain(text):
        return
    if s.tts_replay:
        yield placeholder(expression.plain(text))
        return
    if provider == "elevenlabs":
        if not (s.elevenlabs_api_key and voice_id):
            raise VoiceError("ElevenLabs needs an API key and a voice ID")
        request = client.build_request(
            "POST",
            f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}/stream",
            params={"output_format": "pcm_24000"},
            headers={"xi-api-key": s.elevenlabs_api_key},
            json={"text": expression.for_elevenlabs(text), "model_id": s.elevenlabs_model},
        )
    elif provider == "azure":
        if not (s.azure_speech_key and s.azure_speech_region):
            raise VoiceError("Azure Speech needs a key and a region")
        request = client.build_request(
            "POST",
            f"https://{s.azure_speech_region}.tts.speech.microsoft.com/cognitiveservices/v1",
            headers={
                "Ocp-Apim-Subscription-Key": s.azure_speech_key,
                "Content-Type": "application/ssml+xml",
                "X-Microsoft-OutputFormat": "raw-24khz-16bit-mono-pcm",
                "User-Agent": "ccp",
            },
            content=expression.for_azure(text, voice_id).encode(),
        )
    else:
        raise VoiceError(f"unknown voice provider {provider!r}")

    try:
        response = await client.send(request, stream=True)
        try:
            if response.status_code != 200:
                body = (await response.aread())[:200].decode(errors="replace")
                raise VoiceError(f"{provider} answered {response.status_code}: {body}")
            rest = b""
            async for chunk in response.aiter_bytes():
                chunk = rest + chunk
                even = len(chunk) - len(chunk) % 2
                rest = chunk[even:]
                if even:
                    yield chunk[:even]
        finally:
            await response.aclose()
    except httpx.HTTPError as exc:
        raise VoiceError(f"{provider} is unreachable: {type(exc).__name__}") from exc


def placeholder(text: str) -> bytes:
    """A soft two-note hum about as long as the sentence, for tests without a provider."""
    seconds = min(12.0, max(0.4, len(text) / 14))
    total = int(seconds * SAMPLE_RATE)
    out = bytearray()
    for i in range(total):
        t = i / SAMPLE_RATE
        syllable = 0.35 + 0.65 * abs(math.sin(math.pi * 3.2 * t))
        note = 196 if int(t * 3.2) % 2 else 233
        out += struct.pack("<h", int(5000 * syllable * math.sin(2 * math.pi * note * t)))
    return bytes(out)
