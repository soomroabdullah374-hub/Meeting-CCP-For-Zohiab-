"""Which addresses the showcase browser may reach (section 7.4)."""

from __future__ import annotations

import ipaddress
from collections.abc import Iterable


class Blocked(Exception):
    pass


class Rules:
    """Exact host and port pairs. Nothing else is allowed, subdomains included."""

    def __init__(self, sites: Iterable[dict]):
        self._sites = {(clean(s["host"]), int(s["port"])): bool(s.get("allow_private")) for s in sites}

    def check_site(self, host: str, port: int) -> bool:
        """Return whether this site may be on the local network. Raise when it isn't listed."""
        try:
            return self._sites[(clean(host), port)]
        except KeyError:
            raise Blocked("not on the allow-list") from None

    @staticmethod
    def check_addresses(addresses: Iterable[str], allow_private: bool) -> str:
        """Return the address to connect to. One bad address spoils the whole answer."""
        good = [a for a in addresses if check_address(a, allow_private)]
        if not good:
            raise Blocked("the name has no address")
        return good[0]


def clean(host: str) -> str:
    return host.strip("[]").rstrip(".").lower()


def check_address(address: str, allow_private: bool) -> bool:
    ip = ipaddress.ip_address(address.split("%")[0])
    # The same IPv4 address can hide inside several kinds of IPv6 address.
    if ip.version == 6:
        inner = ip.ipv4_mapped or ip.sixtofour or (ip.teredo or (None, None))[1]
        if inner is None and ip in ipaddress.ip_network("64:ff9b::/96"):
            inner = ipaddress.ip_address(int(ip) & 0xFFFFFFFF)
        if inner is not None:
            return check_address(str(inner), allow_private)
    if ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_unspecified or ip.is_reserved:
        raise Blocked(f"{ip} is a local address")
    if not ip.is_global:
        lan = any(ip in ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
        if not (allow_private and lan):
            raise Blocked(f"{ip} is a private address")
    return True
