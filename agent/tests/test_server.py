import asyncio
import struct

import aiohttp
import pytest

from ccp_agent.server import PageServer


@pytest.fixture
async def server(tmp_path):
    (tmp_path / "index.html").write_text("<!doctype html>")
    heard = []
    s = PageServer(
        "https://meet.example.com",
        on_audio=lambda *a: heard.append(a),
        on_reference=lambda *a: heard.append(a),
        on_event=lambda *a: heard.append(a),
        page_dir=tmp_path,
    )
    s.heard = heard
    await s.start()
    yield s
    await s.close()


async def connect(session, s, secret, origin=None):
    ws = await session.ws_connect(f"{s.origin}/ws", origin=origin or s.origin)
    if secret is not None:
        await ws.send_json({"secret": secret})
    return ws


async def test_wrong_origin_is_refused(server):
    async with aiohttp.ClientSession() as http:
        for origin in ("http://evil.example", "http://localhost:80", "null"):
            with pytest.raises(aiohttp.WSServerHandshakeError):
                await connect(http, server, server.secret, origin)


@pytest.mark.parametrize("secret", ["", "0" * 64, None, 5])
async def test_wrong_or_missing_secret_closes_within_a_second(server, secret):
    async with aiohttp.ClientSession() as http:
        ws = await connect(http, server, secret)
        message = await asyncio.wait_for(ws.receive(), 1.5)
        assert message.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED)
        assert not server.connected.is_set() and not server.heard


async def test_one_page_only_then_commands_and_audio(server):
    async with aiohttp.ClientSession() as http:
        ws = await connect(http, server, server.secret)
        await asyncio.wait_for(server.connected.wait(), 1)
        second = await connect(http, server, server.secret)
        assert (await asyncio.wait_for(second.receive(), 1.5)).type is not aiohttp.WSMsgType.TEXT
        task = asyncio.create_task(server.command("get_state"))
        message = await ws.receive_json()
        assert message["cmd"] == "get_state"
        await ws.send_json({"id": message["id"], "ok": True, "result": {"people": 2}})
        assert await task == {"people": 2}
        await ws.send_bytes(struct.pack("<BdB", 1, 12.5, 4) + b"abcd" + b"\1\2")
        await ws.send_bytes(struct.pack("<BdB", 2, 13.0, 0) + b"\3\4")
        await asyncio.sleep(0.05)
        assert server.heard == [("abcd", 12.5, b"\1\2"), (13.0, b"\3\4")]
        with pytest.raises(PermissionError):
            await server.command("kick")


async def test_strict_csp_and_no_way_out_of_the_folder(server):
    async with aiohttp.ClientSession() as http:
        reply = await http.get(server.origin + "/")
        policy = reply.headers["Content-Security-Policy"]
        assert "default-src 'none'" in policy and "https://meet.example.com" in policy
        assert "*" not in policy and "unsafe-inline" not in policy.split("script-src")[1].split(";")[0]
        reply = await http.get(server.origin + "/%2e%2e/%2e%2e/etc/passwd")
        assert reply.status == 404
