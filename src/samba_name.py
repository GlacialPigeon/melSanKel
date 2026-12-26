"""The address of a computer that is given by its Windows name, for example \\\\SERVISPC\\Backup.

Windows finds such names by asking the home network. Linux does not, and rclone knows only DNS, so the name is looked up here
in three ways: the resolver of the system, the same with `.local` (mDNS), and the question Windows itself asks (NetBIOS).
"""
from __future__ import annotations

import ipaddress
import os
import re
import socket
import struct
import time


def is_address(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def _system(host: str) -> str:
    try:
        found = socket.getaddrinfo(host, 445, socket.AF_INET, socket.SOCK_STREAM)
        return found[0][4][0] if found else ''
    except (OSError, UnicodeError):
        return ''


def question(name: str, ident: int) -> bytes:
    """A NetBIOS name query (RFC 1002) for the file server of a computer."""
    padded = name.upper().encode('ascii').ljust(15)[:15] + b'\x20'
    encoded = b''.join(bytes((0x41 + (byte >> 4), 0x41 + (byte & 15))) for byte in padded)
    return struct.pack('!HHHHHH', ident, 0x0110, 1, 0, 0, 0) + b'\x20' + encoded + b'\0' + struct.pack('!HH', 0x20, 1)


def answer(data: bytes, ident: int) -> str:
    """The IPv4 address in a positive answer, or ''."""
    if len(data) < 62 or struct.unpack_from('!HH', data)[0] != ident:
        return ''
    flags = struct.unpack_from('!H', data, 2)[0]
    if not flags & 0x8000 or flags & 0x000F or struct.unpack_from('!H', data, 46)[0] != 0x20:
        return ''
    address = socket.inet_ntoa(data[58:62])
    return address if ipaddress.ip_address(address).is_private else ''


def _netbios(host: str, seconds: float = 3) -> str:
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,15}', host):
        return ''
    ident = struct.unpack('!H', os.urandom(2))[0]
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as connection:
            connection.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                connection.sendto(question(host, ident), ('255.255.255.255', 137))
                connection.settimeout(1)
                try:
                    found = answer(connection.recvfrom(1024)[0], ident)
                    if found:
                        return found
                except TimeoutError:
                    pass
    except OSError:
        pass
    return ''


def find(host: str) -> str:
    """The IPv4 address of `host`, or '' when nobody on the network knows the name."""
    if is_address(host):
        return host
    return _system(host) or ('' if '.' in host else _system(host + '.local') or _netbios(host))
