"""Find the agent's name and the stop phrase in text. Fixed rules, no LLM (section 6.3)."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from rapidfuzz.distance import OSA

from .normalise import words

STOP_WORDS = ("stop", "ruko", "ruk jao", "رکو", "رک جاؤ", "رک جاو", "اسٹاپ", "سٹاپ", "بس کرو")
BACK_CHANNEL = (
    "haan", "han", "ha", "acha", "achha", "hmm", "hm", "ji", "jee", "theek", "thik", "ok", "okay", "right",
    "ہاں", "ہا", "اچھا", "ہمم", "ہم م", "جی", "ٹھیک", "ٹھیک ہے", "theek hai", "اوکے", "او کے", "رائٹ",
)  # fmt: skip


@dataclass(frozen=True)
class Match:
    heard: str
    start: int  # index of the first matched word
    end: int  # index after the last matched word


class WakeMatcher:
    def __init__(self, name: str, variants: Iterable[str] = (), max_edit_distance: int = 1):
        self.max_edit_distance = max_edit_distance
        # Spaces don't matter: Azure may write "سی سی پی" or "سیسیپی" for one name.
        joined = {"".join(words(v)) for v in (name, *variants)}
        self.targets = sorted(t for t in joined if t)
        self.stop = {tuple(words(w)) for w in STOP_WORDS}

    def _allowed(self, target: str) -> int:
        """Short names must match exactly, or everyday words would wake the agent."""
        return self.max_edit_distance if len(target) >= 4 else 0

    def _windows(self, tokens):
        longest = max((len(t) for t in self.targets), default=0) + self.max_edit_distance + 1
        for i in range(len(tokens)):
            joined = ""
            for j in range(i, len(tokens)):
                joined += tokens[j]
                if len(joined) > longest:
                    break
                yield i, j + 1, joined

    def find(self, text: str) -> Match | None:
        tokens = words(text)
        best = None
        for i, j, joined in self._windows(tokens):
            for target in self.targets:
                allowed = self._allowed(target)
                distance = OSA.distance(joined, target, score_cutoff=allowed)
                # A fuzzy match must share the first letter: names start with a clear consonant.
                if distance <= allowed and (distance == 0 or joined[0] == target[0]):
                    rank = (distance, i, j - i)
                    if best is None or rank < best[0]:
                        best = (rank, Match(" ".join(tokens[i:j]), i, j))
        return best[1] if best else None

    def near_miss(self, text: str) -> str | None:
        """A spelling just outside the limit, for the Agents page's "heard as" list."""
        if self.find(text):
            return None
        tokens = words(text)
        best = None
        for i, j, joined in self._windows(tokens):
            for target in self.targets:
                if len(target) < 3 or abs(len(joined) - len(target)) > 1 or joined[0] != target[0]:
                    continue
                limit = self._allowed(target) + 1
                distance = OSA.distance(joined, target, score_cutoff=limit)
                if distance <= limit and (best is None or distance < best[0]):
                    best = (distance, " ".join(tokens[i:j]))
        return best[1] if best else None

    def is_stop(self, text: str) -> bool:
        """The name followed at once by a stop word, such as "CCP ruko"."""
        match = self.find(text)
        if match is None:
            return False
        rest = tuple(words(text)[match.end :])
        return any(rest[: len(stop)] == stop for stop in self.stop)

    def without_name(self, text: str) -> str:
        match = self.find(text)
        if match is None:
            return " ".join(words(text))
        tokens = words(text)
        return " ".join(tokens[: match.start] + tokens[match.end :])


class BackChannel:
    """Words such as "haan" and "acha" that never stop the agent."""

    def __init__(self, phrases: Iterable[str] = BACK_CHANNEL):
        self.words = {w for phrase in phrases for w in words(phrase)}

    def real_words(self, text: str) -> int:
        return sum(1 for w in words(text) if w not in self.words)

    def is_only(self, text: str) -> bool:
        return bool(words(text)) and self.real_words(text) == 0
