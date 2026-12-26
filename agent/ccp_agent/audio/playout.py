"""What the agent is saying right now, sentence by sentence, on the wall clock."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass


@dataclass
class Said:
    text: str
    start: float
    end: float
    clip: str = ""  # the kind of clip, or "" for a normal sentence
    cut: bool = False


class Playout:
    def __init__(self):
        self.items: deque[Said] = deque()
        self._end = 0.0

    def begin(self, text: str, now: float, clip: str = "") -> Said:
        start = max(now, self._end)
        item = Said(text, start, start, clip)
        self.items.append(item)
        return item

    def extend(self, item: Said, seconds: float, now: float) -> None:
        """More audio arrived. A gap in synthesis pushes the end back."""
        if item.end == item.start:
            item.start = item.end = max(item.start, now)
        item.end = max(item.end, now) + seconds
        self._end = item.end

    def interrupt(self, now: float) -> None:
        kept = [i for i in self.items if i.start < now and i.end > i.start]
        for item in kept:
            if item.end > now:
                item.end, item.cut = now, True
        self.items = deque(kept)
        self._end = now

    def finished(self, now: float) -> list[Said]:
        done = []
        while self.items and self.items[0].end <= now and self.items[0].end > self.items[0].start:
            done.append(self.items.popleft())
        return done

    def speaking(self, now: float) -> bool:
        return any(i.end > now and i.end > i.start for i in self.items)

    @property
    def end(self) -> float:
        return self._end
