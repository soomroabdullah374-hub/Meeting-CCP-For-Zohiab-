"""The Pipecat pipeline: bot page in, brain, voice, bot page out."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable

from pipecat.frames.frames import (
    CancelFrame,
    Frame,
    InterruptionFrame,
    OutputAudioRawFrame,
    StartFrame,
    TTSAudioRawFrame,
    TTSSpeakFrame,
    UserAudioRawFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.services.settings import TTSSettings
from pipecat.services.tts_service import TTSService
from pipecat.transports.base_input import BaseInputTransport
from pipecat.transports.base_output import BaseOutputTransport
from pipecat.transports.base_transport import TransportParams

from ccp_common import voices

from .audio.playout import Playout
from .providers.voice import Voice
from .server import PageServer

BYTES_PER_S = voices.SAMPLE_RATE * 2


class PageInput(BaseInputTransport):
    """Audio of each participant, as Pipecat's per-user frames."""

    def __init__(self, params: TransportParams):
        super().__init__(params)
        self._ready = False

    async def start(self, frame: StartFrame):
        await super().start(frame)
        await self.set_transport_ready(frame)
        self._ready = True

    async def hear(self, jitsi_id: str, page_time: float, pcm: bytes) -> None:
        if not self._ready:
            return
        frame = UserAudioRawFrame(audio=pcm, sample_rate=16000, num_channels=1, user_id=jitsi_id)
        frame.metadata["at"] = page_time
        await self.push_frame(frame)


class Brain(FrameProcessor):
    """Where Pipecat meets our own hearing and director."""

    def __init__(self, hear: Callable[[str, float, bytes], None]):
        super().__init__()
        self._hear = hear

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, UserAudioRawFrame):
            self._hear(frame.user_id, frame.metadata["at"], frame.audio)
            return
        await self.push_frame(frame, direction)

    async def speak(self, text: str) -> None:
        await self.push_frame(TTSSpeakFrame(text, append_to_context=False))


class CcpVoice(TTSService):
    """One service for both providers, so a switch happens between sentences."""

    def __init__(self, voice: Voice, playout: Playout, clock: Callable[[], float], on_error: Callable[[str], None]):
        super().__init__(
            sample_rate=voices.SAMPLE_RATE,
            push_start_frame=True,
            push_stop_frames=True,
            settings=TTSSettings(model=None, voice=None, language=None),
        )
        self.voice, self.playout, self.clock, self.on_error = voice, playout, clock, on_error

    async def run_tts(self, text: str, context_id: str):
        item = self.playout.begin(text, self.clock(), self.voice.clip_kinds.get(text, ""))
        try:
            async for pcm in self.voice.speak(text):
                self.playout.extend(item, len(pcm) / BYTES_PER_S, self.clock())
                yield TTSAudioRawFrame(pcm, voices.SAMPLE_RATE, 1, context_id=context_id)
        except voices.VoiceError as exc:
            self.on_error(f"Voice: {exc}")


class PageOutput(BaseOutputTransport):
    """Sends voice to the page at the speed it plays, so an interruption has little to throw away."""

    LEAD_S = 0.12

    def __init__(self, params: TransportParams, server: PageServer):
        super().__init__(params)
        self.server = server
        self._due = 0.0

    async def start(self, frame: StartFrame):
        await super().start(frame)
        await self.set_transport_ready(frame)

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, (InterruptionFrame, CancelFrame)):
            self._due = 0.0

    async def write_frame(self, frame: Frame) -> bool:
        if not isinstance(frame, OutputAudioRawFrame):
            return False
        sent = await self.server.send_voice(frame.audio)
        now = time.monotonic()
        self._due = max(self._due, now) + len(frame.audio) / BYTES_PER_S
        if self._due - now > self.LEAD_S:
            await asyncio.sleep(self._due - now - self.LEAD_S)
        return sent


def build(server: PageServer, hear, voice: Voice, playout: Playout, clock, on_error):
    params = TransportParams(
        audio_in_enabled=True,
        audio_in_sample_rate=16000,
        audio_out_enabled=True,
        audio_out_sample_rate=voices.SAMPLE_RATE,
        audio_out_10ms_chunks=4,
    )
    page_in, brain = PageInput(params), Brain(hear)
    tts, page_out = CcpVoice(voice, playout, clock, on_error), PageOutput(params, server)
    worker = PipelineWorker(
        Pipeline([page_in, brain, tts, page_out]),
        params=PipelineParams(
            audio_in_sample_rate=16000,
            audio_out_sample_rate=voices.SAMPLE_RATE,
            enable_metrics=False,
            enable_usage_metrics=False,
        ),
        # The session decides when to leave, not a silent room.
        idle_timeout_secs=None,
        cancel_on_idle_timeout=False,
        enable_rtvi=False,
        enable_turn_tracking=False,
    )
    return worker, page_in, brain


__all__ = ["build"]
