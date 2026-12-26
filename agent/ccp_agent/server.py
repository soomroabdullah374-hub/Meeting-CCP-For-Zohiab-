"""The local server between Python and the bot page (section 6.1). Listens on 127.0.0.1 only."""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import itertools
import json
import logging
import os
import secrets
import struct
from collections.abc import Callable
from pathlib import Path

from aiohttp import WSMsgType, web

from .director import capability

log = logging.getLogger(__name__)
PAGE_DIR = Path(os.environ.get("BOTPAGE_DIR") or Path(__file__).resolve().parent.parent / "botpage" / "dist")
SECRET_WAIT_S = 1.0
VOICE, IMAGE = b"\x01", b"\x02"  # first byte of what Python sends
PARTICIPANT, REFERENCE = 1, 2  # first byte of what the page sends


class PageError(RuntimeError):
    pass


def csp(jitsi_url: str, port: int) -> str:
    """Scripts from our own files, connections only to Jitsi and this socket."""
    host = jitsi_url.split("://", 1)[1].rstrip("/")
    return "; ".join(
        [
            "default-src 'none'",
            "script-src 'self' 'wasm-unsafe-eval'",
            "worker-src 'self' blob:",
            "style-src 'self' 'unsafe-inline'",
            "font-src 'self' data:",
            "img-src 'self' data: blob:",
            "media-src 'self' blob: mediastream:",
            f"connect-src 'self' ws://127.0.0.1:{port} https://{host} wss://{host}",
            "base-uri 'none'",
            "form-action 'none'",
            "frame-ancestors 'none'",
        ]
    )


class PageServer:
    def __init__(
        self,
        jitsi_url: str,
        *,
        on_audio: Callable[[str, float, bytes], None],
        on_reference: Callable[[float, bytes], None],
        on_event: Callable[[str, dict], None],
        page_dir: Path = PAGE_DIR,
    ):
        self.jitsi_url, self.page_dir = jitsi_url, page_dir
        self.on_audio, self.on_reference, self.on_event = on_audio, on_reference, on_event
        self.secret = secrets.token_hex(32)
        self.port = 0
        self.connected = asyncio.Event()
        self._ws: web.WebSocketResponse | None = None
        self._waiting: dict[int, asyncio.Future] = {}
        self._ids = itertools.count(1)
        self._runner: web.AppRunner | None = None

    @property
    def origin(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    async def start(self) -> None:
        app = web.Application()
        app.router.add_get("/ws", self._socket)
        app.router.add_get("/{path:.*}", self._file)
        self._runner = web.AppRunner(app, access_log=None)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "127.0.0.1", 0)
        await site.start()
        self.port = site._server.sockets[0].getsockname()[1]

    async def close(self) -> None:
        for future in self._waiting.values():
            if not future.done():
                future.set_exception(PageError("closed"))
        if self._ws:
            await self._ws.close()
        if self._runner:
            await self._runner.cleanup()

    async def _file(self, request: web.Request) -> web.StreamResponse:
        path = (self.page_dir / (request.match_info["path"] or "index.html")).resolve()
        if not path.is_relative_to(self.page_dir.resolve()) or not path.is_file():
            raise web.HTTPNotFound
        return web.FileResponse(
            path,
            headers={
                "Content-Security-Policy": csp(self.jitsi_url, self.port),
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
            },
        )

    async def _socket(self, request: web.Request) -> web.WebSocketResponse:
        if request.headers.get("Origin") != self.origin:
            raise web.HTTPForbidden
        ws = web.WebSocketResponse(max_msg_size=32 * 1024 * 1024, heartbeat=20)
        await ws.prepare(request)
        first = None
        with contextlib.suppress(TimeoutError, TypeError, ValueError):
            first = json.loads(await ws.receive_str(timeout=SECRET_WAIT_S))
        given = first.get("secret") if isinstance(first, dict) else None
        if not isinstance(given, str) or not hmac.compare_digest(given.encode(), self.secret.encode()) or self._ws:
            await ws.close(code=4003)
            return ws
        self._ws = ws
        self.connected.set()
        try:
            async for message in ws:
                if message.type == WSMsgType.BINARY:
                    self._audio(message.data)
                elif message.type == WSMsgType.TEXT:
                    self._text(json.loads(message.data))
        finally:
            self._ws = None
            self.connected.clear()
            self.on_event("page.closed", {})
        return ws

    def _audio(self, data: bytes) -> None:
        """[kind u8][time f64 seconds][id length u8][id][16 kHz PCM, one 20 ms frame]"""
        if len(data) < 10:
            return
        kind, at, length = struct.unpack_from("<BdB", data)
        speaker, pcm = data[10 : 10 + length].decode("ascii", "replace"), data[10 + length :]
        if kind == PARTICIPANT:
            self.on_audio(speaker, at, pcm)
        elif kind == REFERENCE:
            self.on_reference(at, pcm)

    def _text(self, message: dict) -> None:
        if "event" in message:
            self.on_event(message["event"], message.get("data") or {})
            return
        future = self._waiting.pop(message.get("id"), None)
        if future and not future.done():
            if message.get("ok"):
                future.set_result(message.get("result") or {})
            else:
                future.set_exception(PageError(message.get("error") or "the bot page failed"))

    async def command(self, name: str, timeout: float = 15.0, **args) -> dict:
        capability.check(name, args)
        if self._ws is None:
            raise PageError("the bot page is not connected")
        id_ = next(self._ids)
        future = self._waiting[id_] = asyncio.get_running_loop().create_future()
        await self._ws.send_json({"id": id_, "cmd": name, "args": args})
        try:
            return await asyncio.wait_for(future, timeout)
        except TimeoutError as exc:
            raise PageError(f"the bot page did not finish {name}") from exc
        finally:
            self._waiting.pop(id_, None)

    async def send_voice(self, pcm: bytes) -> bool:
        if self._ws is None:
            return False
        await self._ws.send_bytes(VOICE + pcm)
        return True

    async def send_image(self, jpeg: bytes) -> bool:
        if self._ws is None:
            return False
        await self._ws.send_bytes(IMAGE + jpeg)
        return True
