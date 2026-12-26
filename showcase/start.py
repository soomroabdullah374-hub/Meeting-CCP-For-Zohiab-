"""Starts Chromium on a virtual screen and offers its debugging port to the agent (section 7.4)."""

import asyncio
import contextlib
import os
import shutil
import signal
import tempfile

from playwright.async_api import async_playwright

PROXY = os.environ.get("EGRESS_PROXY_URL", "http://egress:3128")
SIZE = os.environ.get("SCREEN_SIZE", "1280x720")
INNER_PORT = 9223


async def forward(reader, writer):
    # Chromium opens its debugging port on 127.0.0.1 only. The agent is on pod_internal.
    try:
        up_reader, up_writer = await asyncio.open_connection("127.0.0.1", INNER_PORT)
    except OSError:
        writer.close()
        return

    async def copy(source, sink):
        with contextlib.suppress(OSError):
            while data := await source.read(65536):
                sink.write(data)
                await sink.drain()
        sink.close()

    await asyncio.gather(copy(reader, up_writer), copy(up_reader, writer))


async def main():
    async with async_playwright() as p:
        chromium = p.chromium.executable_path
    profile = tempfile.mkdtemp(prefix="profile-")  # /tmp is a tmpfs, so nothing outlives the meeting
    screen = await asyncio.create_subprocess_exec("Xvfb", ":99", "-screen", "0", f"{SIZE}x24", "-nolisten", "tcp")
    await asyncio.sleep(1)
    browser = await asyncio.create_subprocess_exec(
        chromium,
        f"--remote-debugging-port={INNER_PORT}",
        f"--user-data-dir={profile}",
        f"--proxy-server={PROXY}",
        "--proxy-bypass-list=<-loopback>",
        "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
        f"--window-size={SIZE.replace('x', ',')}",
        "--no-sandbox",  # the container is the sandbox: no capabilities, no root, no network
        "--disable-extensions",
        # Chromium's own calls home. The egress proxy would refuse them; this keeps its log short.
        "--disable-background-networking",
        "--disable-default-apps",
        "--disable-client-side-phishing-detection",
        "--metrics-recording-only",
        "--disable-component-update",
        "--disable-sync",
        "--disable-gpu",
        "--no-first-run",
        "--no-default-browser-check",
        "--password-store=basic",
        "about:blank",
        env={**os.environ, "DISPLAY": ":99", "HOME": profile},
    )
    server = await asyncio.start_server(forward, "0.0.0.0", 9222)
    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, browser.terminate)
    async with server:
        code = await browser.wait()
    screen.terminate()
    shutil.rmtree(profile, ignore_errors=True)
    raise SystemExit(code)


asyncio.run(main())
