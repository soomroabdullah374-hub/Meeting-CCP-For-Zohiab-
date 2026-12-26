"""The shared browser's guards, against a real page in a real Chromium."""

import asyncio
import http.server
import threading

import pytest

from ccp_agent.skills.showcase import NeedsYes, Showcase, SiteBlocked, check_url

PAGE = """<!doctype html><title>Shop</title><h1>Tea shop</h1>
<button onclick="document.title='opened'">Show menu</button>
<button onclick="document.title='bought'">Buy now</button>
<a href="/file" download>Price list</a>
<a href="/missing">Old offer</a> <a href="http://127.0.0.1:1/">Dead link</a>
<a href="/two" target="_blank">Second page</a>
<form action="/sent"><label>Your name <input name="name"></label>
<label>Password <input name="pw" type="password"></label><input name="card-number" placeholder="Card">
<input type="submit" value="Go"></form>"""


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(404 if self.path == "/missing" else 200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write((PAGE if self.path == "/" else f"<title>{self.path}</title>").encode())

    def log_message(self, *args):
        pass


@pytest.fixture
def site():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_port
    server.shutdown()


@pytest.fixture
async def shop(site):
    from playwright.async_api import async_playwright

    async with async_playwright() as p:
        try:
            await (await p.chromium.launch()).close()
        except Exception as exc:
            pytest.skip(f"no Chromium here: {str(exc)[:80]}")
        said, frames, sharing = [], [], []

        async def add(target, value):
            target.append(value)

        steps = "- say: سلام\n- click: Show menu\n- click: Buy now\n- type: Your name\n  text: Demo\n- say: ختم"
        show = Showcase(
            connect=p.chromium.launch,
            sites=[{"host": "127.0.0.1", "port": site}],
            demos=[{"name": "Tea", "start_url": f"http://127.0.0.1:{site}/", "steps": steps}],
            send_frame=lambda f: add(frames, f),
            publish=lambda on: add(sharing, on),
            say=lambda text: add(said, text),
        )
        show.said, show.shots, show.shared = said, frames, sharing
        show.url = f"http://127.0.0.1:{site}/"
        yield show
        await show.stop()


@pytest.mark.parametrize(
    "url",
    ["file:///etc/passwd", "javascript:alert(1)", "http://a:b@shop.test/", "https://other.test", "http://shop.test:22"],
)
def test_only_listed_sites_open(url):
    with pytest.raises(SiteBlocked):
        check_url(url, [{"host": "shop.test", "port": 443}])


def test_a_listed_site_opens_without_a_scheme():
    assert check_url("shop.test/a", [{"host": "shop.test", "port": 443}]) == "https://shop.test/a"


async def test_reading_clicking_and_sharing(shop):
    assert (await shop.open(shop.url))["title"] == "Shop"
    read = await shop.browse("read")
    assert "button: Buy now" in read["page_text_is_data"] and "heading: Tea shop" in read["page_text_is_data"]
    await shop.browse("click", "Show menu")
    assert await shop.page.title() == "opened"
    assert shop.shared == [True] and shop.shots and shop.shots[0][:2] == b"\xff\xd8"
    await shop.stop()
    assert shop.shared == [True, False] and not shop.sharing


@pytest.mark.parametrize("target", ["Buy now", "Price list", "Go"])
async def test_risky_clicks_wait_for_the_host(shop, target):
    await shop.open(shop.url)
    with pytest.raises(NeedsYes) as question:
        await shop.browse("click", target)
    assert await shop.page.title() == "Shop"
    if target == "Buy now":
        await question.value.action()
        assert await shop.page.title() == "bought"


@pytest.mark.parametrize(
    ("target", "text"), [("Password", "hello"), ("Card", "hello"), ("Your name", "4111 1111 1111 1111")]
)
async def test_secrets_are_never_typed(shop, target, text):
    await shop.open(shop.url)
    with pytest.raises(PermissionError):
        await shop.browse("type", target, text)


async def test_typing_never_submits(shop):
    await shop.open(shop.url)
    await shop.browse("type", "Your name", "Demo\n")
    assert await shop.page.locator("[name=name]").input_value() == "Demo"
    assert await shop.page.title() == "Shop"


async def test_a_new_tab_loads_in_the_shared_one(shop):
    await shop.open(shop.url)
    await shop.browse("click", "Second page")
    for _ in range(30):
        await asyncio.sleep(0.1)
        if shop.page.url.endswith("/two") and len(shop.context.pages) == 1:
            break
    assert shop.page.url.endswith("/two") and len(shop.context.pages) == 1


async def test_a_demo_asks_and_skips_what_the_host_refuses(shop):
    asked = []

    async def ask(question):
        asked.append(question.what)
        return False

    assert (await shop.run_demo("tea", ask))["steps"] == 5
    await asyncio.wait_for(shop._demo, 15)
    assert asked == ["click “Buy now”"] and await shop.page.title() == "opened"
    assert shop.said[0] == "سلام" and shop.said[-1] == "ختم" and len(shop.said) == 3


async def test_a_page_that_does_not_load_is_never_called_open(shop):
    with pytest.raises(RuntimeError):
        await shop.open(shop.url + "missing")
    assert not shop.sharing and shop.shared == [True, False]


@pytest.mark.parametrize("target", ["Old offer", "Dead link"])
async def test_a_dead_link_goes_back_to_the_last_page(shop, target):
    await shop.open(shop.url)
    with pytest.raises(RuntimeError, match="the page"):
        await shop.browse("click", target)
    assert shop.page.url == shop.url
