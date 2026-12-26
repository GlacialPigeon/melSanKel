#!/usr/bin/env python3
"""Does the network have a DHCP server, and would it give a certain address to another device?

DHCP never says which range it gives out. It does answer a new device that asks for one address (option 50): the same
address back means that it is free and in the range, another one means that it is not. Only DISCOVER is sent, never
REQUEST, so nothing is leased. The answer is wanted as a broadcast, because the device that asks does not exist.

    python3 dhcp_probe.py INTERFACE [ADDRESS | --dns]     # as root; prints the offered address or the DNS servers, or nothing
"""
from __future__ import annotations

import contextlib
import json
import os
import socket
import struct
import subprocess
import sys
import time
from pathlib import Path

COOKIE = b'\x63\x82\x53\x63'
DISCOVER, OFFER = 1, 2
DNS = '--dns'
TRIES, WAIT = 2, 5  # one lost packet must not look like a network without DHCP


# --- the packets ------------------------------------------------------------------------------------

def _checksum(header: bytes) -> int:
    total = sum(struct.unpack(f'!{len(header) // 2}H', header))
    while total >> 16:
        total = (total & 0xffff) + (total >> 16)
    return ~total & 0xffff


def discover(sender: bytes, device: bytes, number: bytes, address: str = '') -> bytes:
    """The Ethernet frame. `sender` is the real card (virtual switches drop any other), `device` the invented one."""
    body = struct.pack('!BBBB4sHH', 1, 1, 6, 0, number, 0, 0x8000) + bytes(16) + device + bytes(10 + 192) + COOKIE
    body += bytes((53, 1, DISCOVER))
    if address:
        body += bytes((50, 4)) + socket.inet_aton(address)
    body += bytes((55, 3, 1, 3, 6, 255))
    udp = struct.pack('!HHHH', 68, 67, 8 + len(body), 0) + body
    header = struct.pack('!BBHHHBBH4s4s', 0x45, 0, 20 + len(udp), 1, 0, 64, 17, 0, bytes(4), b'\xff' * 4)
    header = header[:10] + struct.pack('!H', _checksum(header)) + header[12:]
    return b'\xff' * 6 + sender + b'\x08\x00' + header + udp


def _offer(frame: bytes, number: bytes) -> tuple[str, dict[int, bytes]]:
    """(address, options) of an OFFER that answers `number`; an empty address for anything else."""
    packet, nothing = frame[14:], ('', {})
    if len(packet) < 20 or packet[9] != 17:
        return nothing
    udp = packet[(packet[0] & 15) * 4:]
    body = udp[8:]
    if udp[2:4] != b'\x00\x44' or len(body) < 240 or body[0] != 2 or body[4:8] != number or body[236:240] != COOKIE:
        return nothing
    options, found = body[240:], {}
    while options and options[0] != 255:
        if options[0] == 0:
            options = options[1:]
            continue
        if len(options) < 2:
            break
        found.setdefault(options[0], options[2:2 + options[1]])
        options = options[2 + options[1]:]
    return (socket.inet_ntoa(body[16:20]), found) if found.get(53) == bytes((OFFER,)) else nothing


def offered(frame: bytes, number: bytes) -> str:
    """The address in an OFFER that answers `number`, otherwise ''."""
    return _offer(frame, number)[0]


def offered_dns(frame: bytes, number: bytes) -> str:
    """The DNS servers in that OFFER with spaces between them, `none` when it has none, '' when it is not an OFFER."""
    address, options = _offer(frame, number)
    servers = options.get(6, b'')
    return address and (' '.join(socket.inet_ntoa(servers[i:i + 4]) for i in range(0, len(servers) - 3, 4)) or 'none')


def ask(interface: str, address: str = '', read=offered) -> str:
    """The address the DHCP server offers (or what `read` takes from the offer), '' when nobody answers. Needs root."""
    sender = bytes.fromhex(Path(f'/sys/class/net/{interface}/address').read_text().strip().replace(':', ''))
    with contextlib.closing(socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(0x0800))) as line:
        line.bind((interface, 0))
        for _ in range(TRIES):
            number = os.urandom(4)
            line.send(discover(sender, b'\x02' + os.urandom(5), number, address))
            end = time.monotonic() + WAIT
            while (left := end - time.monotonic()) > 0:
                line.settimeout(left)
                try:
                    found = read(line.recv(4096), number)
                except TimeoutError:
                    break
                if found:
                    return found
    return ''


# --- what the settings ask ----------------------------------------------------------------------------

def _as_root(interface: str, address: str) -> str | None:
    """The offered address, '' when nobody answers, None when it could not be asked."""
    from terminal_format import Progress, output as print, printed_elsewhere
    command = [sys.executable, str(Path(__file__).resolve()), interface, *([address] if address else [])]
    if os.geteuid() != 0:
        try:
            if subprocess.run(['sudo', '-n', 'true'], stdin=subprocess.DEVNULL, capture_output=True).returncode:
                if not sys.stdin.isatty():
                    return None
                print('  Checking your network needs the administrator password.')
                code = subprocess.run(['sudo', '-v']).returncode
                printed_elsewhere()
                if code:
                    return None
        except OSError:
            return None
        command = ['sudo', '-n', *command]
    with Progress('Checking your network') as progress:
        try:
            result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=TRIES * WAIT + 20)
        except (OSError, subprocess.TimeoutExpired):
            return None
        finally:
            progress.clear()
    return result.stdout.strip() if result.returncode == 0 else None


def _leased(interface: str) -> bool:
    """The server has its own address from DHCP, so there is a DHCP server and nothing has to be asked."""
    import static_ip
    with contextlib.suppress(OSError, ValueError):
        nics = json.loads(static_ip.run(['ip', '-j', '-4', 'addr', 'show', 'dev', interface]).stdout or '[]')
        return any(item.get('dynamic') for nic in nics for item in nic.get('addr_info', []))
    return False


_PRESENT: dict[str, bool | None] = {}


def present(interface: str) -> bool | None:
    """True or False; None when it is not known. Asked once per run."""
    if interface not in _PRESENT:
        found = True if _leased(interface) else _as_root(interface, '')
        _PRESENT[interface] = found if found is None else bool(found)
    return _PRESENT[interface]


def gives(interface: str, address: str) -> bool | None:
    """Whether the DHCP server would give this address to another device; None when it is not known."""
    there = present(interface)
    if not there:
        return there
    found = _as_root(interface, address)
    return found == address if found else None


def dns_servers(interface: str) -> list[str] | None:
    """The DNS servers that the DHCP server gives to the devices; None when it is not known."""
    found = _as_root(interface, DNS)
    return [server for server in found.split() if server != 'none'] if found else None


if __name__ == '__main__':
    if len(sys.argv) not in (2, 3):
        sys.exit('usage: dhcp_probe.py INTERFACE [ADDRESS | --dns]')
    try:
        print(ask(sys.argv[1], read=offered_dns) if sys.argv[2:] == [DNS] else ask(*sys.argv[1:]))
    except (OSError, ValueError) as error:
        sys.exit(str(error))
