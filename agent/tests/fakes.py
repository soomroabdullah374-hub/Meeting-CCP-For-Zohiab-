"""Stand-ins for the parts that need a network."""

import asyncio
from itertools import count

from ccp_agent.audio.hearing import Utterance
from ccp_agent.director.director import Director
from ccp_agent.providers.broker import Broker
from ccp_agent.providers.llm import ReplayLLM
from ccp_agent.providers.voice import Voice
from ccp_agent.skills.board import Board
from ccp_agent.skills.notes import Notebook
from ccp_agent.wake.matcher import WakeMatcher
from ccp_common.config import Settings

HOST, ALI = "p_1", "p_2"
NAMES = {HOST: "Sana", ALI: "Ali"}
ALL = ["speak", "whiteboard", "browser", "notes"]


class Page:
    """Records what Python asks the bot page to do."""

    def __init__(self):
        self.calls = []
        self.ids = count(1)

    async def __call__(self, name, timeout=15, **args):
        self.calls.append((name, args))
        if name == "whiteboard_open":
            return {"open": True}
        if args.get("op") in ("sticky", "diagram", "heading"):
            return {"id": f"ccp-{next(self.ids)}"}
        if args.get("op") == "export":
            return {"scene": {"elements": []}, "image": ""}
        return {"changed": 1}

    def ops(self, op):
        return [a for n, a in self.calls if a.get("op") == op]


class Rig:
    """A director with a movable clock and everything it says or emits written down."""

    def __init__(self, redis, tmp_path, rules, abilities=ALL, showcase=None, **settings):
        defaults = {"ccp_env": "prod", "llm_model": "m", "tts_replay": True, "filler_after_ms": 60_000}
        self.s = Settings(**(defaults | settings))
        self.time = 1_800_000_000.0
        self.said, self.chats, self.events, self.stops = [], [], [], 0
        self.left = False
        self.page = Page()
        self.llm = ReplayLLM(rules)
        self.follow = {}
        emit = lambda type_, **data: self.events.append((type_, data))  # noqa: E731
        self.broker = Broker(redis, self.s, emit, clock=lambda: self.time)
        self.voice = Voice(self.s, self.broker, None, tmp_path, agent_name="Bolt")
        matcher = WakeMatcher("Bolt", ["بولٹ"])
        self.notebook = Notebook(emit, lambda: list(NAMES.values()))
        self.board = Board(self.page, emit, can_create=True)
        self.d = Director(
            settings=self.s,
            profile={"name": "Bolt", "character_prompt": ""},
            abilities=abilities,
            broker=self.broker,
            llm=self.llm,
            voice=self.voice,
            matcher=matcher,
            notebook=self.notebook,
            board=self.board,
            showcase=showcase,
            say=self.said.append,
            interrupt=self._interrupt,
            chat=self.chats.append,
            answered=lambda who: self.follow.__setitem__(who, self.time),
            emit=emit,
            name_of=lambda t: NAMES.get(t, "Guest"),
            host=HOST,
            clock=lambda: self.time,
            leave=lambda: setattr(self, "left", True),
        )
        self._n = count(1)

    def _interrupt(self):
        self.stops += 1

    def of(self, type_):
        return [d for t, d in self.events if t == type_]

    def spoken(self):
        """What was said, without the cached clips."""
        return [t for t in self.said if t not in self.voice.clip_kinds]

    def clips(self):
        return [self.voice.clip_kinds[t] for t in self.said if t in self.voice.clip_kinds]

    async def hear(self, who, text, *, late=False, follow_up=False, settle=True):
        self.time += 2
        u = Utterance(who, text, self.time - 1.5, self.time - 0.5, late, follow_up, self.time)
        self.d.heard(u, f"l{next(self._n)}")
        if settle:
            await self.settle()

    async def settle(self):
        for _ in range(200):
            await asyncio.sleep(0)
            if not self.d._tasks:
                return
            await asyncio.sleep(0.001)
