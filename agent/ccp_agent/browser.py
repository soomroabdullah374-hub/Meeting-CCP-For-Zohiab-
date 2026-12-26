"""Two browsers that never share anything: one for the bot page, one for demos (section 7.4)."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import socket
from urllib.parse import urlsplit

from playwright.async_api import async_playwright

from ccp_common.config import Settings

from .server import PageServer

log = logging.getLogger(__name__)
SHOWCASE_ARGS = [
    "--proxy-bypass-list=<-loopback>",
    "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
    "--disable-extensions",
    "--disable-background-networking",
    "--no-first-run",
]


def redact(text: str) -> str:
    """lib-jitsi-meet sends the token in its socket's address, and Chromium prints failed addresses."""
    return re.sub(r"(token|jwt)=[^&\s'\"]+|eyJ[\w-]+\.[\w.-]+", "[hidden]", text)[:300]


class Browsers:
    def __init__(self, settings: Settings, server: PageServer, jitsi: dict, token: str, room: str, name: str):
        self.s, self.server, self.jitsi = settings, server, jitsi
        self._token, self.room, self.name = token, room, name
        self._playwright = self._bot = None

    async def open_page(self) -> None:
        ignore_tls = os.environ.get("AGENT_IGNORE_TLS_ERRORS") == "1"
        self._playwright = self._playwright or await async_playwright().start()
        self._bot = await self._playwright.chromium.launch(
            args=[
                "--autoplay-policy=no-user-gesture-required",
                "--no-sandbox",  # the container is the sandbox: non-root, no capabilities
                "--disable-dev-shm-usage",
                "--disable-background-timer-throttling",
                "--disable-renderer-backgrounding",
                *(["--ignore-certificate-errors"] if ignore_tls else []),
            ]
        )
        context = await self._bot.new_context(ignore_https_errors=ignore_tls, viewport={"width": 1280, "height": 800})
        page = await context.new_page()
        page.on("pageerror", lambda e: log.error("page error: %s", str(e)[:500]))
        page.on("console", lambda m: log.info("page: %s", redact(m.text)) if m.type in ("error", "warning") else None)
        page.on("crash", lambda _: self.server.on_event("failed", {"reason": "the bot page crashed"}))
        await page.goto(self.server.origin)
        # Never in a URL: the token and the socket secret go in by function call.
        token, self._token = self._token, ""
        await page.evaluate(
            "options => window.ccpStart(options)",
            {
                "secret": self.server.secret,
                "token": token,
                "jitsiUrl": self.jitsi["url"].rstrip("/"),
                "xmppDomain": self.jitsi["xmpp_domain"],
                "room": self.room,
                "name": self.name,
            },
        )
        await asyncio.wait_for(self.server.connected.wait(), 15)

    async def showcase(self):
        if self.s.showcase_mode == "same-container":
            proxy = os.environ.get("EGRESS_PROXY_URL", "http://egress:3128")
            return await self._playwright.chromium.launch(
                args=["--no-sandbox", *SHOWCASE_ARGS], proxy={"server": proxy}, env={"HOME": "/tmp"}
            )
        url = urlsplit(os.environ.get("SHOWCASE_URL", "http://showcase:9222"))
        # Chromium's debugging port accepts only an IP address in the Host header.
        address = socket.gethostbyname(url.hostname)
        return await self._playwright.chromium.connect_over_cdp(f"http://{address}:{url.port}", timeout=15_000)

    async def close(self) -> None:
        if self._bot:
            await self._bot.close()
        if self._playwright:
            await self._playwright.stop()
