#!/usr/bin/env python3
"""Does the domain lead to this server, for a device in the own network?

The provider of the domain has a record with the address of the server in the own network. A device asks the router, the router asks the
internet. Many routers hold such an answer back, because it names a device at home (DNS rebind protection)."""
from __future__ import annotations

import secrets
import socket
import struct
import time

import dns_upstream

PUBLIC = ('1.1.1.1', '9.9.9.9')
OK, BLOCKED, MISSING, UNKNOWN = 'ok', 'blocked', 'missing', 'unknown'
WAIT, PAUSE = 90, 5  # seconds: a new record needs a moment


def read(data: bytes, identifier: int) -> set[str] | None:
    """The IPv4 addresses of an answer; an empty set when the server says that there are none; None when it is not an answer."""
    def skip(offset):
        while True:
            size = data[offset]
            offset += 1
            if size == 0:
                return offset
            if size & 0xc0 == 0xc0:
                return offset + 1
            offset += size
    try:
        received, flags, questions, answers, _, _ = struct.unpack_from('!HHHHHH', data)
        if received != identifier or not flags & 0x8000 or flags & 0x000f not in (0, 3):
            # REFUSED and SERVFAIL are how some routers hold an answer back.
            return set() if received == identifier and flags & 0x8000 else None
        offset, found = 12, set()
        for _ in range(questions):
            offset = skip(offset) + 4
        for _ in range(answers):
            offset = skip(offset)
            kind, _, _, length = struct.unpack_from('!HHIH', data, offset)
            offset += 10
            if kind == 1 and length == 4:
                found.add(socket.inet_ntoa(data[offset:offset + 4]))
            offset += length
        return found
    except (IndexError, struct.error, OSError):
        return None


def ask(server: str, name: str, timeout: float = 3) -> set[str] | None:
    """What a DNS server answers, or None when it does not answer."""
    for _ in range(2):
        identifier = secrets.randbits(16)
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as connection:
                connection.settimeout(timeout)
                connection.sendto(dns_upstream.build_query(name, identifier), (server, 53))
                data, peer = connection.recvfrom(65535)
            if peer[0] == server and (found := read(data, identifier)) is not None:
                return found
        except (OSError, ValueError):
            pass
    return None


def random_name(domain: str) -> str:
    return f'check-{secrets.token_hex(4)}.{domain}'


def new_name(domain: str) -> str:
    """Every name below the domain leads to the server. A new one every time, so nobody answers from memory.
    In a domain that is used for something else too, only the names of the services do: the one that is never open to the internet."""
    import shared_domain
    return 'proxy.' + domain if shared_domain.saved() else random_name(domain)


def public(domain: str, asker=ask) -> set[str] | None:
    """What the internet knows about the domain; None when this network lets nobody be asked."""
    name = new_name(domain)
    return next((found for server in PUBLIC if (found := asker(server, name)) is not None), None)


def state(domain: str, address: str, routers, *, asker=ask) -> str:
    """`routers`: the DNS servers that this network gives to its devices."""
    name, known = new_name(domain), public(domain, asker)
    near = [found for server in dict.fromkeys(routers) if server != address and (found := asker(server, name)) is not None]
    if any(address in found for found in near):
        return OK
    if known is not None and address not in known:
        return MISSING
    if near and known:
        return BLOCKED
    return UNKNOWN  # nobody can be asked from here: nothing is claimed


def wait(domain: str, address: str, routers, *, asker=ask, sleep=time.sleep, seconds: int = WAIT) -> str:
    """The state after a new record had time to spread. Only a missing record is waited for."""
    for _ in range(seconds // PAUSE):
        found = state(domain, address, routers, asker=asker)
        if found != MISSING:
            return found
        sleep(PAUSE)
    return state(domain, address, routers, asker=asker)


def routers(gateway: str) -> list[str]:
    return [server for server in dict.fromkeys([gateway, *dns_upstream.host_resolvers()]) if server]
