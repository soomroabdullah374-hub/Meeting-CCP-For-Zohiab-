"""One meeting, from joining to leaving."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import uuid
from pathlib import Path

import httpx
from pipecat.workers.runner import WorkerRunner

from ccp_common import expression
from ccp_common.config import Settings

from .audio.barge_in import Action
from .audio.hearing import Hearing, Utterance, silero
from .audio.playout import Playout
from .browser import Browsers
from .bus import Bus
from .clock import now
from .director.context import Line
from .director.director import Director
from .pipeline import build
from .providers.broker import Broker
from .providers.llm import HttpLLM, ReplayLLM
from .providers.stt import AzureSTT, ReplaySTT
from .providers.voice import Voice
from .server import PageError, PageServer
from .skills.board import Board
from .skills.notes import Notebook
from .skills.showcase import Showcase
from .wake.matcher import WakeMatcher

log = logging.getLogger(__name__)
FIXTURES = Path(os.environ.get("FIXTURES_DIR") or Path(__file__).resolve().parents[2] / "fixtures")
EMPTY_ROOM_S = 120
HEARTBEAT_S = 10


class Session:
    def __init__(self, *, meeting_id: str, config: dict, token: str, redis, settings: Settings, jitsi: dict):
        self.meeting_id, self.config, self.redis, self.s = meeting_id, config, redis, settings
        self.bus = Bus(redis, meeting_id)
        self.emit = self.bus.emit
        self.profile = config["agent"]
        self.host = config["host_id"]
        self.people: dict[str, dict] = {}  # jitsi id -> {"token_id", "name"}
        self._names: dict[str, str] = {}  # everyone seen so far, token id -> name
        self._audio_queue: asyncio.Queue = asyncio.Queue()
        self.playout = Playout()
        self.leaving: asyncio.Future = asyncio.get_running_loop().create_future()
        self.saved: dict = {}
        self._empty_since: float | None = None
        self._stt_seconds = 0.0
        self._can_listen = True
        self._tasks: list[asyncio.Task] = []
        self._http = httpx.AsyncClient(timeout=30)

        self.server = PageServer(
            jitsi["url"], on_audio=self._page_audio, on_reference=self._page_reference, on_event=self._page_event
        )
        self.browsers = Browsers(settings, self.server, jitsi, token, config["room"], self._agent_name())
        self.broker = Broker(redis, settings, self.emit)
        self.voice = Voice(
            settings, self.broker, self._http, Path(os.environ.get("CLIP_CACHE", "/tmp/clip-cache")),
            agent_name=self.profile["name"], mode=config.get("voice_mode", "dev"),
            azure_voice=self.profile.get("azure_voice", ""), elevenlabs_voice=self.profile.get("elevenlabs_voice", ""),
            on_switch=lambda mode, reason: self.emit("audit", action="voice.switched", details={"to": mode, "why": reason}),
        )  # fmt: skip
        matcher = WakeMatcher(self.profile["name"], self.profile.get("variants", ()), settings.wake_max_edit_distance)
        self.hearing = Hearing(
            settings, matcher, self.playout, host=self.host, push=lambda frame: self.stt.push(frame),
            make_vad=silero(), on_utterance=self._utterance, on_barge=self._barge, on_stop=self._stop_phrase,
            emit=self.emit,
        )  # fmt: skip
        self.stt = self._make_stt()
        self.board = Board(self.server.command, self.emit, can_create=self.profile.get("affiliation") == "owner")
        self.notebook = Notebook(self.emit, lambda: [p["name"] for p in self.people.values()])
        abilities = config.get("abilities", [])
        self.showcase = None
        if "browser" in abilities:
            self.showcase = Showcase(
                connect=self.browsers.showcase, sites=config.get("sites", []), demos=config.get("demos", []),
                send_frame=self.server.send_image, publish=self._publish_video, say=self._demo_says,
                fps=settings.screencast_fps, max_width=settings.screencast_max_width,
            )  # fmt: skip
        self.worker, self._page_in, self._brain = build(
            self.server, self._hear, self.voice, self.playout, now, lambda text: self.emit("error", message=text[:300])
        )
        self.director = Director(
            settings=settings, profile=self.profile, abilities=abilities, broker=self.broker, llm=self._make_llm(),
            voice=self.voice, matcher=matcher, notebook=self.notebook, board=self.board, showcase=self.showcase,
            say=self._say, interrupt=self._interrupt, chat=self._chat,
            answered=lambda who: self.hearing.floor.answered(who, max(now(), self.playout.end)),
            emit=self.emit, name_of=self._name_of, host=self.host, clock=now, briefing=self._briefing(),
            leave=lambda: self.leave("ended"),
        )  # fmt: skip

    # Setting up ---------------------------------------------------------------

    def _agent_name(self) -> str:
        return f"{self.profile['name']} (AI)"

    def _briefing(self) -> dict:
        """The host's files and agenda. First in, first dropped when the context is full."""
        out: dict = {}
        room = 1500
        for file in self.config.get("files", []):
            if room > 200 and file.get("text"):
                out[f"file: {file['name']}"] = file["text"][:room]
                room -= len(file["text"])
        if self.config.get("agenda"):
            out["agenda"] = self.config["agenda"][:1000]
        return out

    def _make_stt(self):
        def interim(text, offset, duration):
            self.hearing.interim(text, offset, duration, now())

        def final(text, offset, duration):
            self.hearing.final(text, offset, duration, now())

        if self.s.stt_mode == "replay":
            return ReplaySTT(FIXTURES / "transcript.json", interim, final)
        return AzureSTT(self.s, interim, final, lambda text: self.emit("error", message=text[:300]))

    def _make_llm(self):
        return ReplayLLM(FIXTURES / "llm.json") if self.s.llm_replay else HttpLLM(self.s, self._http)

    def _restore(self, saved: dict) -> None:
        """A restarted agent carries on where the old one stopped (section 10)."""
        self.notebook.load(saved.get("notes", []))
        memory = self.director.memory
        memory.summary = saved.get("summary", "")
        noted = {i for n in saved.get("notes", []) for i in n.get("source_lines") or []}
        for line in saved.get("lines", []):
            memory.add(Line(line["id"], line["speaker"], line["text"], line["at"], line.get("is_agent", False)))
            if line["id"] in noted:
                memory.noted = memory.added
        if saved.get("mode") in ("whiteboard", "showcase"):
            self.director.mode = saved["mode"]
        self.director.muted = bool(saved.get("muted"))
        self.hearing.pause(bool(saved.get("paused")))
        if saved.get("voice_mode"):
            self.voice.set_mode(self.config.get("voice_mode", saved["voice_mode"]))

    # Running ------------------------------------------------------------------

    async def run(self) -> str:
        self.bus.start()
        reason = "failed"
        pipeline = None
        try:
            self.saved = await self.bus.saved_state()
            self._restore(self.saved)
            self._can_listen = await self.broker.stt_seconds(0) or self.s.stt_mode == "replay"
            await self.server.start()
            runner = WorkerRunner(handle_sigint=False)
            await runner.add_workers(self.worker)
            pipeline = asyncio.create_task(runner.run())
            self._watch(pipeline)
            if self._can_listen:
                await self.stt.start()
            else:
                self.emit(
                    "error", message="This month's transcription minutes are used up. Talk and transcript are off."
                )
                self.hearing.pause(True)
            await self.browsers.open_page()
            await self.server.command("join", timeout=60)
            await self.server.command("publish_audio", gain=1.0, muted=self.director.muted)
            self.emit("agent.status", state="joined")
            for loop in (self._feed(), self._heartbeat(), self._ticks(), self._seconds(), self._commands()):
                self._watch(asyncio.create_task(loop))
            if not self.saved.get("lines"):
                self.director.clip("hello")
            self._watch(asyncio.create_task(self.voice.warm_up()), may_end=True)
            reason = await self.leaving
        finally:
            await self._close(reason, pipeline)
        return reason

    def _watch(self, task: asyncio.Task, may_end: bool = False) -> None:
        self._tasks.append(task)

        def ended(done):
            if self.leaving.done() or done.cancelled():
                return
            if done.exception():
                self.leaving.set_exception(done.exception())
            elif not may_end:
                self.leaving.set_exception(RuntimeError("a part of the agent stopped"))

        task.add_done_callback(ended)

    def leave(self, reason: str) -> None:
        if not self.leaving.done():
            self.leaving.set_result(reason)

    async def _close(self, reason: str, pipeline) -> None:
        async def attempt(what: str, action, timeout: float):
            try:
                return await asyncio.wait_for(action, timeout)
            except Exception as exc:
                log.warning("%s: %s: %s", what, type(exc).__name__, exc)

        if reason == "ended" and self.playout.speaking(now()):
            await asyncio.sleep(min(6.0, self.playout.end - now()))  # finish the goodbye
        self._agent_lines(now())
        pending = False
        if reason != "failed":
            await attempt("last board save", self.board.save(), 20)
            if self.showcase:
                await attempt("stop showcase", self.showcase.stop(), 5)
            await attempt("leave", self.server.command("leave", timeout=5), 6)
            pending = not await attempt("final notes", self.director.final_notes(), 90)
        for task in self._tasks:
            if task is not pipeline:
                task.cancel()
        await attempt("director", self.director.close(), 5)
        await attempt("pipeline", self.worker.cancel(), 5)
        await attempt("stt", self.stt.close(), 5)
        await attempt("stt meter", self._meter_stt(), 3)
        if reason != "failed":
            unread = self.director.memory.new_lines()
            self.emit(
                "agent.status", state="left", reason=reason, notes_from=unread[0].id if pending and unread else ""
            )
        await attempt("browsers", self.browsers.close(), 10)
        await attempt("server", self.server.close(), 5)
        await self._http.aclose()
        await self.bus.close()

    async def _heartbeat(self) -> None:
        while True:
            await self.bus.heartbeat()
            await self._meter_stt()
            if echoes := self.hearing.take_echo_count():
                self.emit("echo.dropped", count=echoes)
            await asyncio.sleep(HEARTBEAT_S)

    async def _meter_stt(self) -> None:
        # Azure bills the audio it receives, so the gaps between segments count too.
        total = self.hearing.floor.pushed_frames * 0.02
        seconds, self._stt_seconds = total - self._stt_seconds, total
        if seconds <= 0 or self.s.stt_mode == "replay":
            return
        if not await self.broker.stt_seconds(seconds) and self._can_listen:
            self._can_listen = False
            self.hearing.pause(True)
            self.emit("error", message="This month's transcription minutes are used up. Talk and transcript are off.")

    async def _ticks(self) -> None:
        while True:
            self.hearing.tick(now())
            await asyncio.sleep(0.02)

    async def _seconds(self) -> None:
        ends_at = float(self.config["ends_at"])
        count = 0
        while True:
            await asyncio.sleep(1)
            count += 1
            at = now()
            self._agent_lines(at)
            await self.director.tick()
            if count % 60 == 0:
                try:
                    await self.board.save()
                except PageError as exc:
                    log.warning("board save: %s", exc)
            if self.people:
                self._empty_since = None
            else:
                self._empty_since = self._empty_since or at
                if at - self._empty_since >= EMPTY_ROOM_S:
                    self.leave("empty")
            if at >= ends_at:
                self.leave("time_limit")

    async def _commands(self) -> None:
        async for message in self.bus.commands():
            kind, data = message["type"], message["data"]
            log.info("command %s", kind)
            if kind == "agent.stop":
                if data.get("reason") == "ended":
                    self.director.clip("goodbye")
                    await asyncio.sleep(0.5)  # let its audio start before we decide how long to wait
                self.leave(data.get("reason") or "ended")
            elif kind in ("agent.mute", "agent.unmute"):
                self.director.mute(kind == "agent.mute")
                await self.server.command("publish_audio", muted=self.director.muted)
            elif kind == "agent.say":
                self.director.say(str(data.get("text", ""))[:400])
            elif kind == "agent.set_mode":
                self.director.set_mode(data.get("mode", ""))
            elif kind == "agent.set_voice":
                self.voice.set_mode(data.get("voice_mode", "dev"))
            elif kind == "agent.stop_browser" and self.showcase:
                self.director.spawn(self.showcase.stop())
            elif kind in ("agent.pause_listening", "agent.resume_listening"):
                self.hearing.pause(kind == "agent.pause_listening" or not self._can_listen)

    # Speech out ---------------------------------------------------------------

    def _say(self, text: str) -> None:
        self.director.spawn(self._brain.speak(text))

    def _interrupt(self) -> None:
        self.playout.interrupt(now())
        self.director.spawn(self._cut_off())

    async def _cut_off(self) -> None:
        await self.server.command("publish_audio", clear=True, gain=1.0)
        await self._brain.broadcast_interruption()

    async def _demo_says(self, text: str) -> None:
        """Demo steps wait until the sentence has been heard."""
        self.director.tell(text)
        await asyncio.sleep(0.6)
        while self.playout.speaking(now()):
            await asyncio.sleep(0.1)

    def _agent_lines(self, at: float) -> None:
        """Lines go to the transcript once they were really said."""
        for said in self.playout.finished(at):
            text = expression.plain(said.text) + (" …" if said.cut else "")
            if said.clip in ("filler", "ok", "yes"):
                continue
            line_id = uuid.uuid4().hex[:16]
            self.director.memory.add(Line(line_id, self.profile["name"], text, said.start, True))
            self.emit(
                "transcript.line", id=line_id, token_id="agent", speaker=self.profile["name"], text=text,
                started_at=said.start, ended_at=said.end, is_agent=True, is_late=False,
            )  # fmt: skip

    def _chat(self, text: str) -> None:
        self.director.spawn(self.server.command("send_chat", text=text[:3000]))

    async def _publish_video(self, on: bool) -> None:
        if on:
            width = self.s.screencast_max_width
            await self.server.command("publish_video", width=width, height=width * 9 // 16)
        else:
            await self.server.command("unpublish_video")

    # Hearing ------------------------------------------------------------------

    def _page_audio(self, jitsi_id: str, at: float, pcm: bytes) -> None:
        # Through the pipeline, in order; the frame reaches _hear in the Brain processor.
        self._audio_queue.put_nowait((jitsi_id, at, pcm))

    async def _feed(self) -> None:
        while True:
            await self._page_in.hear(*await self._audio_queue.get())

    def _hear(self, jitsi_id: str, at: float, pcm: bytes) -> None:
        self.hearing.audio(jitsi_id, at, pcm, now())

    def _page_reference(self, at: float, pcm: bytes) -> None:
        self.hearing.reference(at, pcm, now())

    def _utterance(self, u: Utterance) -> None:
        line_id = uuid.uuid4().hex[:16]
        self.emit(
            "transcript.line", id=line_id, token_id=u.speaker, speaker=self._name_of(u.speaker), text=u.text,
            started_at=u.start, ended_at=u.end, is_agent=False, is_late=u.late,
        )  # fmt: skip
        self.director.heard(u, line_id)

    def _barge(self, action: Action) -> None:
        if action is Action.STOP:
            self.director.stop_talking()
        else:
            gain = self.s.barge_duck_level if action is Action.DUCK else 1.0
            self.director.spawn(self.server.command("publish_audio", gain=gain))

    def _stop_phrase(self, speaker: str) -> None:
        self.director.stop_talking()
        if self.showcase:
            self.showcase.stop_demo()
        self.emit("audit", action="agent.stopped", details={"by": speaker})

    # The bot page -------------------------------------------------------------

    def _name_of(self, token_id: str) -> str:
        return self._names.get(token_id, "Guest")

    def _page_event(self, event: str, data: dict) -> None:
        if event == "participant":
            self._participant(data)
        elif event == "board":
            self.board.update(data.get("items", []))
        elif event == "metadata":
            self.emit("audit", action="jitsi.metadata", details={"key": str(data.get("key"))[:60]})
        elif event == "removed":
            self.leave("removed")
        elif event in ("failed", "page.closed"):
            if not self.leaving.done():
                self.leaving.set_exception(PageError(f"{event}: {str(data.get('reason', ''))[:200]}"))
        elif event == "log":
            log.warning("page: %s", str(data.get("text"))[:500])

    def _participant(self, data: dict) -> None:
        jitsi_id = str(data.get("jitsi_id"))
        if data.get("state") == "left":
            person = self.people.pop(jitsi_id, None)
            self.hearing.names.pop(jitsi_id, None)
            if person:
                self.hearing.gone(person["token_id"])
        else:
            token_id = str(data.get("token_id") or f"j_{jitsi_id}")
            name = str(data.get("name") or "Guest")[:60]
            person = self.people[jitsi_id] = {"token_id": token_id, "name": name}
            self.hearing.names[jitsi_id] = token_id
            self._names[token_id] = name
        if person:
            self.emit(
                "participant", token_id=person["token_id"], jitsi_id=jitsi_id,
                state="left" if data.get("state") == "left" else "joined",
            )  # fmt: skip


async def write_late_notes(*, meeting_id: str, config: dict, redis, settings: Settings) -> bool:
    """The notes job that waited for budget (L3 in section 6.8). No browser, no voice."""
    bus = Bus(redis, meeting_id)
    bus.start()
    saved = await bus.saved_state()
    async with httpx.AsyncClient(timeout=30) as http:
        broker = Broker(redis, settings, bus.emit)
        notebook = Notebook(bus.emit)
        notebook.load(saved.get("notes", []))
        director = Director(
            settings=settings, profile=config["agent"], abilities=["notes"], broker=broker,
            llm=ReplayLLM(FIXTURES / "llm.json") if settings.llm_replay else HttpLLM(settings, http),
            voice=None, matcher=WakeMatcher(config["agent"]["name"]), notebook=notebook,
            board=Board(None, bus.emit, can_create=False), showcase=None, say=lambda t: None, interrupt=lambda: None,
            chat=lambda t: None, answered=lambda w: None, emit=bus.emit, name_of=lambda t: t, host="", clock=now,
        )  # fmt: skip
        director.memory.summary = saved.get("summary", "")
        for line in saved.get("lines", []):
            director.memory.add(
                Line(line["id"], line["speaker"], line["text"], line["at"], line.get("is_agent", False))
            )
        done = await director.final_notes()
        bus.emit("agent.status", state="notes_done" if done else "notes_waiting")
    with contextlib.suppress(Exception):
        await bus.close()
    return done
