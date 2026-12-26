"""The brainstorm flow (section 7.3). Steps move in code; the LLM only finds the words."""

from __future__ import annotations

from dataclasses import dataclass, field

STEPS = ("collect", "group", "pick", "tasks", "done")
QUIET_S = 20
MAX_NUDGES = 2


@dataclass
class Brainstorm:
    question: str = ""
    step: str = "done"
    ideas: list[dict] = field(default_factory=list)  # {"id", "text", "author"}
    nudges: int = 0
    last_heard: float = 0.0
    suggested_groups: list[dict] = field(default_factory=list)  # made by the background lane at L0

    @property
    def active(self) -> bool:
        return self.step != "done"

    def start(self, question: str, now: float) -> None:
        self.question, self.step, self.ideas, self.nudges = question, "collect", [], 0
        self.last_heard, self.suggested_groups = now, []

    def heard(self, now: float) -> None:
        self.last_heard = now

    def is_idea(self, text: str) -> bool:
        return self.step == "collect" and len(text.split()) >= 3

    def needs_nudge(self, now: float) -> bool:
        if self.step == "collect" and self.nudges < MAX_NUDGES and now - self.last_heard >= QUIET_S:
            self.nudges += 1
            self.last_heard = now
            return True
        return False

    def advance(self) -> str:
        self.step = STEPS[min(STEPS.index(self.step) + 1, len(STEPS) - 1)]
        return self.step

    def state(self) -> dict:
        """For the talk lane, so that the host can skip or repeat a step by asking."""
        guide = {
            "collect": "Collecting ideas. Every spoken idea becomes a sticky by itself.",
            "group": "Group the stickies with group_stickies, then say the group names only.",
            "pick": "Ask the host which ideas win.",
            "tasks": "Save each winner with add_note as a task, and ask who owns each one.",
        }
        state = {
            "question": self.question,
            "step": self.step,
            "what_to_do": guide.get(self.step, ""),
            "ideas": self.ideas[-40:],
        }
        if self.step == "group" and self.suggested_groups:
            state["suggested_groups"] = self.suggested_groups
        return state
