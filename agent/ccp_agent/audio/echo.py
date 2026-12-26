"""Two echo filters (sections 6.2.2 and 6.2.8). All times are seconds on one clock."""

from __future__ import annotations

from collections import deque

import numpy as np
from rapidfuzz import fuzz

from ccp_common import expression

from ..wake.normalise import normalise

FRAME_MS = 20
SILENCE_DB = -90.0


def level_db(pcm: bytes) -> float:
    if len(pcm) < 2:
        return SILENCE_DB
    samples = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768
    rms = float(np.sqrt(np.mean(samples * samples)))
    return max(SILENCE_DB, 20 * np.log10(rms + 1e-9))


class EchoGate:
    """Audio level: compares a participant's loudness curve with the agent's own output."""

    MIN_LAG_MS, MAX_LAG_MS = 40, 600
    MIN_FRAMES = 12  # 240 ms: less is too short to compare
    MATCH = 0.75

    def __init__(self, tail_ms: int = 500, boost_db: float = 6.0):
        self.tail = tail_ms / 1000
        self.boost_db = boost_db
        self.reference: deque[tuple[float, float]] = deque(maxlen=20_000 // FRAME_MS)
        self.last_sound = float("-inf")

    def add_reference(self, at: float, pcm: bytes) -> None:
        """One 20 ms frame of what the agent is really playing, after ducking."""
        db = level_db(pcm)
        self.reference.append((at, db))
        if db > -60:
            self.last_sound = at

    def active(self, at: float) -> bool:
        """True while the agent speaks and for the tail after it."""
        return at - self.last_sound <= self.tail

    def could_be_echo(self, at: float) -> bool:
        """An echo can arrive up to MAX_LAG_MS late, which may be after the tail."""
        return self.active(at) or at - self.last_sound <= self.MAX_LAG_MS / 1000 + 0.1

    def threshold(self, at: float, base_db: float) -> float:
        return base_db + self.boost_db if self.active(at) else base_db

    def matches(self, start: float, levels: list[float]) -> bool:
        """Is this 20 ms loudness curve a delayed copy of the agent's output?"""
        if len(levels) < self.MIN_FRAMES or not self.reference:
            return False
        if start - self.MAX_LAG_MS / 1000 > self.last_sound:
            return False
        levels = levels[: 3000 // FRAME_MS]
        step = FRAME_MS / 1000
        first = start - self.MAX_LAG_MS / 1000
        count = len(levels) + (self.MAX_LAG_MS - self.MIN_LAG_MS) // FRAME_MS + 1
        curve = np.full(count, SILENCE_DB, dtype=np.float32)
        for at, db in self.reference:
            i = round((at - first) / step)
            if 0 <= i < count:
                curve[i] = db
        heard = np.clip(np.asarray(levels, dtype=np.float32), -60, 0)
        curve = np.clip(curve, -60, 0)
        if heard.std() < 1.0:
            return False
        for lag in range(count - len(heard) + 1):
            window = curve[lag : lag + len(heard)]
            if window.std() < 1.0:
                continue
            if float(np.corrcoef(heard, window)[0, 1]) >= self.MATCH:
                return True
        return False


class TranscriptFilter:
    """Text level: drops lines that repeat what the agent just said."""

    WINDOW_S = 10.0

    def __init__(self, similarity: float = 70.0):
        self.similarity = similarity
        self.said: deque[tuple[float, float, str]] = deque(maxlen=40)

    def agent_said(self, start: float, end: float, text: str) -> None:
        text = normalise(expression.plain(text))
        if text:
            self.said.append((start, end, text))

    def is_echo(self, start: float, end: float, text: str) -> bool:
        line = normalise(text)
        if not line:
            return False
        recent = [(s, e, t) for s, e, t in self.said if e >= start - self.WINDOW_S and s <= end]
        # The line must overlap the agent's speech, give or take the echo's delay.
        if not any(s <= end and e + 1.0 >= start for s, e, _ in recent):
            return False
        whole = " ".join(t for _, _, t in recent)
        scores = [fuzz.ratio(line, t) for _, _, t in recent] + [fuzz.ratio(line, whole)]
        # An echo is often only part of a sentence. Very short lines match anything, so skip them.
        if len(line) >= 10:
            scores.append(fuzz.partial_ratio(line, whole))
        return max(scores) >= self.similarity
