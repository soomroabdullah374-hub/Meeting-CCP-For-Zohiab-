"""Floor manager v2: many speakers, one Azure stream that is never closed (section 6.2)."""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Callable
from dataclasses import dataclass

from .echo import FRAME_MS
from .segments import FRAME_BYTES, Segment

WAKE, FOLLOW_UP, HOST, OTHER = 2, 3, 4, 5  # 1 is the stop phrase, which acts in code
YIELD_AFTER_S = 3.0  # with others waiting, a speaker keeps the stream at least this long
SILENCE = bytes(FRAME_BYTES)


@dataclass(frozen=True)
class Placed:
    """A stretch of the stream that came from one segment."""

    stream_start: float
    stream_end: float
    segment: Segment
    segment_offset: float

    def real_time(self, stream_time: float) -> float:
        inside = min(max(stream_time, self.stream_start), self.stream_end) - self.stream_start
        return self.segment.start + self.segment_offset + inside


class StreamMap:
    """Turns a position in the stream back into a speaker and a real time."""

    def __init__(self):
        self.places: list[Placed] = []

    def add(self, segment: Segment, stream_start: float, frames: int, first_frame: int) -> None:
        length = frames * FRAME_MS / 1000
        last = self.places[-1] if self.places else None
        if last and last.segment is segment and abs(last.stream_end - stream_start) < 1e-6:
            self.places[-1] = Placed(last.stream_start, stream_start + length, segment, last.segment_offset)
        else:
            self.places.append(
                Placed(stream_start, stream_start + length, segment, first_frame * FRAME_MS / 1000)
            )
        if len(self.places) > 2000:
            del self.places[:1000]

    def find(self, offset: float, duration: float) -> Placed | None:
        """The segment that covers most of a result."""
        end = offset + max(duration, 0.02)
        i = max(0, bisect_right([p.stream_start for p in self.places], offset) - 1)
        best, best_overlap = None, 0.0
        for place in self.places[i:]:
            if place.stream_start >= end:
                break
            overlap = min(end, place.stream_end) - max(offset, place.stream_start)
            if overlap > best_overlap:
                best, best_overlap = place, overlap
        return best


class FloorManager:
    def __init__(
        self,
        push: Callable[[bytes], None],
        *,
        host: str = "",
        gap_ms: int = 300,
        max_age_s: float = 20.0,
        fast_forward: float = 2.0,
        follow_up_s: float = 10.0,
    ):
        self.push, self.host = push, host
        self.gap_frames = max(1, gap_ms // FRAME_MS)
        self.max_age_s, self.fast_forward, self.follow_up_s = max_age_s, fast_forward, follow_up_s
        self.queue: list[Segment] = []
        self.current: Segment | None = None
        self.map = StreamMap()
        self.pushed_frames = 0
        self.speech_frames = 0  # what the STT budget pays for
        self.late: set[int] = set()
        self._current_since = 0  # frames of the current speaker's turn already pushed
        self._gap_left = 0
        self._credit = 0.0
        self._last_tick: float | None = None
        self._woke: dict[str, float] = {}
        self._follow_up: dict[str, float] = {}

    # Who comes first ----------------------------------------------------------

    def woke(self, speaker: str, at: float) -> None:
        """The wake matcher heard the agent's name from this person."""
        self._woke[speaker] = at

    def answered(self, speaker: str, at: float) -> None:
        self._follow_up[speaker] = at

    def in_follow_up(self, speaker: str, at: float) -> bool:
        return at - self._follow_up.get(speaker, float("-inf")) <= self.follow_up_s

    def priority(self, segment: Segment, now: float) -> int:
        if now - self._woke.get(segment.speaker, float("-inf")) <= self.follow_up_s:
            return WAKE
        if self.in_follow_up(segment.speaker, segment.start):
            return FOLLOW_UP
        return HOST if segment.speaker == self.host else OTHER

    def _next(self, now: float) -> Segment | None:
        self.queue = [s for s in self.queue if not s.dropped]
        ready = [s for s in self.queue if s.cleared and s.unsent]
        if not ready:
            return None
        fresh = [s for s in ready if now - s.start <= self.max_age_s]
        # Old segments wait until nobody else needs the stream.
        for s in ready:
            if now - s.start > self.max_age_s:
                self.late.add(s.id)
        return min(fresh or ready, key=lambda s: (self.priority(s, now), s.start))

    # Moving audio -------------------------------------------------------------

    def add(self, segment: Segment) -> None:
        self.queue.append(segment)

    def is_late(self, segment: Segment) -> bool:
        return segment.id in self.late

    def _should_yield(self, now: float) -> bool:
        current = self.current
        waiting = self._next(now)
        if current is None or waiting is None:
            return False
        ours, theirs = self.priority(current, now), self.priority(waiting, now)
        if theirs <= FOLLOW_UP and theirs < ours:
            return True
        # Otherwise take turns, and only at a quiet moment, so no word is cut in half.
        turn = self._current_since * FRAME_MS / 1000
        recent = current.levels[max(0, current.sent - 6) : current.sent]
        loudest = max(current.levels[: current.sent] or [0])
        pause = len(recent) == 6 and max(recent) < loudest - 18
        return ours > WAKE and turn >= YIELD_AFTER_S and pause

    def tick(self, now: float) -> None:
        """Push what is due. Call about every 20 ms."""
        elapsed = 0.0 if self._last_tick is None else max(0.0, now - self._last_tick)
        self._last_tick = now
        # Live speech goes out as it arrives; a backlog goes out `fast_forward` times faster.
        self._credit = min(self._credit + elapsed * 1000 / FRAME_MS * self.fast_forward, 100.0)
        while self._credit >= 1:
            if self._gap_left:
                self._push(SILENCE)
                self._gap_left -= 1
                self._credit -= 1
                continue
            if self.current and self._should_yield(now):
                # The rest of this segment goes back to the queue.
                self.queue.append(self.current)
                self._end_turn()
                continue
            if self.current is None:
                self.current = self._next(now)
                if self.current is None:
                    return
                self.queue.remove(self.current)
                self._current_since = 0
            segment = self.current
            if segment.unsent:
                self.map.add(segment, self.pushed_frames * FRAME_MS / 1000, 1, segment.sent)
                self._push(segment.frames[segment.sent])
                segment.sent += 1
                self.speech_frames += 1
                self._current_since += 1
                self._credit -= 1
            elif segment.closed:
                self._end_turn()
            else:
                return  # caught up with someone who is still talking

    def _end_turn(self) -> None:
        self.current = None
        self._gap_left = self.gap_frames

    def _push(self, frame: bytes) -> None:
        self.push(frame)
        self.pushed_frames += 1

    def clear(self) -> None:
        """Transcription was paused: forget everything that is waiting."""
        for segment in [*self.queue, *([self.current] if self.current else [])]:
            segment.dropped = segment.closed = True
        self.queue.clear()
        if self.current:
            self._end_turn()

    @property
    def idle(self) -> bool:
        return self.current is None and not self.queue and not self._gap_left
