"""Which peers may connect, and the one real client address of a request (login-guard layer 2).

Only a peer on the trusted-proxy list has its X-Forwarded-For read, right to left, taking the first
address that is not itself a trusted proxy; one entry that is not an address discards the whole header.
X-Real-IP and the like are never read. HTTPS counts only when a trusted proxy says so.
"""
import ipaddress
from collections.abc import Callable


def ip_list(text: str) -> Callable[[str], bool]:
    """"192.0.2.10, 10.0.0.0/8, ::1" -> membership test. A bad entry raises ValueError (fail at start)."""
    networks = [ipaddress.ip_network(entry, strict=False) for entry in text.replace(",", " ").split()]

    def contains(ip: str) -> bool:
        try:
            address = ipaddress.ip_address(ip)
        except ValueError:
            return False
        if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
            address = address.ipv4_mapped
        return any(address in network for network in networks)

    return contains


def client_ip(peer: str, forwarded_for: str | None, trusted: Callable[[str], bool]) -> str:
    if not forwarded_for or not trusted(peer):
        return peer
    hops = [hop.strip() for hop in forwarded_for.split(",")]
    for hop in hops:
        try:
            ipaddress.ip_address(hop)
        except ValueError:
            return peer
    for hop in reversed(hops):
        if not trusted(hop):
            return hop
    return hops[0]


def via_https(peer: str, forwarded_proto: str | None, trusted: Callable[[str], bool]) -> bool:
    return trusted(peer) and (forwarded_proto or "").strip().lower() == "https"
