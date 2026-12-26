"""Events to the panel and commands from it, over Redis Streams."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections.abc import AsyncIterator

from redis.exceptions import ConnectionError as RedisConnectionError

from ccp_common import messages

log = logging.getLogger(__name__)


class Bus:
    def __init__(self, redis, meeting_id):
        self.redis, self.meeting_id = redis, str(meeting_id)
        self._out: asyncio.Queue = asyncio.Queue()
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        self._task = asyncio.create_task(self._send_loop())

    def emit(self, type_: str, **data) -> None:
        """Queue an event. It keeps its id through retries, so the panel saves it once."""
        assert type_ in messages.EVENT_TYPES, type_
        self._out.put_nowait(messages.envelope(type_, self.meeting_id, data))

    async def _send_loop(self) -> None:
        while True:
            message = await self._out.get()
            while True:
                try:
                    await self.redis.xadd(
                        messages.EVENTS_STREAM, messages.encode(message), maxlen=50_000, approximate=True
                    )
                    break
                except (RedisConnectionError, TimeoutError):
                    log.warning("redis is unreachable, keeping %d events", self._out.qsize() + 1)
                    await asyncio.sleep(1)
            self._out.task_done()

    async def flush(self, timeout: float = 10) -> None:
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self._out.join(), timeout)

    async def close(self) -> None:
        await self.flush()
        if self._task:
            self._task.cancel()

    async def heartbeat(self) -> None:
        self.emit("agent.status", state="alive")
        await self.redis.set(messages.heartbeat_key(self.meeting_id), "1", ex=30)

    async def commands(self) -> AsyncIterator[dict]:
        """Commands sent from now on. A restarted agent must not repeat old ones."""
        stream, last = messages.agent_stream(self.meeting_id), "$"
        with contextlib.suppress(RedisConnectionError):
            info = await self.redis.xrevrange(stream, count=1)
            last = info[0][0] if info else "0"
        while True:
            try:
                reply = await self.redis.xread({stream: last}, block=1000, count=10)
            except (RedisConnectionError, TimeoutError):
                await asyncio.sleep(1)
                continue
            for _, entries in reply or []:
                for last, fields in entries:  # noqa: B007
                    try:
                        yield messages.decode(fields)
                    except ValueError as exc:
                        log.error("bad command: %s", exc)

    async def saved_state(self) -> dict:
        raw = await self.redis.get(messages.state_key(self.meeting_id))
        return json.loads(raw) if raw else {}
