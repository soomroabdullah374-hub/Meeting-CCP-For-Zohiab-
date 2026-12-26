"""Hearing: per-speaker audio in, transcript lines out (sections 6.2 and 6.3)."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field

import numpy as np

from ccp_common.config import Settings

from ..wake.matcher import WakeMatcher
from .barge_in import Action, BargeIn
from .echo import FRAME_MS, EchoGate, TranscriptFilter, level_db
from .floor import FloorManager
from .playout import Playout
from .segments import Segment, Segmenter

log = logging.getLogger(__name__)


@dataclass
class Utterance:
    speaker: str  # token id
    text: str
    start: float
    end: float
    late: bool = False
    follow_up: bool = False
    heard_at: float = field(default=0.0)


class Hearing:
    def __init__(
        self,
        settings: Settings,
        matcher: WakeMatcher,
        playout: Playout,
        *,
        host: str,
        push: Callable[[bytes], None],
        make_vad: Callable[[], Callable[[bytes], float]],
        on_utterance: Callable[[Utterance], None],
        on_barge: Callable[[Action], None],
        on_stop: Callable[[str], None],
        emit: Callable[..., None],
    ):
        self.s, self.matcher, self.playout = settings, matcher, playout
        self.make_vad, self.emit = make_vad, emit
        self.on_utterance, self.on_barge, self.on_stop = on_utterance, on_barge, on_stop
        self.gate = EchoGate(settings.echo_tail_ms, settings.echo_vad_boost_db)
        self.filter = TranscriptFilter(settings.echo_text_similarity)
        self.barge = BargeIn(settings.barge_ignore_ms, settings.barge_stop_ms, settings.barge_min_words)
        self.floor = FloorManager(
            push,
            host=host,
            gap_ms=settings.stt_segment_gap_ms,
            max_age_s=settings.stt_queue_max_age_s,
            fast_forward=settings.stt_fast_forward,
            follow_up_s=settings.follow_up_s,
        )
        self.segmenters: dict[str, Segmenter] = {}
        self.names: dict[str, str] = {}  # jitsi id -> token id
        self.paused = False
        self.last_speech = 0.0
        self._echoes = 0
        self._offset: float | None = None
        self._stopped_segment = 0

    # Audio in -----------------------------------------------------------------

    def _wall(self, page_time: float, now: float) -> float:
        """Page time to our clock. The smallest delay seen is the true offset."""
        delay = now - page_time
        if self._offset is None or delay < self._offset or delay > self._offset + 2:
            self._offset = delay
        return page_time + self._offset

    def audio(self, jitsi_id: str, page_time: float, frame: bytes, now: float) -> None:
        at = self._wall(page_time, now)
        speaker = self.names.get(jitsi_id)
        if speaker is None or self.paused:
            return
        segmenter = self.segmenters.get(speaker)
        if segmenter is None:
            segmenter = self.segmenters[speaker] = Segmenter(
                speaker,
                self.make_vad(),
                self.gate,
                base_db=self.s.vad_min_db,
                max_s=self.s.stt_segment_max_s,
                on_open=self.floor.add,
                on_echo=self._echo,
            )
        segmenter.feed(at, frame)
        if segmenter.speech_ms:
            self.last_speech = now

    def reference(self, page_time: float, frame: bytes, now: float) -> None:
        self.gate.add_reference(self._wall(page_time, now), frame)

    def gone(self, speaker: str) -> None:
        segmenter = self.segmenters.pop(speaker, None)
        if segmenter:
            segmenter.flush()

    def pause(self, paused: bool) -> None:
        """Paused listening sends nothing to the STT provider."""
        self.paused = paused
        if paused:
            for segmenter in self.segmenters.values():
                segmenter.flush()
            self.floor.clear()

    def _echo(self, segment: Segment) -> None:
        self._echoes += 1

    def take_echo_count(self) -> int:
        count, self._echoes = self._echoes, 0
        return count

    def tick(self, now: float) -> None:
        self.floor.tick(now)
        speaking = self.playout.speaking(now) or now - self.gate.last_sound < 0.1
        longest = max((s.speech_ms for s in self.segmenters.values()), default=0)
        action = self.barge.update(speaking, longest)
        if action is not Action.NONE:
            self.on_barge(action)

    # Text back from STT -------------------------------------------------------

    def interim(self, text: str, offset: float, duration: float, now: float) -> None:
        place = self.floor.map.find(offset, duration)
        if place is None or place.segment.dropped:
            return
        segment = place.segment
        start, end = place.real_time(offset), place.real_time(offset + duration)
        if self.filter.is_echo(start, end, text):
            return
        if self.matcher.is_stop(text):
            if self._stopped_segment != segment.id:
                self._stopped_segment = segment.id
                self.on_stop(segment.speaker)
            return
        if self.matcher.find(text):
            self.floor.woke(segment.speaker, now)
        if self.playout.speaking(now) and not self.floor.is_late(segment) and now - end < 2:
            action = self.barge.heard(text)
            if action is not Action.NONE:
                self.on_barge(action)

    def final(self, text: str, offset: float, duration: float, now: float) -> None:
        place = self.floor.map.find(offset, duration)
        if place is None:
            log.warning("a result at %.2f s matches no segment", offset)
            return
        segment = place.segment
        if segment.dropped:
            return
        start, end = place.real_time(offset), place.real_time(offset + duration)
        if self.filter.is_echo(start, end, text):
            self._echoes += 1
            return
        if self.matcher.is_stop(text) and self._stopped_segment != segment.id:
            self._stopped_segment = segment.id
            self.on_stop(segment.speaker)
        missed = self.matcher.near_miss(text)
        if missed:
            self.emit("wake.near_miss", text=missed)
        self.on_utterance(
            Utterance(
                segment.speaker,
                text.strip(),
                start,
                end,
                late=self.floor.is_late(segment),
                follow_up=self.floor.in_follow_up(segment.speaker, start),
                heard_at=now,
            )
        )


def silero(sample_rate: int = 16000) -> Callable[[], Callable[[bytes], float]]:
    """One Silero VAD per participant. Near-silence skips the model, which saves CPU."""
    from pipecat.audio.vad.silero import SileroVADAnalyzer

    def make():
        analyzer = SileroVADAnalyzer(sample_rate=sample_rate)
        analyzer.set_sample_rate(sample_rate)

        def confidence(window: bytes) -> float:
            if level_db(window) < -65:
                return 0.0
            return float(np.max(analyzer.voice_confidence(window)))  # an array of one, or 0

        return confidence

    return make


__all__ = ["FRAME_MS", "Hearing", "Utterance", "silero"]
