"""Direct, read-only Pi-hole DNS A record check for App Manager.

Queries the explicitly configured server's UDP port 53 instead of the host's
system resolver, which may point at a router or an external DNS provider.
Malformed replies, absent answers and unexpected addresses all fail closed.
No DNS records, host resolver settings, or application files are modified.
"""
from __future__ import annotations

import ipaddress
import os
import socket
import struct
from collections.abc import Callable

from app_manifest import registry_entry, validate_manifest


def _dns_name(message: bytes, start: int) -> tuple[str, int]:
    """Decode one DNS name including compression pointers, rejecting loops."""
    labels = []
    cursor = start
    resume = None
    visited = set()
    for _ in range(128):
        if cursor >= len(message):
            raise ValueError("truncated name")
        length = message[cursor]
        if length & 0xC0 == 0xC0:
            if cursor + 1 >= len(message):
                raise ValueError("truncated pointer")
            target = ((length & 0x3F) << 8) | message[cursor + 1]
            if target in visited:
                raise ValueError("pointer loop")
            visited.add(target)
            if resume is None:
                resume = cursor + 2
            cursor = target
            continue
        if length & 0xC0:
            raise ValueError("invalid name label")
        cursor += 1
        if length == 0:
            name = ".".join(labels)
            if len(name) > 253:
                raise ValueError("name too long")
            return name, cursor if resume is None else resume
        if length > 63 or cursor + length > len(message):
            raise ValueError("truncated name label")
        label = message[cursor:cursor + length].decode("ascii")
        labels.append(label)
        cursor += length
    raise ValueError("too many name pointers")


def _encode_name(hostname: str) -> bytes:
    if not isinstance(hostname, str) or not hostname or len(hostname) > 253:
        raise ValueError("invalid DNS name")
    labels = hostname.split(".")
    if any(not label or len(label) > 63 or
           not all(char.isascii() and (char.isalnum() or char == "-")
                   for char in label) for label in labels):
        raise ValueError("invalid DNS label")
    return b"".join(bytes((len(label),)) + label.encode("ascii")
                    for label in labels) + b"\x00"


def _matches_a_response(response: bytes, request_id: int, hostname: str,
                        expected: ipaddress.IPv4Address) -> bool:
    """Accept only matching, complete, untruncated successful A replies."""
    if not isinstance(response, bytes) or len(response) < 12:
        return False
    txid, flags, questions, answers, _authority, _additional = struct.unpack_from(
        "!HHHHHH", response)
    if (txid != request_id or not (flags & 0x8000) or
            flags & 0x7A0F or questions != 1 or not 1 <= answers <= 32):
        return False
    try:
        qname, cursor = _dns_name(response, 12)
        if cursor + 4 > len(response):
            return False
        qtype, qclass = struct.unpack_from("!HH", response, cursor)
        if qname.lower() != hostname.lower() or qtype != 1 or qclass != 1:
            return False
        cursor += 4
        addresses = []
        for _ in range(answers):
            name, cursor = _dns_name(response, cursor)
            if cursor + 10 > len(response):
                return False
            rtype, rclass, _ttl, length = struct.unpack_from("!HHIH", response, cursor)
            cursor += 10
            if cursor + length > len(response):
                return False
            payload = response[cursor:cursor + length]
            cursor += length
            if rtype == 1 and rclass == 1:
                if name.lower() != hostname.lower() or length != 4:
                    return False
                addresses.append(ipaddress.IPv4Address(payload))
            elif rtype == 5 and name.lower() == hostname.lower():
                return False  # Do not silently follow a CNAME to another address.
        return bool(addresses) and all(address == expected for address in addresses)
    except (ValueError, UnicodeError, struct.error):
        return False


