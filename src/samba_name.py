"""The address of a computer that is given by its Windows name, for example \\\\OFFICEPC\\Backup.

Windows finds such names by asking the home network. Linux does not, and rclone knows only DNS, so the name is looked up here
in three ways: the resolver of the system, the same with `.local` (mDNS), and the question Windows itself asks (NetBIOS).

A computer gives its name to every network card, also to one without a connection (169.254.x.x). So the address is taken that
answers as a file server.
"""
from __future__ import annotations

import ipaddress
import os
import re
import socket
import struct
import time


PORT = 445


def is_address(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def _usable(address: str) -> bool:
    found = ipaddress.ip_address(address)
    return not (found.is_link_local or found.is_loopback or found.is_unspecified)


def _answers(address: str) -> bool:
    """Whether a file server listens there."""
    try:
        with socket.create_connection((address, PORT), timeout=2):
            return True
    except OSError:
        return False


def _system(host: str) -> list[str]:
    try:
        return [entry[4][0] for entry in socket.getaddrinfo(host, PORT, socket.AF_INET, socket.SOCK_STREAM)]
    except (OSError, UnicodeError):
        return []


def question(name: str, ident: int) -> bytes:
    """A NetBIOS name query (RFC 1002) for the file server of a computer."""
    padded = name.upper().encode('ascii').ljust(15)[:15] + b'\x20'
    encoded = b''.join(bytes((0x41 + (byte >> 4), 0x41 + (byte & 15))) for byte in padded)
    return struct.pack('!HHHHHH', ident, 0x0110, 1, 0, 0, 0) + b'\x20' + encoded + b'\0' + struct.pack('!HH', 0x20, 1)


def answer(data: bytes, ident: int) -> list[str]:
    """The private IPv4 addresses in a positive answer."""
    if len(data) < 62 or struct.unpack_from('!HH', data)[0] != ident:
        return []
    flags = struct.unpack_from('!H', data, 2)[0]
    if not flags & 0x8000 or flags & 0x000F or struct.unpack_from('!H', data, 46)[0] != 0x20:
        return []
    end = min(len(data), 56 + struct.unpack_from('!H', data, 54)[0])
    found = [socket.inet_ntoa(data[start + 2:start + 6]) for start in range(56, end - 5, 6)]
    return [address for address in found if ipaddress.ip_address(address).is_private]


def _netbios(host: str, seconds: float = 3) -> list[str]:
    """What the computer says, and the address it says it from: that one is certainly in this network."""
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,15}', host):
        return []
    ident = struct.unpack('!H', os.urandom(2))[0]
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as connection:
            connection.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                connection.sendto(question(host, ident), ('255.255.255.255', 137))
                connection.settimeout(1)
                try:
                    data, sender = connection.recvfrom(1024)
                    found = answer(data, ident)
                    if found:
                        return [sender[0], *found]
                except TimeoutError:
                    pass
    except OSError:
        pass
    return []


def find(host: str) -> str:
    """The IPv4 address of `host`, or '' when nobody on the network knows the name."""
    if is_address(host):
        return host
    ways = [lambda: _system(host)] + ([] if '.' in host else [lambda: _system(host + '.local'), lambda: _netbios(host)])
    silent = ''  # it has the name, but no file server answers: the connection then says so
    for way in ways:
        for address in dict.fromkeys(filter(_usable, way())):
            if _answers(address):
                return address
            silent = silent or address
    return silent
