"""Opens every page of the running panel as an admin and a guest, on a computer and a phone.

    python spikes/panel_check.py [--address 192.168.1.20]

It uses the test login (CCP_ENV=dev), creates a planned meeting called "Panel check", saves
screenshots in spikes/out/panel and fails on script errors, failed requests and sideways scrolling.
"""

import argparse
import asyncio
import os
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

from playwright.async_api import async_playwright

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "spikes/out/panel"
SIZES = {"computer": (1360, 850), "phone": (390, 844)}
ADMIN = ["", "/live", "/meetings", "/agents", "/demos", "/users", "/usage", "/settings", "/audit"]


def env(name: str) -> str:
    text = (ROOT / ".env").read_text()
    found = re.search(rf"^{name}=(.*)$", text, re.M)
    return os.environ.get(name) or (found[1].strip() if found else "")


async def check(browser, panel: str, size: str, problems: list[str]) -> None:
    width, height = SIZES[size]
    context = await browser.new_context(
        ignore_https_errors=True, viewport={"width": width, "height": height}, base_url=panel, locale="en-GB"
    )
    page = await context.new_page()
    where = ["login"]
    page.on("pageerror", lambda e: problems.append(f"{size} {where[0]}: {e}"))
    page.on(
        "response",
        lambda r: (
            problems.append(f"{size} {where[0]}: {r.status} {urlsplit(r.url).path}")
            if r.status >= 400 and not (r.status == 401 and r.url.endswith("/api/me"))
            else None
        ),
    )

    async def shot(name: str) -> None:
        await page.wait_for_load_state("networkidle")
        await page.wait_for_timeout(300)
        wide = await page.evaluate("document.documentElement.scrollWidth - innerWidth")
        if wide > 0:
            problems.append(f"{size} {name}: {wide}px wider than the screen")
        await page.screenshot(path=OUT / f"{size}-{name}.png", full_page=True)

    async def go(path: str, name: str) -> None:
        where[0] = name
        await page.goto(path)
        await shot(name)

    await go("/login", "login")
    await page.get_by_label("Email").fill(env("ADMIN_EMAILS").split(",")[0].strip())
    await page.get_by_role("button", name="Sign in").click()
    await page.wait_for_url(panel + "/")
    await shot("my-meetings")

    await go("/new", "new")
    await page.get_by_label("Title").fill("Panel check")
    await page.get_by_text("Later", exact=True).click()
    await page.get_by_label("Agenda").fill("لاگ ان فلو پر بات کریں")
    await page.get_by_role("button", name="Create meeting").click()
    await page.wait_for_url("**/meetings/*")
    where[0] = "planned"
    await page.get_by_role("heading", name="Panel check").wait_for()
    await shot("planned")
    link = await page.get_by_label("Invite link").input_value()

    meetings = await page.evaluate("fetch('/api/meetings?status=ended').then(r => r.json())")
    if meetings:
        await go(f"/meetings/{meetings[0]['id']}", "ended")
    for path in ADMIN:
        await go(f"/admin{path}", f"admin{path.replace('/', '-')}")
    await context.close()

    guest = await browser.new_context(ignore_https_errors=True, viewport={"width": width, "height": height})
    page = await guest.new_page()
    await page.goto(link)
    await page.get_by_role("heading", name="Panel check").wait_for()
    await shot("invite")
    await page.get_by_label("Your name").fill("Sara")
    await page.get_by_role("button", name="Join the meeting").click()
    if "/invite/" not in page.url:
        problems.append(f"{size} invite: joining worked without the AI notice")
    await guest.close()


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--address", help="where PUBLIC_HOST is, when DNS does not know it")
    args = parser.parse_args()
    panel, problems = env("PANEL_URL"), []
    OUT.mkdir(parents=True, exist_ok=True)
    rules = [f"--host-resolver-rules=MAP {urlsplit(panel).hostname} {args.address}"] if args.address else []

    async with async_playwright() as p:
        browser = await p.chromium.launch(args=rules)
        await asyncio.gather(*(check(browser, panel, size, problems) for size in SIZES))
        await browser.close()
    print("\n".join(problems) or "every page is fine")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
