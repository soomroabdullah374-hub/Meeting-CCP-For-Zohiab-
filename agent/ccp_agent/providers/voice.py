"""Chooses the voice for each sentence, keeps the credit cap, and caches clips (section 6.5)."""

from __future__ import annotations

import hashlib
import logging
import random
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
from ccp_common import expression, voices
from ccp_common.config import Settings

from .broker import Broker

log = logging.getLogger(__name__)

# Cached once per voice, then free to replay. Never the same one twice in a row.
CLIPS = {
    "hello": ["السلام علیکم! میں {name} ہوں، آپ کی AI ساتھی۔ میں اس میٹنگ کے نوٹس لے رہی ہوں۔"],
    "filler": ["ہمم، اچھا…", "ایک سیکنڈ…", "ہمم، دیکھتے ہیں…", "اچھا…"],
    "budget_empty": ["آج کا میرا بجٹ ختم ہو گیا ہے۔ میں خاموشی سے نوٹس لیتی رہوں گی۔"],
    "goodbye": ["ٹھیک ہے، اللہ حافظ! نوٹس آپ کو پینل میں مل جائیں گے۔"],
    "error": ["معاف کیجیے، ابھی مجھ سے جواب نہیں بن پایا۔ دوبارہ کہیں؟"],
    "ok": ["ٹھیک ہے۔", "جی، ہو گیا۔", "لیجیے۔"],
}


class Voice:
    def __init__(
        self,
        settings: Settings,
        broker: Broker,
        client: httpx.AsyncClient,
        cache: Path,
        *,
        agent_name: str,
        mode: str = "dev",
        azure_voice: str = "",
        elevenlabs_voice: str = "",
        on_switch=lambda mode, reason: None,
    ):
        self.s, self.broker, self.client, self.cache = settings, broker, client, cache
        self.agent_name, self.on_switch = agent_name, on_switch
        self.mode = mode
        self.ids = {
            "azure": azure_voice or settings.azure_tts_voice,
            "elevenlabs": elevenlabs_voice or settings.elevenlabs_voice_id,
        }
        self.elevenlabs_used = 0
        self._capped = False
        self._last_clip: dict[str, int] = {}

    @property
    def provider(self) -> str:
        return "elevenlabs" if self.mode == "live" else "azure"

    def set_mode(self, mode: str) -> bool:
        """The cap lasts for the rest of the meeting, so the voice doesn't flip back and forth."""
        if mode == "live" and self._capped:
            return False
        self.mode = mode
        return True

    def _fall_back(self, reason: str) -> None:
        self._capped = True
        self.mode = "dev"
        self.on_switch("dev", reason)

    async def speak(self, text: str) -> AsyncIterator[bytes]:
        """One sentence. The provider is chosen here, so a switch only happens between sentences."""
        chars = len(expression.for_elevenlabs(text))
        if self.provider == "elevenlabs" and self.elevenlabs_used + chars > self.s.elevenlabs_max_chars_per_meeting:
            self._fall_back("the per-meeting ElevenLabs cap")
        provider = self.provider
        sent = False
        try:
            async for chunk in self._synthesize(provider, text):
                sent = True
                yield chunk
        except voices.VoiceError as exc:
            if provider != "elevenlabs" or sent:
                raise
            log.warning("ElevenLabs failed, using Azure: %s", exc)
            self._fall_back("an ElevenLabs error")
            async for chunk in self._synthesize("azure", text):
                yield chunk

    async def _synthesize(self, provider: str, text: str) -> AsyncIterator[bytes]:
        if not self.s.tts_replay:
            chars = len(expression.for_elevenlabs(text) if provider == "elevenlabs" else expression.plain(text))
            if provider == "elevenlabs":
                self.elevenlabs_used += chars
            await self.broker.tts_chars(provider, chars)
        async for chunk in voices.synthesize(self.s, provider, self.ids[provider], text, self.client):
            yield chunk

    # Clips --------------------------------------------------------------------

    def _path(self, text: str) -> Path:
        replay = "replay" if self.s.tts_replay else ""
        model = self.s.elevenlabs_model if self.provider == "elevenlabs" else ""
        key = "|".join([self.provider, model, self.ids[self.provider], replay, text])
        return self.cache / f"{hashlib.sha256(key.encode()).hexdigest()[:32]}.pcm"

    def clip_texts(self, kind: str) -> list[str]:
        return [t.format(name=self.agent_name) for t in CLIPS[kind]]

    async def clip(self, kind: str) -> tuple[str, bytes]:
        texts = self.clip_texts(kind)
        choices = [i for i in range(len(texts)) if len(texts) == 1 or i != self._last_clip.get(kind)]
        # Prefer one that is already on disk: a filler must not wait for the network.
        ready = [i for i in choices if self._path(texts[i]).exists()]
        pick = random.choice(ready or choices)
        self._last_clip[kind] = pick
        return texts[pick], await self._load(texts[pick])

    async def _load(self, text: str) -> bytes:
        path = self._path(text)
        if path.exists():
            return path.read_bytes()
        provider = self.provider
        pcm = b"".join([c async for c in self._synthesize(provider, text)])
        self.cache.mkdir(parents=True, exist_ok=True)
        partial = path.with_suffix(".part")
        partial.write_bytes(pcm)
        partial.rename(path)
        return pcm

    async def warm_up(self) -> None:
        """Make the clips before they are needed. A failure here never stops the meeting."""
        for kind in ("hello", "filler", "ok", "error", "budget_empty", "goodbye"):
            for text in self.clip_texts(kind):
                try:
                    await self._load(text)
                except voices.VoiceError as exc:
                    log.warning("clip %s was not made: %s", kind, exc)
                    return
