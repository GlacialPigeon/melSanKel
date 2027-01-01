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
NAMES = 4             # so many names are asked for before the router is blamed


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


def _names(domain: str) -> list[str]:
    """The names to ask for. In a domain that is used for something else too, those of the services, because nothing else leads here."""
    import shared_domain
    first = new_name(domain)
    return [first, *(name for name in shared_domain.names_now() if name != first)][:NAMES] if shared_domain.saved() else [first]


def _outside(name: str, address: str, asker) -> set[str] | None:
    """What the internet knows about a name; None when this network lets nobody be asked. One server may still remember that it did not exist."""
    answers = []
    for server in PUBLIC:
        if (found := asker(server, name)) is not None:
            answers.append(found)
            if address in found:
                break
    return answers[-1] if answers else None


def public(domain: str, asker=ask) -> set[str] | None:
    name = new_name(domain)
    return next((found for server in PUBLIC if (found := asker(server, name)) is not None), None)


def look(domain: str, address: str, routers, *, asker=ask) -> tuple[str, str]:
    """(the state, the name that says it). `routers`: the DNS servers that this network gives to its devices.

    The router is only asked for a name that the internet knows already. Otherwise it remembers for up to an hour that the name does
    not exist, and that looks as if it held the address back. For the same reason one name alone is no proof (97)."""
    names, near = _names(domain), [server for server in dict.fromkeys(routers) if server != address]
    known, answered = None, False
    for number, name in enumerate(names):
        found = _outside(name, address, asker)
        if number == 0:
            known = found
            if found is not None and address not in found:
                return MISSING, name
        elif not found or address not in found:
            continue
        answers = [answer for server in near if (answer := asker(server, name)) is not None]
        if any(address in answer for answer in answers):
            return OK, name
        answered = answered or bool(answers)
    return (BLOCKED if answered and known else UNKNOWN), names[0]  # nobody can be asked from here: nothing is claimed


def state(domain: str, address: str, routers, *, asker=ask) -> str:
    return look(domain, address, routers, asker=asker)[0]


def wait(domain: str, address: str, routers, *, asker=ask, sleep=time.sleep, seconds: int = WAIT) -> tuple[str, str]:
    """The same after a new record had time to spread. Only a missing record is waited for."""
    for _ in range(seconds // PAUSE):
        found = look(domain, address, routers, asker=asker)
        if found[0] != MISSING:
            return found
        sleep(PAUSE)
    return look(domain, address, routers, asker=asker)


def routers(gateway: str) -> list[str]:
    return [server for server in dict.fromkeys([gateway, *dns_upstream.host_resolvers()]) if server]
