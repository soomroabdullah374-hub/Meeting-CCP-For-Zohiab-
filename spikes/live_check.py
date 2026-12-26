"""Joins a real meeting as the host, with a recorded voice, and reports what the agent did.

Runs against the whole stack in replay mode, so it needs no API keys (CCP_ENV=dev):
    python spikes/live_check.py --voice speech.wav --seconds 60
It writes screenshots and a JSON report to spikes/out/.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import time
from pathlib import Path

from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "spikes" / "out"

# Jitsi Meet's own page, as a person would see it.
LOOK = """() => {
  const conference = APP.conference._room;
  const people = conference.getParticipants().map((p) => ({
    name: p.getDisplayName(), role: p.getRole(), identity: p.getIdentity()?.user?.id,
    tracks: p.getTracks().map((t) => `${t.getType()}:${t.getVideoType?.() ?? ''}:${t.isMuted()}`),
  }));
  const mine = conference.getLocalTracks().map((t) => `${t.getType()}:${t.isMuted()}:${t.getTrack().readyState}`);
  return { me: conference.getRole(), mine, people, metadata: Object.keys(conference.getMetadataHandler().getMetadata()) };
}"""
LISTEN = """async () => {
  const track = APP.conference._room.getParticipants().flatMap((p) => p.getTracks()).find((t) => t.getType() === 'audio');
  if (!track) return null;
  const context = new AudioContext();
  const analyser = context.createAnalyser();
  context.createMediaStreamSource(track.getOriginalStream()).connect(analyser);
  const data = new Float32Array(analyser.fftSize);
  window.ccpLevels = [];
  const mic = APP.conference._room.getLocalAudioTrack();
  if (mic) {
    const own = context.createAnalyser();
    context.createMediaStreamSource(mic.getOriginalStream()).connect(own);
    const mine = new Float32Array(own.fftSize);
    window.ownLevels = [];
    setInterval(() => {
      own.getFloatTimeDomainData(mine);
      ownLevels.push(Math.sqrt(mine.reduce((s, x) => s + x * x, 0) / mine.length));
    }, 100);
  }
  setInterval(() => {
    analyser.getFloatTimeDomainData(data);
    ccpLevels.push(Math.sqrt(data.reduce((s, x) => s + x * x, 0) / data.length));
  }, 100);
  return true;
}"""


def env(name: str) -> str:
    for line in (ROOT / ".env").read_text().splitlines():
        if line.startswith(f"{name}="):
            return line.split("=", 1)[1].split(" #")[0].strip()
    return os.environ.get(name, "")


async def main(args) -> None:
    OUT.mkdir(exist_ok=True)
    panel, host = env("PANEL_URL"), env("PUBLIC_HOST")
    report: dict = {}
    async with async_playwright() as p:
        browser = await p.chromium.launch(
            args=[
                *([f"--host-resolver-rules=MAP {host} {args.address}"] if args.address else []),
                "--no-proxy-server",
                "--use-fake-ui-for-media-stream",
                "--use-fake-device-for-media-stream",
                f"--use-file-for-fake-audio-capture={args.voice}%noloop",
                "--autoplay-policy=no-user-gesture-required",
            ]
        )
        context = await browser.new_context(
            ignore_https_errors=True, permissions=["microphone", "camera"], viewport={"width": 1280, "height": 720}
        )
        page = await context.new_page()
        await page.goto(f"{panel}/api/auth/config")

        async def api(method: str, path: str, body=None):
            return await page.evaluate(
                """async ([method, path, body]) => {
                  const token = document.cookie.match(/csrftoken=([^;]+)/)?.[1] ?? '';
                  const headers = { 'X-CSRFToken': token, 'Content-Type': 'application/json' };
                  const reply = await fetch(path, { method, headers, body: body && JSON.stringify(body) });
                  if (!reply.ok) throw new Error(`${path}: ${reply.status} ${await reply.text()}`);
                  return reply.json();
                }""",
                [method, f"/api{path}", body],
            )

        await api("POST", "/auth/dev-email", {"email": env("ADMIN_EMAILS").split(",")[0]})
        abilities = ["speak", "whiteboard", "browser", "notes"]
        meeting = await api("POST", "/meetings", {"title": "Live check", "abilities": abilities, "max_minutes": 15})
        path = f"/meetings/{meeting['id']}"
        started = time.monotonic()
        url = (await api("POST", f"{path}/join"))["url"]
        try:
            while (state := (await api("GET", path))["agent_status"]) != "joined":
                assert state != "failed" and time.monotonic() - started < 60, state
                await asyncio.sleep(0.5)
            report["agent_joined_after_s"] = round(time.monotonic() - started, 1)

            room = await context.new_page()
            await room.goto(f"{url}#config.prejoinConfig.enabled=false&config.startWithVideoMuted=true")
            await room.wait_for_function("window.APP?.conference?._room?.isJoined()", timeout=30_000)
            await room.wait_for_function("APP.conference._room.getParticipants().length > 0", timeout=20_000)
            await room.evaluate("APP.conference.muteAudio(false)")
            await asyncio.sleep(3)
            report["listening"] = await room.evaluate(LISTEN)
            report["at_start"] = await room.evaluate(LOOK)
            for step, action in enumerate(args.do or []):
                at, name, value = action.split(":", 2)
                await asyncio.sleep(max(0, float(at) - (time.monotonic() - started)))
                if name == "shot":
                    await room.screenshot(path=OUT / f"{value or step}.png")
                else:
                    await api("POST", f"{path}/control", {"action": name, "value": value or None})
            await asyncio.sleep(max(0, args.seconds - (time.monotonic() - started)))
            await room.screenshot(path=OUT / "room.png")
            report["at_end"] = await room.evaluate(LOOK)
            levels = await room.evaluate("window.ccpLevels ?? []")
            report["agent_audio_s"] = round(sum(x > 0.005 for x in levels) / 10, 1)
            levels = await room.evaluate("window.ownLevels ?? []")
            report["host_audio_s"] = round(sum(x > 0.005 for x in levels) / 10, 1)
            await room.close()
        finally:
            await api("POST", f"{path}/end")
        for _ in range(60):
            if (await api("GET", path))["agent_status"] in ("left", "removed", "failed"):
                break
            await asyncio.sleep(1)
        report["meeting"] = await api("GET", path)
        report["notes"] = await api("GET", f"{path}/notes")
        report["transcript"] = await api("GET", f"{path}/transcript")
        try:
            board = await api("GET", f"{path}/board")
            report["board_elements"] = len(board["scene"]["elements"] if "scene" in board else board)
            report["board_png_bytes"] = len(board.get("image") or "")
        except Exception as exc:
            report["board"] = str(exc)[:200]
        await browser.close()
    (OUT / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps(report, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--voice", required=True, help="a WAV file with the host's speech")
    parser.add_argument("--address", help="where PUBLIC_HOST is, when DNS does not know it")
    parser.add_argument("--seconds", type=float, default=60, help="how long to stay")
    parser.add_argument("--do", action="append", help="AT:shot:NAME or AT:ACTION:VALUE, for example 30:mute:")
    args = parser.parse_args()
    args.voice = Path(args.voice).resolve()
    asyncio.run(main(args))
