"""The only way out for the showcase browser: a small filtering HTTP proxy.

The proxy looks up each name itself, checks the answer, and connects to the address it
checked. So a name that changes its answer later (DNS rebinding) gains nothing. A redirect
makes the browser send a new request, which goes through the same checks.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import signal
import socket
from collections.abc import Awaitable, Callable
from urllib.parse import urlsplit

from .rules import Blocked, Rules

log = logging.getLogger("egress")
HEAD_LIMIT = 64 * 1024
HOP_HEADERS = (b"proxy-connection", b"proxy-authorization", b"connection", b"keep-alive", b"host")


async def look_up(host: str, port: int) -> list[str]:
    found = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return [item[4][0] for item in found]


class Proxy:
    def __init__(
        self,
        rules: Rules,
        report: Callable[[str, int, bool, str], None] = lambda *a: None,
        resolve: Callable[[str, int], Awaitable[list[str]]] = look_up,
        connect=asyncio.open_connection,
    ):
        self.rules, self.report, self.resolve, self.connect = rules, report, resolve, connect

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        upstream = None
        try:
            async with asyncio.timeout(20):
                head = await reader.readuntil(b"\r\n\r\n")
                method, host, port, first = self._parse(head)
                try:
                    upstream = await self._open(host, port)
                except Blocked as exc:
                    self.report(host, port, False, str(exc))
                    return await self._refuse(writer, 403, "This page is not allowed in this meeting.")
                except (OSError, UnicodeError) as exc:
                    self.report(host, port, False, f"no connection: {type(exc).__name__}")
                    return await self._refuse(writer, 502, "The page can't be reached.")
            self.report(host, port, True, "")
            if method == "CONNECT":
                writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
            else:
                upstream[1].write(first)
            await self._join(reader, writer, *upstream)
        except (ValueError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            await self._refuse(writer, 400, "Bad request.")
        except (OSError, TimeoutError):
            pass
        finally:
            for w in (writer, upstream and upstream[1]):
                if w:
                    w.close()

    def _parse(self, head: bytes) -> tuple[str, str, int, bytes]:
        request, *headers = head[:-4].split(b"\r\n")
        method, target, version = request.decode("ascii").split(" ")
        if method == "CONNECT":
            url = urlsplit(f"//{target}")
            if not url.hostname or not url.port:
                raise ValueError(target)
            return method, url.hostname, url.port, b""
        url = urlsplit(target)
        if url.scheme != "http" or not url.hostname:
            raise ValueError(target)
        # Our own Host header, so a request can't name one site and reach another. One request for
        # each connection, so a second one can't slip through unchecked.
        keep = [h for h in headers if h.split(b":", 1)[0].strip().lower() not in HOP_HEADERS]
        path = (url.path or "/") + (f"?{url.query}" if url.query else "")
        lines = [f"{method} {path} {version}".encode(), f"Host: {url.netloc.rpartition('@')[2]}".encode()]
        return method, url.hostname, url.port or 80, b"\r\n".join([*lines, *keep, b"Connection: close", b"", b""])

    async def _open(self, host: str, port: int):
        allow_private = self.rules.check_site(host, port)
        address = self.rules.check_addresses(await self.resolve(host, port), allow_private)
        return await self.connect(address, port)

    @staticmethod
    async def _refuse(writer: asyncio.StreamWriter, status: int, text: str) -> None:
        body = text.encode()
        with contextlib.suppress(OSError):
            writer.write(
                b"HTTP/1.1 %d Refused\r\nContent-Type: text/plain\r\nContent-Length: %d\r\n"
                b"Connection: close\r\n\r\n%s" % (status, len(body), body)
            )
            await writer.drain()

    @staticmethod
    async def _join(reader, writer, up_reader, up_writer) -> None:
        async def copy(source, sink):
            with contextlib.suppress(OSError):
                while data := await source.read(65536):
                    sink.write(data)
                    await sink.drain()
                if sink.can_write_eof():
                    sink.write_eof()

        await asyncio.gather(copy(reader, up_writer), copy(up_reader, writer))


class Reporter:
    """Sends each new decision to the panel once, so a busy page can't flood the log."""

    def __init__(self, redis, meeting_id: str):
        self.redis, self.meeting_id = redis, meeting_id
        self._seen: set[tuple] = set()
        self._tasks: set[asyncio.Task] = set()

    def __call__(self, host: str, port: int, allowed: bool, reason: str) -> None:
        key = (host, port, allowed, reason)
        if key in self._seen or len(self._seen) >= 500:
            return
        self._seen.add(key)
        log.info("%s %s:%s %s", "allowed" if allowed else "BLOCKED", host[:253], port, reason)
        task = asyncio.create_task(self._send(host, port, allowed, reason))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _send(self, host, port, allowed, reason) -> None:
        from ccp_common import messages

        data = {"host": host[:253], "port": port, "allowed": allowed, "reason": reason}
        message = messages.envelope("egress", self.meeting_id, data)
        try:
            await self.redis.xadd(messages.EVENTS_STREAM, messages.encode(message), maxlen=50_000, approximate=True)
        except Exception as exc:
            log.warning("could not report: %s", exc)


async def main() -> None:
    from redis.asyncio import Redis

    rules = Rules(json.loads(os.environ.get("ALLOWED_SITES") or "[]"))
    redis = Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)
    proxy = Proxy(rules, Reporter(redis, os.environ["MEETING_ID"]))
    server = await asyncio.start_server(proxy.handle, "0.0.0.0", 3128, limit=HEAD_LIMIT)
    stop = asyncio.Event()
    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, stop.set)
    log.info("listening on 3128")
    async with server:
        await stop.wait()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    asyncio.run(main())