def pihole_dns_matches(manifest: dict, domain: str, server_ip: str,
                       expected_ip: str, *,
                       socket_factory: Callable | None = None,
                       timeout: float = 2.0) -> bool:
    """Query the Pi-hole listener directly; never change host DNS configuration.

    The caller must pass the configured Pi-hole listen address, normally the
    host IPv4. This checks an A record only, not who owns the DNS listener,
    deployment readiness, or whether remote clients use Pi-hole.
    """
    try:
        normalized = validate_manifest(manifest)
        if not normalized["web"]["enabled"]:
            return False
        hostname = registry_entry(normalized, domain)["hostname"]
        server = ipaddress.IPv4Address(server_ip)
        expected = ipaddress.IPv4Address(expected_ip)
        if any(ip.is_unspecified or ip.is_multicast or ip.is_loopback
               for ip in (server, expected)):
            return False
        if not isinstance(timeout, (int, float)) or not 0 < timeout <= 10:
            return False
        transaction = int.from_bytes(os.urandom(2), "big")
        request = (struct.pack("!HHHHHH", transaction, 0x0100, 1, 0, 0, 0) +
                   _encode_name(hostname) + struct.pack("!HH", 1, 1))
        factory = socket_factory if socket_factory is not None else socket.socket
        with factory(socket.AF_INET, socket.SOCK_DGRAM) as client:
            client.settimeout(timeout)
            client.connect((str(server), 53))
            if client.send(request) != len(request):
                return False
            reply = client.recv(4096)
        return _matches_a_response(reply, transaction, hostname, expected)
    except Exception:
        return False


def _absent_a_reply(response: bytes, request_id: int, hostname: str) -> bool:
    """A validated NXDOMAIN or NOERROR/NODATA reply, not a DNS timeout."""
    if not isinstance(response, bytes) or len(response) < 12:
        return False
    txid, flags, questions, answers, _authority, _additional = struct.unpack_from(
        "!HHHHHH", response)
    if (txid != request_id or not flags & 0x8000 or
            (flags & 0x7A0F) not in (0, 3) or questions != 1 or answers != 0):
        return False
    try:
        question, cursor = _dns_name(response, 12)
        if cursor + 4 > len(response):
            return False
        qtype, qclass = struct.unpack_from("!HH", response, cursor)
        return question.lower() == hostname.lower() and qtype == 1 and qclass == 1
    except (ValueError, UnicodeError, struct.error):
        return False


def pihole_dns_ready_for_saved(manifest: dict, domain: str, server_ip: str,
                               expected_ip: str, *,
                               socket_factory: Callable | None = None,
                               timeout: float = 2.0) -> bool:
    """Check a saved app's DNS prerequisites without requiring its new A record.

    Verify the existing core vault hostname first. Then accept the proposed
    hostname only when it resolves to the configured IP or has a validated
    absent A answer. Other IPs and malformed or missing replies block.

    Pi-hole's domain-wide address rule may already resolve an unregistered
    hostname. A match is not proof of per-app record ownership or deployment.
    """
    try:
        normalized = validate_manifest(manifest)
        if not normalized["web"]["enabled"]:
            return False
        hostname = registry_entry(normalized, domain)["hostname"]
        expected = ipaddress.IPv4Address(expected_ip)
        server = ipaddress.IPv4Address(server_ip)
        if any(ip.is_unspecified or ip.is_multicast or ip.is_loopback
               for ip in (expected, server)):
            return False
        if not isinstance(timeout, (int, float)) or not 0 < timeout <= 10:
            return False

        # A known core hostname must work before an absent new name is accepted.
        core_manifest = dict(normalized)
        core_manifest["web"] = {**normalized["web"], "subdomain": "vault"}
        if not pihole_dns_matches(
                core_manifest, domain, server_ip, expected_ip,
                socket_factory=socket_factory, timeout=timeout):
            return False

        transaction = int.from_bytes(os.urandom(2), "big")
        request = (struct.pack("!HHHHHH", transaction, 0x0100, 1, 0, 0, 0) +
                   _encode_name(hostname) + struct.pack("!HH", 1, 1))
        factory = socket_factory if socket_factory is not None else socket.socket
        with factory(socket.AF_INET, socket.SOCK_DGRAM) as client:
            client.settimeout(timeout)
            client.connect((str(server), 53))
            if client.send(request) != len(request):
                return False
            response = client.recv(4096)
        return (_matches_a_response(response, transaction, hostname, expected) or
                _absent_a_reply(response, transaction, hostname))
    except Exception:
        return False
