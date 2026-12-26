import asyncio

import pytest

from ccp_egress.proxy import Proxy
from ccp_egress.rules import Blocked, Rules, check_address

SITES = [
    {"host": "Example.com", "port": 443},
    {"host": "example.com", "port": 80},
    {"host": "demo.lan", "port": 80, "allow_private": True},
]


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1", "127.9.9.9", "0.0.0.0", "10.1.2.3", "172.16.0.5", "172.31.255.1", "192.168.1.10",
        "169.254.169.254", "100.64.0.1", "224.0.0.1", "255.255.255.255", "::1", "::", "fe80::1", "fc00::1",
        "fd00:ec2::254", "::ffff:127.0.0.1", "::ffff:192.168.1.1", "2002:7f00:1::", "64:ff9b::a9fe:a9fe", "fe80::1%eth0",
    ],
)  # fmt: skip
def test_local_addresses_are_blocked(address):
    with pytest.raises(Blocked):
        check_address(address, allow_private=False)


def test_public_addresses_pass():
    assert check_address("93.184.216.34", False)
    assert check_address("2606:2800:220:1:248:1893:25c8:1946", False)


@pytest.mark.parametrize("address", ["127.0.0.1", "169.254.169.254", "::1", "100.64.0.1"])
def test_allow_private_means_the_lan_only(address):
    assert check_address("192.168.1.10", True)
    with pytest.raises(Blocked):
        check_address(address, True)


@pytest.mark.parametrize("host, port", [("example.com", 8443), ("www.example.com", 443), ("evil.com", 443), ("", 443)])
def test_only_exact_host_and_port(host, port):
    rules = Rules(SITES)
    assert rules.check_site("EXAMPLE.com.", 443) is False
    with pytest.raises(Blocked):
        rules.check_site(host, port)


def test_one_private_answer_spoils_the_lookup():
    with pytest.raises(Blocked):
        Rules.check_addresses(["93.184.216.34", "127.0.0.1"], False)


# Through a real socket ----------------------------------------------------------


@pytest.fixture
async def world():
    """An upstream that records what it got, and a proxy whose DNS answers we choose."""
    got, answers, reports = [], {"example.com": ["93.184.216.34"], "demo.lan": ["192.168.1.5"]}, []

    async def upstream(reader, writer):
        head = await reader.readuntil(b"\r\n\r\n")
        got.append(head)
        if b"/redirect" in head:
            body = b"HTTP/1.1 302 Found\r\nLocation: http://169.254.169.254/latest\r\nContent-Length: 0\r\n\r\n"
        else:
            body = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nhi"
        writer.write(body)
        await writer.drain()
        writer.close()

    real = await asyncio.start_server(upstream, "127.0.0.1", 0)
    asked = []

    async def connect(address, port):
        asked.append((address, port))
        return await asyncio.open_connection("127.0.0.1", real.sockets[0].getsockname()[1])

    async def resolve(host, port):
        return answers[host]

    proxy = Proxy(Rules(SITES), lambda *a: reports.append(a), resolve, connect)
    server = await asyncio.start_server(proxy.handle, "127.0.0.1", 0)

    async def ask(request: bytes) -> bytes:
        reader, writer = await asyncio.open_connection(*server.sockets[0].getsockname())
        writer.write(request)
        data = await asyncio.wait_for(reader.read(), 5)
        writer.close()
        return data

    ask.got, ask.asked, ask.answers, ask.reports = got, asked, answers, reports
    yield ask
    server.close()
    real.close()


async def test_allowed_request_goes_to_the_checked_address(world):
    reply = await world(b"GET http://example.com/a?b=1 HTTP/1.1\r\nHost: evil.com\r\nProxy-Connection: x\r\n\r\n")
    assert reply.endswith(b"hi")
    assert world.asked == [("93.184.216.34", 80)]
    head = world.got[0]
    assert head.startswith(b"GET /a?b=1 HTTP/1.1\r\nHost: example.com\r\n")
    assert b"evil.com" not in head and b"Proxy-Connection" not in head and b"Connection: close" in head
    assert world.reports == [("example.com", 80, True, "")]


async def test_tunnel(world):
    reader_reply = await world(b"CONNECT example.com:443 HTTP/1.1\r\n\r\nGET / HTTP/1.1\r\n\r\n")
    assert reader_reply.startswith(b"HTTP/1.1 200 Connection established") and reader_reply.endswith(b"hi")


async def test_redirect_to_the_metadata_address_is_refused(world):
    reply = await world(b"GET http://example.com/redirect HTTP/1.1\r\n\r\n")
    assert b"302" in reply
    reply = await world(b"GET http://169.254.169.254/latest HTTP/1.1\r\n\r\n")
    assert reply.startswith(b"HTTP/1.1 403")
    assert len(world.asked) == 1


async def test_dns_rebinding_is_refused(world):
    assert (await world(b"GET http://example.com/ HTTP/1.1\r\n\r\n")).endswith(b"hi")
    world.answers["example.com"] = ["127.0.0.1"]
    assert (await world(b"GET http://example.com/ HTTP/1.1\r\n\r\n")).startswith(b"HTTP/1.1 403")
    assert len(world.asked) == 1


async def test_a_listed_lan_demo_works(world):
    assert (await world(b"GET http://demo.lan/ HTTP/1.1\r\n\r\n")).endswith(b"hi")


@pytest.mark.parametrize(
    "request_",
    [
        b"GET / HTTP/1.1\r\nHost: example.com\r\n\r\n",
        b"GET file:///etc/passwd HTTP/1.1\r\n\r\n",
        b"CONNECT example.com HTTP/1.1\r\n\r\n",
        b"CONNECT example.com:99999 HTTP/1.1\r\n\r\n",
        b"nonsense\r\n\r\n",
        b"\xff\xfe\r\n\r\n",
    ],
)
async def test_bad_requests(world, request_):
    assert (await world(request_)).startswith(b"HTTP/1.1 400")
    assert not world.asked


async def test_blocked_sites_are_reported(world):
    await world(b"CONNECT evil.com:443 HTTP/1.1\r\n\r\n")
    assert world.reports == [("evil.com", 443, False, "not on the allow-list")]
