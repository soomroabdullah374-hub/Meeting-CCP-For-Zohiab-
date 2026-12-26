"""Cut one participant's audio into speech segments (section 6.2.3)."""

from __future__ import annotations

import itertools
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field

from .echo import FRAME_MS, EchoGate, level_db

SAMPLE_RATE = 16000
FRAME_BYTES = SAMPLE_RATE * 2 * FRAME_MS // 1000
SILENCE_END_MS = 500
PREROLL_MS = 240
_ids = itertools.count(1)


@dataclass(eq=False)
class Segment:
    speaker: str
    start: float
    frames: list[bytes] = field(default_factory=list)
    levels: list[float] = field(default_factory=list)
    closed: bool = False
    dropped: bool = False
    # Held back until it is clear that it isn't the agent's echo.
    cleared: bool = True
    sent: int = 0  # frames already pushed to the STT stream
    preroll: int = 0  # quiet frames kept from just before the speech
    id: int = field(default_factory=lambda: next(_ids))

    @property
    def duration(self) -> float:
        return len(self.frames) * FRAME_MS / 1000

    @property
    def end(self) -> float:
        return self.start + self.duration

    @property
    def unsent(self) -> int:
        return len(self.frames) - self.sent


class Segmenter:
    """Feed 20 ms frames of 16 kHz PCM. `vad` returns the chance of speech in a 32 ms window."""

    WINDOW = 512 * 2

    def __init__(
        self,
        speaker: str,
        vad: Callable[[bytes], float],
        gate: EchoGate,
        *,
        base_db: float = -45.0,
        max_s: float = 15.0,
        on_open: Callable[[Segment], None] = lambda s: None,
        on_echo: Callable[[Segment], None] = lambda s: None,
    ):
        self.speaker, self.vad, self.gate = speaker, vad, gate
        self.base_db, self.max_s = base_db, max_s
        self.on_open, self.on_echo = on_open, on_echo
        self.current: Segment | None = None
        self.preroll: deque[tuple[bytes, float]] = deque(maxlen=PREROLL_MS // FRAME_MS)
        self._window = b""
        self._speech = False
        self._voiced = self._silent = 0
        # Milliseconds of continuous speech that isn't echo. Drives barge-in.
        self.speech_ms = 0

    def feed(self, at: float, frame: bytes) -> None:
        db = level_db(frame)
        self._window += frame
        if len(self._window) >= self.WINDOW:
            chunk, self._window = self._window[: self.WINDOW], self._window[self.WINDOW :]
            self._speech = self.vad(chunk) >= 0.5
        loud = db >= self.gate.threshold(at, self.base_db)
        voiced = self._speech and loud

        if self.current is None:
            self.preroll.append((frame, db))
            self._voiced = self._voiced + 1 if voiced else 0
            if self._voiced >= 3:
                self._open(at)
            return

        segment = self.current
        segment.frames.append(frame)
        segment.levels.append(db)
        # Inside a segment, quiet syllables still count as long as the VAD hears speech.
        self._silent = 0 if (self._speech and db >= self.base_db) else self._silent + 1
        silent_ms = self._silent * FRAME_MS
        if not segment.cleared:
            self._check_echo(segment)
            if segment.dropped:
                self._close()
                return
        if segment.cleared:
            self.speech_ms = max(0, (len(segment.frames) - segment.preroll) * FRAME_MS) if silent_ms < 200 else 0
        if silent_ms >= SILENCE_END_MS or segment.duration >= self.max_s:
            self._close()

    def _open(self, at: float) -> None:
        frames = list(self.preroll)
        segment = Segment(
            self.speaker,
            start=at - (len(frames) - 1) * FRAME_MS / 1000,
            frames=[f for f, _ in frames],
            levels=[d for _, d in frames],
            cleared=not self.gate.could_be_echo(at),
            preroll=max(0, len(frames) - 3),
        )
        self.preroll.clear()
        self._voiced = self._silent = 0
        self.current = segment
        self.on_open(segment)

    def _check_echo(self, segment: Segment) -> None:
        """During agent speech, compare for up to 600 ms before trusting the segment."""
        heard = segment.levels[segment.preroll :]
        if len(heard) < EchoGate.MIN_FRAMES:
            return
        if self.gate.matches(segment.start + segment.preroll * FRAME_MS / 1000, heard):
            segment.dropped = True
            return
        # Silence proves nothing, so count only the frames that hold sound.
        loud = sum(1 for db in heard if db >= self.base_db)
        if len(heard) * FRAME_MS >= 400 and loud >= EchoGate.MIN_FRAMES:
            segment.cleared = True

    def _close(self) -> None:
        segment, self.current = self.current, None
        self.speech_ms = 0
        self._silent = 0
        if segment is None:
            return
        if not segment.cleared and not segment.dropped:
            # Too short to compare while the agent was talking: a cough or a scrap of echo.
            segment.dropped = True
        segment.closed = True
        if segment.dropped:
            self.on_echo(segment)

    def flush(self) -> None:
        self._close()


