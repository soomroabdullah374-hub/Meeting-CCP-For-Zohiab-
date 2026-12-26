"""Speech to text. One continuous stream; results carry their offset in that stream."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from pathlib import Path

from ccp_common.config import Settings

from ..audio.echo import FRAME_MS, level_db

log = logging.getLogger(__name__)
Result = Callable[[str, float, float], None]  # text, offset (s), duration (s)


class AzureSTT:
    """The Azure Speech SDK directly, because Pipecat's service drops the offsets we need."""

    def __init__(self, settings: Settings, on_interim: Result, on_final: Result, on_error: Callable[[str], None]):
        self.s, self.on_interim, self.on_final, self.on_error = settings, on_interim, on_final, on_error
        self._loop = asyncio.get_running_loop()
        self._recognizer = self._stream = None
        self._base = 0.0  # stream time at which this SDK session began
        self._pushed = 0
        self._closing = False

    async def start(self) -> None:
        import azure.cognitiveservices.speech as sdk

        if not (self.s.azure_speech_key and self.s.azure_speech_region):
            raise RuntimeError("Azure Speech needs AZURE_SPEECH_KEY and AZURE_SPEECH_REGION")
        config = sdk.SpeechConfig(subscription=self.s.azure_speech_key, region=self.s.azure_speech_region)
        config.speech_recognition_language = self.s.stt_language
        # The floor manager leaves STT_SEGMENT_GAP_MS of silence between speakers.
        config.set_property(
            sdk.PropertyId.Speech_SegmentationSilenceTimeoutMs, str(max(100, self.s.stt_segment_gap_ms - 50))
        )
        self._stream = sdk.audio.PushAudioInputStream(sdk.audio.AudioStreamFormat(16000, 16, 1))
        self._recognizer = sdk.SpeechRecognizer(config, sdk.audio.AudioConfig(stream=self._stream))
        self._base = self._pushed * FRAME_MS / 1000
        base = self._base

        def forward(handler):
            def callback(event):
                result = event.result
                if result.text:
                    self._loop.call_soon_threadsafe(
                        handler, result.text, base + result.offset / 1e7, result.duration / 1e7
                    )

            return callback

        self._recognizer.recognizing.connect(forward(self.on_interim))
        self._recognizer.recognized.connect(forward(self.on_final))
        self._recognizer.canceled.connect(
            lambda e: self._loop.call_soon_threadsafe(self._cancelled, str(e.cancellation_details.error_details))
        )
        await asyncio.to_thread(self._recognizer.start_continuous_recognition_async().get)

    def _cancelled(self, reason: str) -> None:
        if self._closing:
            return
        self.on_error(f"Azure Speech stopped: {reason[:200]}")
        self._closing = True
        self._reconnect = asyncio.create_task(self._restart())

    async def _restart(self) -> None:
        """Close the broken session first: the free tier allows only one stream."""
        for delay in (1, 3, 10, 30):
            await asyncio.sleep(delay)
            await self._stop()
            try:
                await self.start()
                self._closing = False
                return
            except RuntimeError as exc:
                log.warning("Azure Speech restart failed: %s", exc)
        self.on_error("Azure Speech could not be restarted")

    def push(self, frame: bytes) -> None:
        self._pushed += 1
        if self._stream and not self._closing:
            self._stream.write(frame)

    async def _stop(self) -> None:
        recognizer, self._recognizer = self._recognizer, None
        if self._stream:
            self._stream.close()
        if recognizer:
            await asyncio.to_thread(recognizer.stop_continuous_recognition_async().get)

    async def close(self) -> None:
        self._closing = True
        await self._stop()


class ReplaySTT:
    """Recorded transcripts (STT_MODE=replay): each segment in the stream gets the next line."""

    def __init__(self, fixture: Path | list[str], on_interim: Result, on_final: Result):
        self.lines = list(fixture if isinstance(fixture, list) else json.loads(Path(fixture).read_text("utf-8")))
        self.on_interim, self.on_final = on_interim, on_final
        self._frames = self._quiet = 0
        self._start: int | None = None
        self._interim_sent = False

    async def start(self) -> None:
        pass

    def push(self, frame: bytes) -> None:
        self._frames += 1
        if level_db(frame) > -60:
            if self._start is None:
                self._start, self._interim_sent = self._frames - 1, False
            self._quiet = 0
        elif self._start is not None:
            self._quiet += 1
        if self._start is None or not self.lines:
            if self._quiet >= 12:
                self._start, self._quiet = None, 0
            return
        offset = self._start * FRAME_MS / 1000
        length = (self._frames - self._start - self._quiet) * FRAME_MS / 1000
        if not self._interim_sent and length >= 0.4:
            self._interim_sent = True
            words = self.lines[0].split()
            self.on_interim(" ".join(words[: max(2, len(words) // 2)]), offset, length)
        if self._quiet >= 12:
            self._start, self._quiet = None, 0
            if length >= 0.3:
                self.on_final(self.lines.pop(0), offset, length)

    async def close(self) -> None:
        pass
