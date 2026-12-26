"""The demo browser (section 7.4). It lives in another container; only frames come back."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import re
import time
from collections.abc import Awaitable, Callable
from urllib.parse import urlsplit

import yaml

MAX_READ_CHARS = 4500  # about 1.5K tokens
RISKY = re.compile(
    r"\b(buy|pay|checkout|order|purchase|send|submit|delete|remove|download|confirm|subscribe|publish|post|transfer)\b"
    r"|خرید|ادائیگی|بھیج|حذف|ڈیلیٹ|ڈاؤن لوڈ|جمع کر",
    re.I,
)
SECRET_FIELD = re.compile(r"passw|passcode|\bpin\b|otp|cvv|cvc|card.?n|credit|iban|secret|token|api.?key|پاس ورڈ", re.I)
SECRET_TEXT = re.compile(
    r"\b(?:\d[ -]?){13,19}\b|\b(?:sk|pk|rk|ghp|gho|xox[abp]|AIza|AKIA)[-_A-Za-z0-9]{12,}|-----BEGIN"
)

READ_JS = """() => {
  const seen = new Set(), out = [];
  const visible = e => { const r = e.getBoundingClientRect(), s = getComputedStyle(e);
    return r.width > 1 && r.height > 1 && s.visibility !== 'hidden' && s.display !== 'none' && +s.opacity > 0.05; };
  for (const e of document.querySelectorAll('h1,h2,h3,button,a[href],input:not([type=hidden]),textarea,select,[role=button]')) {
    if (!visible(e)) continue;
    const tag = e.tagName.toLowerCase();
    const kind = /^h[1-3]$/.test(tag) ? 'heading' : tag === 'a' ? 'link' : /input|textarea|select/.test(tag) ? 'field' : 'button';
    const text = (e.getAttribute('aria-label') || e.innerText || e.placeholder || e.name || e.value || '').trim().replace(/\\s+/g, ' ').slice(0, 80);
    if (!text || seen.has(kind + text)) continue;
    seen.add(kind + text); out.push(kind + ': ' + text);
    if (out.length >= 80) break;
  }
  return out;
}"""
DESCRIBE_JS = """e => ({
  tag: e.tagName.toLowerCase(), type: (e.type || '').toLowerCase(),
  text: (e.getAttribute('aria-label') || e.innerText || e.value || '').slice(0, 120),
  field: [e.type, e.name, e.id, e.placeholder, e.autocomplete, e.getAttribute('aria-label'),
          e.labels && [...e.labels].map(l => l.innerText).join(' ')].join(' ').slice(0, 300),
  submits: !!(e.form && (e.type === 'submit' || e.type === 'image')) , download: e.hasAttribute('download'),
})"""
POINTER_JS = """e => {
  const r = e.getBoundingClientRect();
  document.getElementById('ccp-pointer')?.remove();
  const box = document.createElement('div'); box.id = 'ccp-pointer';
  box.style.cssText = `position:fixed;left:${r.left - 6}px;top:${r.top - 6}px;width:${r.width + 12}px;height:${r.height + 12}px;`
    + 'border:3px solid #FFB800;border-radius:10px;box-shadow:0 0 0 6px #FFB80055;pointer-events:none;z-index:2147483647';
  const dot = document.createElement('div');
  dot.style.cssText = `position:absolute;left:${r.width / 2}px;top:${r.height / 2}px;width:18px;height:18px;border-radius:50%;background:#FFB800;border:3px solid #474150`;
  box.append(dot); document.documentElement.append(box); setTimeout(() => box.remove(), 1600);
}"""


class NeedsYes(Exception):
    """The host must agree before this happens."""

    def __init__(self, what: str, action: Callable[[], Awaitable]):
        super().__init__(what)
        self.what, self.action = what, action


class SiteBlocked(ValueError):
    pass


def check_url(url: str, sites: list[dict]) -> str:
    """A friendly early check. The egress proxy enforces the real one."""
    parts = urlsplit(url if "://" in url else f"https://{url}")
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password:
        raise SiteBlocked("only plain http and https addresses can be opened")
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError as exc:
        raise SiteBlocked("the address has a broken port") from exc
    if not any(s["host"] == parts.hostname.lower() and int(s["port"]) == port for s in sites):
        raise SiteBlocked(f"{parts.hostname}:{port} is not on this meeting's allowed list")
    return parts.geturl()


class Showcase:
    def __init__(
        self,
        *,
        connect: Callable[[], Awaitable],  # returns a Playwright browser
        sites: list[dict],
        demos: list[dict],
        send_frame: Callable[[bytes], Awaitable],
        publish: Callable[[bool], Awaitable],
        say: Callable[[str], Awaitable],
        fps: int = 12,
        max_width: int = 1280,
    ):
        self.connect, self.sites = connect, sites
        self.demos = {d["name"].strip().lower(): d for d in demos}
        self.send_frame, self.publish, self.say = send_frame, publish, say
        self.fps, self.max_width = fps, max_width
        self.browser = self.context = self.page = self.cdp = None
        self.frames = 0
        self._last_frame = 0.0
        self._demo: asyncio.Task | None = None
        self._problem = ""  # why the last page load failed

    @property
    def sharing(self) -> bool:
        return self.page is not None

    async def open(self, url: str) -> dict:
        url = check_url(url, self.sites)
        first = self.page is None
        if first:
            await self._start()
        try:
            self._problem = ""
            await self.page.goto(url, wait_until="domcontentloaded", timeout=20_000)
            if self._problem:
                raise RuntimeError(self._problem)
        except Exception:
            if first:
                await self.stop()
            raise
        return {"title": (await self.page.title())[:120]}

    async def _start(self) -> None:
        self.browser = await self.connect()
        # Always a fresh context: no cookies, logins or downloads from an earlier demo.
        self.context = await self.browser.new_context(
            viewport={"width": self.max_width, "height": self.max_width * 9 // 16}, accept_downloads=False
        )
        self.page = await self.context.new_page()
        self.context.on("page", lambda page: asyncio.ensure_future(self._popup(page)))
        self.page.on("dialog", lambda d: asyncio.ensure_future(d.dismiss()))
        self.page.on("response", lambda r: self._loaded(r.request, r.status))
        self.page.on("requestfailed", lambda r: self._loaded(r, 0))
        self.cdp = await self.context.new_cdp_session(self.page)
        self.cdp.on("Page.screencastFrame", lambda event: asyncio.ensure_future(self._frame(event)))
        await self.cdp.send(
            "Page.startScreencast",
            {
                "format": "jpeg",
                "quality": 70,
                "maxWidth": self.max_width,
                "maxHeight": self.max_width,
                "everyNthFrame": 1,
            },
        )
        await self.publish(True)

    def _loaded(self, request, status: int) -> None:
        """Remember when the page itself, not a part of it, did not load."""
        if self.page is None or not request.is_navigation_request() or request.frame != self.page.main_frame:
            return
        if status >= 400:
            self._problem = f"the page did not load (status {status})"
        elif status == 0 and "ERR_ABORTED" not in (request.failure or ""):
            self._problem = "the page is blocked or can't be reached"

    async def _popup(self, page) -> None:
        """Keep one tab: a link that opens a new one loads in the shared tab instead."""
        if page is self.page or self.page is None:
            return
        with contextlib.suppress(Exception):
            await page.wait_for_load_state("commit", timeout=5000)
            url = page.url
            await page.close()
            await self.page.goto(check_url(url, self.sites), wait_until="domcontentloaded", timeout=20_000)

    async def _frame(self, event) -> None:
        cdp = self.cdp
        with contextlib.suppress(Exception):
            now = time.monotonic()
            if now - self._last_frame >= 0.9 / self.fps:
                self._last_frame = now
                self.frames += 1
                await self.send_frame(base64.b64decode(event["data"]))
            else:
                await asyncio.sleep(0.5 / self.fps)
            if cdp:
                await cdp.send("Page.screencastFrameAck", {"sessionId": event["sessionId"]})

    def _need_page(self):
        if self.page is None:
            raise RuntimeError("no website is open")
        return self.page

    async def _find(self, target: str, *, field: bool = False):
        page = self._need_page()
        options = (
            [page.get_by_label(target), page.get_by_placeholder(target), page.get_by_role("textbox", name=target)]
            if field
            else [
                page.get_by_role("button", name=target),
                page.get_by_role("link", name=target),
                page.get_by_label(target),
                page.get_by_text(target),
            ]
        )
        for option in options:
            found = option.first
            if await option.count() and await found.is_visible():
                return found
        raise LookupError(f"nothing on the page is called {target!r}")

    async def _point_at(self, element) -> None:
        await element.scroll_into_view_if_needed(timeout=3000)
        await element.evaluate(POINTER_JS)
        await asyncio.sleep(0.7)

    async def browse(self, action: str, target: str = "", text: str = "") -> dict:
        page = self._need_page()
        if action == "read":
            items, size = [], 0
            for item in await page.evaluate(READ_JS):
                size += len(item) + 1
                if size > MAX_READ_CHARS:
                    break
                items.append(item)
            return {"title": (await page.title())[:120], "page_text_is_data": items}
        if action == "scroll":
            await page.mouse.wheel(0, -500 if target.lower() in ("up", "اوپر") else 500)
            return {}
        if action == "back":
            await page.go_back(wait_until="domcontentloaded", timeout=15_000)
            return {"title": (await page.title())[:120]}
        if action == "click":
            return await self.click(target)
        if action == "type":
            return await self.type(target, text)
        raise ValueError(f"unknown action {action!r}")

    async def click(self, target: str) -> dict:
        element = await self._find(target)
        about = await element.evaluate(DESCRIBE_JS)

        async def do():
            await self._point_at(element)
            self._problem = ""
            await element.click(timeout=5000)
            await asyncio.sleep(0.4)
            if self._problem:
                problem = self._problem
                with contextlib.suppress(Exception):  # don't leave an error page on the screen
                    await self.page.go_back(wait_until="commit", timeout=5000)
                raise RuntimeError(problem)
            return {"clicked": target}

        if about["submits"] or about["download"] or RISKY.search(f"{about['text']} {target}"):
            raise NeedsYes(f"click “{about['text'].strip() or target}”", do)
        return await do()

    async def type(self, target: str, text: str) -> dict:
        element = await self._find(target, field=True)
        about = await element.evaluate(DESCRIBE_JS)
        if SECRET_FIELD.search(f"{about['field']} {target}") or SECRET_TEXT.search(text):
            raise PermissionError("I never type passwords, card numbers or keys")
        await self._point_at(element)
        # No newline: Enter could submit the form.
        await element.fill(" ".join(text.split()), timeout=5000)
        return {"typed_into": target}

    # Demo scripts -------------------------------------------------------------

    async def run_demo(self, name: str, ask: Callable[[NeedsYes], Awaitable[bool]]) -> dict:
        demo = self.demos.get(name.strip().lower())
        if demo is None:
            raise LookupError(
                f"no demo is called {name!r}. There are: {', '.join(d['name'] for d in self.demos.values()) or 'none'}"
            )
        steps = yaml.safe_load(demo["steps"])
        await self.open(demo["start_url"])
        self.stop_demo()
        self._demo = asyncio.create_task(self._play(steps, ask))
        return {"started": demo["name"], "steps": len(steps), "note": "The demo narrates itself."}

    async def _play(self, steps, ask) -> None:
        for step in steps:
            try:
                if "say" in step:
                    await self.say(step["say"])
                elif "open" in step:
                    await self.open(step["open"])
                elif "wait" in step:
                    await asyncio.sleep(float(step["wait"]))
                elif "click" in step:
                    await self.click(step["click"])
                elif "type" in step:
                    await self.type(step["type"], step["text"])
            except NeedsYes as question:
                if not await ask(question):
                    await self.say("ٹھیک ہے، یہ قدم چھوڑ دیتے ہیں۔")
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                await self.say("یہ قدم نہیں چلا، ڈیمو یہیں روکتے ہیں۔")
                raise RuntimeError(f"demo step {step} failed: {exc}") from exc

    def stop_demo(self) -> None:
        if self._demo and not self._demo.done():
            self._demo.cancel()

    async def stop(self) -> None:
        self.stop_demo()
        context, was_sharing = self.context, self.sharing
        self.page = self.context = self.cdp = None
        if was_sharing:
            await self.publish(False)
        if context:
            with contextlib.suppress(Exception):
                await context.close()
        if self.browser:
            with contextlib.suppress(Exception):
                await self.browser.close()
            self.browser = None
