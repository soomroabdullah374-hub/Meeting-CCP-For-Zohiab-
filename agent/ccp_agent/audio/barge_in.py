"""Two-stage barge-in: duck first, stop later (section 6.3)."""

from __future__ import annotations

from enum import Enum

from ..wake.matcher import BackChannel


class Action(Enum):
    NONE = "none"
    DUCK = "duck"
    RESTORE = "restore"
    STOP = "stop"


class BargeIn:
    def __init__(self, ignore_ms=250, stop_ms=700, min_words=2, back_channel: BackChannel | None = None):
        self.ignore_ms, self.stop_ms, self.min_words = ignore_ms, stop_ms, min_words
        self.back_channel = back_channel or BackChannel()
        self.reset()

    def reset(self) -> None:
        self.ducked = self.stopped = False
        self.interim = ""

    def heard(self, text: str) -> Action:
        """Interim text from a person while the agent speaks."""
        self.interim = text
        if not self.stopped and self.back_channel.real_words(text) >= self.min_words:
            self.stopped = True
            return Action.STOP
        return Action.NONE

    def update(self, agent_speaking: bool, speech_ms: int) -> Action:
        """speech_ms is the longest continuous non-echo speech of anyone right now."""
        if not agent_speaking:
            self.reset()
            return Action.NONE
        if self.stopped:
            return Action.NONE
        if speech_ms < self.ignore_ms:
            self.interim = ""
            if self.ducked:
                self.ducked = False
                return Action.RESTORE
            return Action.NONE
        # A long "haaaan" or "acha acha" keeps the voice ducked but never stops it.
        if speech_ms >= self.stop_ms and not self.back_channel.is_only(self.interim):
            self.stopped = True
            return Action.STOP
        if not self.ducked:
            self.ducked = True
            return Action.DUCK
        return Action.NONE
