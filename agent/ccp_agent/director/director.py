"""The director decides what to do with what was heard (section 6.6)."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from ccp_common import expression
from ccp_common.config import Settings

from ..audio.hearing import Utterance
from ..providers.broker import L0, L3, Broker
from ..providers.llm import LLMError, RateLimited, Reply, estimate_tokens, sentences
from ..providers.voice import Voice
from ..skills.board import Board
from ..skills.brainstorm import Brainstorm
from ..skills.notes import Notebook
from ..skills.showcase import NeedsYes, Showcase
from ..wake.matcher import WakeMatcher
from . import commands, context
from .context import Line, Memory
from .tools import ToolBox

log = logging.getLogger(__name__)
MAX_TOOL_ROUNDS = 3
CONFIRM_S = 30


@dataclass
class Pending:
    """Something that waits for the host's yes."""

    question: NeedsYes
    until: float
    done: asyncio.Future | None = None


@dataclass
class Turn:
    speaker: str
    request: str
    heard: Utterance
    task: asyncio.Task | None = None
    spoke: bool = False
    timing: dict = field(default_factory=dict)


class Director:
    def __init__(
        self,
        *,
        settings: Settings,
        profile: dict,
        abilities: list[str],
        broker: Broker,
        llm,
        voice: Voice,
        matcher: WakeMatcher,
        notebook: Notebook,
        board: Board,
        showcase: Showcase | None,
        say: Callable[[str], None],
        interrupt: Callable[[], None],
        chat: Callable[[str], None],
        answered: Callable[[str], None],
        emit: Callable[..., None],
        name_of: Callable[[str], str],
        host: str,
        clock: Callable[[], float],
        briefing: dict | None = None,
        leave: Callable[[], None] = lambda: None,
    ):
        self.s, self.profile, self.broker, self.llm, self.voice = settings, profile, broker, llm, voice
        self.abilities = frozenset(abilities)
        self.matcher, self.notebook, self.board, self.showcase = matcher, notebook, board, showcase
        self._say, self._interrupt, self.chat, self.answered = say, interrupt, chat, answered
        self.emit, self.name_of, self.host, self.clock, self.leave = emit, name_of, host, clock, leave
        self.briefing = briefing or {}
        self.memory = Memory()
        self.brainstorm = Brainstorm()
        self.mode = "notes"
        self.muted = False
        self.turn: Turn | None = None
        self.pending: Pending | None = None
        self._told_empty = self._told_cap = False
        self._last_notes = clock()
        self._notes_lock = asyncio.Lock()
        self._tasks: set[asyncio.Task] = set()
        self.tools = ToolBox(abilities, self._handlers())

    # Speaking -----------------------------------------------------------------

    @property
    def can_speak(self) -> bool:
        return "speak" in self.abilities and not self.muted

    def say(self, text: str) -> bool:
        if not self.can_speak or not expression.plain(text):
            return False
        self._say(text)
        return True

    def clip(self, kind: str) -> None:
        if self.can_speak:
            self._say(self.voice.pick(kind))

    def tell(self, text: str) -> None:
        """Say it, or write it in the chat when the voice is off."""
        if not self.say(text):
            self.chat(expression.plain(text))

    def mute(self, muted: bool) -> None:
        self.muted = muted
        if muted:
            self.stop_talking()

    def stop_talking(self) -> None:
        """The stop phrase or a real interruption: no more speech from this turn."""
        turn, self.turn = self.turn, None
        if turn and turn.task and not turn.task.done():
            turn.task.cancel()
        self._interrupt()

    def spawn(self, coroutine) -> asyncio.Task:
        task = asyncio.ensure_future(coroutine)
        self._tasks.add(task)

        def finished(done):
            self._tasks.discard(done)
            if not done.cancelled() and done.exception():
                log.error("task failed", exc_info=done.exception())
                self.emit("error", message=f"{type(done.exception()).__name__}: {str(done.exception())[:200]}")

        task.add_done_callback(finished)
        return task

    # Hearing ------------------------------------------------------------------

    def heard(self, u: Utterance, line_id: str) -> None:
        now = self.clock()
        self.memory.add(Line(line_id, self.name_of(u.speaker), u.text, u.start))
        self.brainstorm.heard(now)
        if u.late:
            return
        named = self.matcher.find(u.text)
        if self.matcher.is_stop(u.text):
            return  # already acted on in interim text
        if self._confirmation(u, now):
            return
        if not named and not u.follow_up:
            if self.brainstorm.is_idea(u.text) and "whiteboard" in self.abilities:
                self.spawn(self._idea(u))
            return
        request = self.matcher.without_name(u.text) if named else u.text
        if not request.strip():
            self.clip("yes")
            self.answered(u.speaker)
            return
        command = commands.match(request)
        if command and self.command(command, u):
            return
        self._start_turn(Turn(u.speaker, u.text if named else request, u))

    def _confirmation(self, u: Utterance, now: float) -> bool:
        """Only the host can say yes, and only for the question that was asked."""
        pending = self.pending
        if pending is None or u.speaker != self.host:
            return False
        if now > pending.until:
            self._settle(False)
            return False
        answer = commands.answer(self.matcher.without_name(u.text))
        if answer is None:
            return False
        self._settle(answer)
        return True

    def _settle(self, yes: bool) -> None:
        pending, self.pending = self.pending, None
        if pending is None:
            return
        self.emit(
            "audit", action="agent.confirmed" if yes else "agent.refused", details={"what": pending.question.what}
        )
        if pending.done and not pending.done.done():
            pending.done.set_result(yes)
        elif yes:
            self.spawn(self._do_confirmed(pending.question))
        else:
            self.clip("ok")

    async def _do_confirmed(self, question: NeedsYes) -> None:
        try:
            await question.action()
            self.clip("ok")
        except Exception as exc:
            log.warning("confirmed action failed: %s", exc)
            self.clip("error")

    async def ask_host(self, question: NeedsYes) -> bool:
        """For demo scripts, which wait for the answer."""
        self._settle(False)
        done = asyncio.get_running_loop().create_future()
        self.pending = Pending(question, self.clock() + CONFIRM_S, done)
        self.tell(f"کیا میں یہ کر دوں؟ {question.what}")
        self.answered(self.host)
        try:
            return await asyncio.wait_for(done, CONFIRM_S)
        except TimeoutError:
            self.pending = None
            return False

    async def _idea(self, u: Utterance) -> None:
        name = self.name_of(u.speaker)
        result = await self.board.add_sticky(u.text, name, "")
        self.brainstorm.ideas.append({"id": result["id"], "text": u.text, "author": name})

    # Fixed commands -----------------------------------------------------------

    def command(self, name: str, u: Utterance | None = None) -> bool:
        """Fixed words, no LLM call. False sends the words to the talk lane after all."""
        if name == "mute":
            self.mute(True)
            self.emit("audit", action="agent.muted", details={"by": "voice"})
        elif name == "unmute":
            self.mute(False)
            self.clip("ok")
        elif name == "show_notes":
            self.chat(self.notebook.as_chat())
            self.clip("ok")
        elif name == "goodbye":
            # Only the host sends the agent away; for anyone else it is just politeness.
            self.clip("goodbye")
            if u is not None and u.speaker == self.host:
                self.leave()
        elif name == "tidy" and "whiteboard" in self.abilities:
            self.spawn(self._then_ok(self.board.tidy()))
        elif name == "mode:whiteboard" and "whiteboard" in self.abilities:
            self.set_mode("whiteboard")
        elif name == "mode:notes":
            self.set_mode("notes")
            self.clip("ok")
        elif name == "stop_showcase" and self.showcase and self.showcase.sharing:
            self.spawn(self._then_ok(self._stop_showcase()))
        elif name == "next_step" and self.brainstorm.active:
            self.spawn(self._next_step(u))
        else:
            return False
        if u is not None:
            self.answered(u.speaker)
        return True

    async def _then_ok(self, action) -> None:
        try:
            await action
            self.clip("ok")
        except Exception as exc:
            log.warning("command failed: %s", exc)
            self.clip("error")

    def set_mode(self, mode: str) -> None:
        needs = {"brainstorm": "whiteboard", "whiteboard": "whiteboard", "showcase": "browser"}.get(mode)
        if mode not in ("notes", "brainstorm", "whiteboard", "showcase") or (needs and needs not in self.abilities):
            return
        if mode == self.mode:
            return
        old, self.mode = self.mode, mode
        self.emit("mode.changed", mode=mode)
        if old == "showcase" and self.showcase and self.showcase.sharing:
            self.spawn(self.showcase.stop())
        if old == "brainstorm":
            self.brainstorm.step = "done"
        if mode in ("whiteboard", "brainstorm"):
            self.spawn(self._then_ok(self.board.open()) if mode == "whiteboard" else self.board.open())
        if mode == "brainstorm" and not self.brainstorm.active:
            self.tell("برین اسٹورم کے لیے ایک واضح سوال بتائیے۔")
            self.answered(self.host)

    # Talk lane ----------------------------------------------------------------

    def _start_turn(self, turn: Turn) -> None:
        old = self.turn
        if old and old.task and not old.task.done() and not old.spoke:
            # Someone added to a question before the answer began: answer both together.
            old.task.cancel()
            if old.speaker == turn.speaker:
                turn.request = f"{old.request} {turn.request}"
        self.turn = turn
        turn.task = self.spawn(self._talk(turn))

    def _messages(self, turn: Turn, tools, limit: int, short: bool) -> list[dict]:
        extra = dict(self.briefing)
        if self.brainstorm.active:
            extra["brainstorm"] = self.brainstorm.state()
        if self.pending:
            extra["waiting_for_hosts_yes"] = self.pending.question.what
        return context.talk_messages(
            profile=self.profile, abilities=self.abilities, memory=self.memory,
            speaker=self.name_of(turn.speaker) + (" (host)" if turn.speaker == self.host else ""),
            request=turn.request, now=self.clock(), max_tokens=limit, tools=tools,
            board=self.board.listing() if "whiteboard" in self.abilities else None,
            mode=self.mode, extra=extra, short=short,
        )  # fmt: skip

    async def _filler(self, turn: Turn) -> None:
        await asyncio.sleep(max(0.0, self.s.filler_after_ms / 1000 - (self.clock() - turn.heard.heard_at)))
        if not turn.spoke:
            self.clip("filler")

    async def _talk(self, turn: Turn) -> None:
        if not self.can_speak:
            return
        tools = self.tools.specs
        messages = self._messages(turn, tools, self.s.talk_max_context_tokens, False)
        grant = await self.broker.talk(estimate_tokens(messages) + estimate_tokens(tools))
        if grant is None:
            self._refused()
            return
        if grant.short:
            messages = self._messages(turn, tools, grant.max_context, True)
        filler = asyncio.create_task(self._filler(turn))
        try:
            retried = False
            rounds = 0
            history: list[dict] = []
            while rounds < MAX_TOOL_ROUNDS:
                try:
                    reply = await self._ask(turn, grant, messages + history, tools)
                except LLMError as exc:
                    log.warning("talk lane: %s", exc)
                    self.emit("error", message=f"LLM: {str(exc)[:200]}")
                    if isinstance(exc, RateLimited):
                        await self.broker.rate_limited(grant.provider)
                    # One try with the other provider, unless half an answer is already out.
                    if retried or (turn.spoke and not history):
                        raise
                    retried = True
                    grant = await self.broker.talk_fallback(self.s.talk_fallback_context_tokens)
                    if grant is None:
                        raise
                    room = max(800, grant.max_context - (estimate_tokens(history) if history else 0))
                    messages = self._messages(turn, tools, room, True)
                    continue
                if not reply.tool_calls:
                    break
                history += await self._run_tools(reply)
                rounds += 1
                if rounds < MAX_TOOL_ROUNDS:
                    grant = await self.broker.talk(estimate_tokens(messages) + estimate_tokens(history))
                    if grant is None:
                        break
            if not turn.spoke:
                self.clip("ok" if history else "error")
        except LLMError:
            if not turn.spoke:
                self.clip("error")
        finally:
            filler.cancel()
            self.answered(turn.speaker)
            if self.turn is turn:
                self.turn = None

    async def _ask(self, turn: Turn, grant, messages, tools) -> Reply:
        started = time.monotonic()
        result: list[Reply] = []
        stream = self.llm.stream(
            grant.provider, grant.model, messages, tools=tools or None, max_tokens=200 if grant.short else 500
        )
        async for sentence in sentences(stream, result.append):
            if "llm_first_sentence_ms" not in turn.timing:
                turn.timing["llm_first_sentence_ms"] = round((time.monotonic() - started) * 1000)
                turn.timing["stt_ms"] = round((turn.heard.heard_at - turn.heard.end) * 1000)
                turn.timing["heard_to_sentence_ms"] = round((self.clock() - turn.heard.end) * 1000)
                self.emit("turn.timing", provider=grant.provider, level=grant.level, **turn.timing)
            turn.spoke = self.say(sentence) or turn.spoke
        reply = result[0] if result else Reply()
        await self.broker.spent(grant, reply.tokens or estimate_tokens(messages))
        return reply

    async def _run_tools(self, reply: Reply) -> list[dict]:
        calls = reply.tool_calls[:4]
        out = [
            {
                "role": "assistant",
                "content": reply.text or None,
                "tool_calls": [
                    {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": c.arguments or "{}"}}
                    for c in calls
                ],
            }
        ]
        for call in calls:
            result = await self.tools.run(call.name, call.arguments)
            self.emit("audit", action=f"tool.{call.name}"[:60], details={"ok": bool(result.get("ok"))})
            content = json.dumps(result, ensure_ascii=False)
            out.append({"role": "tool", "tool_call_id": call.id, "content": content[:6000]})
        return out

    def _refused(self) -> None:
        if self.broker.talk_used >= self.s.talk_max_per_meeting and self.broker.level < L3:
            if not self._told_cap:
                self._told_cap = True
                self.chat("اس میٹنگ کے لیے جوابات کی حد پوری ہو گئی ہے۔ نوٹس بنتے رہیں گے۔")
            return
        if not self._told_empty:
            self._told_empty = True
            self.clip("budget_empty")

    # Tools --------------------------------------------------------------------

    def _handlers(self) -> dict:
        return {
            "add_note": self._add_note,
            "get_notes": self._get_notes,
            "draw_diagram": self._board_tool(self.board.draw_diagram),
            "add_sticky": self._board_tool(self.board.add_sticky),
            "group_stickies": self._board_tool(self.board.group_stickies),
            "edit_board": self._board_tool(self.board.edit_board),
            "remove_from_board": self._board_tool(self.board.remove_from_board),
            "start_brainstorm": self.start_brainstorm,
            **(
                {
                    "open_showcase": self._open_showcase,
                    "browse": self._browse,
                    "run_demo": self._run_demo,
                    "stop_showcase": self._stop_showcase,
                }
                if self.showcase
                else {}
            ),
        }

    async def _guard(self, action) -> dict:
        """Turn "needs a yes" into something the LLM can ask about."""
        try:
            return await action
        except NeedsYes as question:
            self._settle(False)
            self.pending = Pending(question, self.clock() + CONFIRM_S)
            return {"done": False, "needs_yes_from_host": question.what, "next": "Ask the host for a yes, then stop."}

    def _board_tool(self, method):
        async def run(**args):
            if self.mode == "notes":
                self.set_mode_quietly("whiteboard")
            return await self._guard(method(**args))

        return run

    def set_mode_quietly(self, mode: str) -> None:
        self.mode = mode
        self.emit("mode.changed", mode=mode)

    async def _add_note(self, type, text, owner="", due=""):  # noqa: A002
        last = [line.id for line in list(self.memory.lines)[-1:]]
        return {"id": self.notebook.add(type, text, owner, due, last)["id"]}

    async def _get_notes(self, type=None):  # noqa: A002
        return {"notes": self.notebook.listing(type)[-25:]}

    async def start_brainstorm(self, question: str):
        await self.board.heading(question)
        self.brainstorm.start(question, self.clock())
        if self.mode != "brainstorm":
            self.set_mode_quietly("brainstorm")
        return self.brainstorm.state()

    async def _next_step(self, u: Utterance | None) -> None:
        step = self.brainstorm.advance()
        if step == "done":
            self.set_mode("whiteboard")
            self.clip("ok")
            return
        # The words for this step come from the talk lane, so it counts as one normal turn.
        speaker = u.speaker if u else self.host
        heard = u or Utterance(speaker, "", self.clock(), self.clock(), heard_at=self.clock())
        self._start_turn(Turn(speaker, f"Do the brainstorm step '{step}' now.", heard))

    async def _open_showcase(self, url):
        result = await self.showcase.open(url)
        if self.mode != "showcase":
            self.set_mode_quietly("showcase")
        return result

    async def _browse(self, **args):
        return await self._guard(self.showcase.browse(**args))

    async def _run_demo(self, name):
        result = await self.showcase.run_demo(name, self.ask_host)
        if self.mode != "showcase":
            self.set_mode_quietly("showcase")
        return result

    async def _stop_showcase(self):
        await self.showcase.stop()
        if self.mode == "showcase":
            self.set_mode_quietly("notes")
        return {}

    # Background lane ----------------------------------------------------------

    async def tick(self) -> None:
        """Called every second."""
        now = self.clock()
        if self.pending and now > self.pending.until and self.pending.done is None:
            self.pending = None
        if self.brainstorm.needs_nudge(now) and self.can_speak and not (self.turn or self.pending):
            heard = Utterance(self.host, "", now, now, heard_at=now)
            self._start_turn(
                Turn(
                    self.host, "The room is quiet. Offer one new idea or one short question for the brainstorm.", heard
                )
            )
        interval = self.broker.notes_interval_min()
        if (
            interval is not None
            and now - self._last_notes >= interval * 60
            and self.memory.new_words() >= self.s.notes_min_new_words
            and not self._notes_lock.locked()
        ):
            self._last_notes = now
            self.spawn(self.write_notes())

    async def write_notes(self, *, final: bool = False) -> bool:
        """One background call. True when every line so far has been covered."""
        async with self._notes_lock:
            lines = self.memory.new_lines()
            if not lines:
                return True
            stickies = []
            if self.brainstorm.step == "collect" and self.broker.level == L0:
                stickies = [{"id": i["id"], "text": i["text"]} for i in self.brainstorm.ideas]
            limit = self.s.background_max_context_tokens
            messages, used = self.notebook.messages(lines, self.memory.summary, limit, stickies)
            grant = await self.broker.background(estimate_tokens(messages), final=final)
            if grant is None:
                return False
            try:
                result: list[Reply] = []
                text = ""
                async for piece in self.llm.stream(
                    grant.provider, grant.model, messages, json_mode=True, max_tokens=1500
                ):
                    if isinstance(piece, Reply):
                        result.append(piece)
                    else:
                        text += piece
                await self.broker.spent(grant, result[0].tokens if result else estimate_tokens(messages))
                reply = json.loads(text)
                if not isinstance(reply, dict):
                    raise ValueError("not an object")
            except RateLimited:
                await self.broker.rate_limited(grant.provider)
                return False
            except (LLMError, ValueError) as exc:
                log.warning("background lane: %s", exc)
                self.emit("error", message=f"Notes: {str(exc)[:200]}")
                return False
            self.notebook.apply(reply, used)
            self.memory.noted += len(used)
            if summary := str(reply.get("summary") or "").strip():
                self.memory.summary = summary[:4000]
                self.emit("summary.saved", text=self.memory.summary)
            if stickies and self.brainstorm.step == "collect":
                self.brainstorm.suggested_groups = reply.get("groups") or []
            return len(used) == len(lines)

    async def final_notes(self) -> bool:
        """Up to three calls at the end. False means that the notes wait for tomorrow's budget."""
        for attempt in range(3):
            if await self.write_notes(final=True):
                return True
            if attempt < 2:
                await asyncio.sleep(2)
        return not self.memory.new_lines()

    async def close(self) -> None:
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)


__all__ = ["Director", "Pending", "Turn"]
