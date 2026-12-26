"""Conservative host port preflight for user-supplied Docker Compose projects.

A preflight is advisory, never a reservation. Deployment must recheck
immediately before Docker starts and treat Docker bind failures as authoritative.
Only explicitly published ports consume host ports; expose does not.
"""
from __future__ import annotations

import ipaddress
import socket
import subprocess
from typing import Any


def _parse_port(item: Any) -> tuple[str, int, str] | None:
    if isinstance(item, int) and not isinstance(item, bool):
        return None  # container-only port, dynamically published if used
    if isinstance(item, dict):
        published = item.get("published")
        protocol = str(item.get("protocol", "tcp")).lower()
        host = str(item.get("host_ip") or "0.0.0.0")
        if published is None:
            return None
        if not str(published).isdigit():
            return None  # dynamic allocation or range needs review
        return (host, int(published), protocol)
    if not isinstance(item, str):
        return None
    value, _, proto = item.partition("/")
    proto = proto.lower() if proto else "tcp"
    segments = value.rsplit(":", 2)
    if len(segments) == 1:
        return None  # dynamic host allocation
    if len(segments) == 2:
        host, published = "0.0.0.0", segments[0]
    else:
        host, published = segments[0].strip("[]") or "0.0.0.0", segments[1]
    if not published.isdigit():
        return None
    return (host, int(published), proto)


def _overlap(first: str, second: str) -> bool:
    if first == second:
        return True
    try:
        a, b = ipaddress.ip_address(first), ipaddress.ip_address(second)
    except ValueError:
        return True  # unknown binding treated conservatively
    if a.version != b.version:
        return True  # dual-stack behavior is platform-dependent
    return a.is_unspecified or b.is_unspecified


def _probe(host: str, port: int, protocol: str) -> str:
    try:
        family = socket.AF_INET6 if ":" in host else socket.AF_INET
        kind = socket.SOCK_DGRAM if protocol == "udp" else socket.SOCK_STREAM
        with socket.socket(family, kind) as sock:
            sock.bind((host, port))
        return "available_now"
    except OSError as exc:
        return "unavailable_or_unbindable:" + type(exc).__name__


def check_ports(compose: dict, *, probe=_probe, docker_ps=None) -> dict:
    """Check declared host bindings, intra-Compose conflicts and host sockets.

    docker_ps may be a list of published bindings supplied by an inventory
    caller: dicts with host, port and protocol. It is not queried implicitly.
    """
    published = []
    warnings = []
    for name, service in compose["services"].items():
        if service.get("network_mode") == "host":
            warnings.append(name + ": host networking bypasses published-port checks")
        ports = service.get("ports", [])
        if ports is None:
            continue
        if not isinstance(ports, list):
            warnings.append(name + ": ports format needs review")
            continue
        for value in ports:
            parsed = _parse_port(value)
            if parsed is None:
                warnings.append(name + ": dynamic or unsupported port mapping needs review")
                continue
            host, port, proto = parsed
            if proto not in ("tcp", "udp") or not 1 <= port <= 65535:
                warnings.append(name + ": invalid host port or protocol")
                continue
            published.append({"service": name, "host": host, "port": port,
                              "protocol": proto})
    conflicts = []
    occupied = docker_ps or []
    for index, item in enumerate(published):
        for other in published[:index]:
            if item["port"] == other["port"] and item["protocol"] == other["protocol"] and _overlap(item["host"], other["host"]):
                conflicts.append({"kind": "within_compose", "first": other, "second": item})
        for other in occupied:
            if item["port"] == other["port"] and item["protocol"] == other["protocol"] and _overlap(item["host"], other["host"]):
                conflicts.append({"kind": "docker", "requested": item, "existing": other})
        state = probe(item["host"], item["port"], item["protocol"])
        if state != "available_now":
            conflicts.append({"kind": "host_socket", "requested": item, "reason": state})
    return {"ports": published, "conflicts": conflicts, "warnings": warnings,
            "available_now": not conflicts and not warnings,
            "reservation": False}

def docker_bindings(*, docker="docker") -> list[dict]:
    """Read currently published Docker host bindings; fail closed on errors."""
    import json
    try:
        ids = subprocess.run(
            [docker, "ps", "-q"], capture_output=True, text=True, timeout=20, check=True
        ).stdout.split()
        if not ids:
            return []
        result = subprocess.run(
            [docker, "inspect", "--format", "{{json .NetworkSettings.Ports}}", *ids],
            capture_output=True, text=True, timeout=20, check=True,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("Docker published-port inventory is unavailable") from exc
    bindings = []
    try:
        for line in result.stdout.splitlines():
            for internal, mappings in (json.loads(line) or {}).items():
                protocol = internal.rsplit("/", 1)[-1].lower()
                for mapping in mappings or []:
                    bindings.append({
                        "host": mapping["HostIp"] or "0.0.0.0",
                        "port": int(mapping["HostPort"]), "protocol": protocol,
                    })
    except (ValueError, KeyError, TypeError) as exc:
        raise RuntimeError("Docker published-port inventory is malformed") from exc
    return bindings
