"""Compose settings that give an application more power over this device than a normal container has.

They are reported as findings of the dependency check, next to "uses volumes" and the like, so the person has to
accept each one by its name. Some of them are marked "(high risk)": with them an application can read or change
the whole device. They need their own confirmation (wizard) or their exact name in `accept_findings` (folder).

This module only reads a Compose document. It starts nothing and changes nothing.
"""
from __future__ import annotations

HIGH_MARK = " (high risk)"
# Capabilities that are close to full control of the device.
DANGEROUS_CAPS = frozenset({"ALL", "SYS_ADMIN", "SYS_MODULE", "SYS_PTRACE", "SYS_RAWIO", "DAC_READ_SEARCH"})
SOCKETS = ("docker.sock", "containerd.sock", "podman.sock")
UNCONFINED = ("unconfined",)


def is_high(finding: str) -> bool:
    return finding.endswith(HIGH_MARK)


def high(findings) -> list[str]:
    """The findings of a list that need their own confirmation."""
    return [item for item in findings if is_high(item)]


def _text(value) -> str:
    return str(value).strip().lower()


def _mounts_socket(service: dict) -> bool:
    for entry in service.get("volumes") or []:
        if isinstance(entry, dict):
            source = str(entry.get("source", ""))
        else:
            source = str(entry).split(":", 1)[0]
        if any(name in source for name in SOCKETS):
            return True
    return False


def _caps(service: dict) -> list[str]:
    value = service.get("cap_add")
    return [str(item).upper().removeprefix("CAP_") for item in value] if isinstance(value, list) else []


def _options(service: dict) -> list[str]:
    value = service.get("security_opt")
    return [_text(item) for item in value] if isinstance(value, list) else []


def service_findings(name: str, service: dict) -> list[str]:
    """The findings of one Compose service, high risk ones first. The texts are stable: they are what `accept_findings` names."""
    found: list[str] = []
    if service.get("privileged") in (True, "true", "True"):
        found.append(f"{name}: runs privileged" + HIGH_MARK)
    if _mounts_socket(service):
        found.append(f"{name}: can control Docker through its socket" + HIGH_MARK)
    if _text(service.get("pid")) == "host":
        found.append(f"{name}: shares the host process space (pid: host)" + HIGH_MARK)
    if _text(service.get("ipc")) == "host":
        found.append(f"{name}: shares the host memory (ipc: host)" + HIGH_MARK)
    caps = _caps(service)
    if any(cap in DANGEROUS_CAPS for cap in caps):
        found.append(f"{name}: adds powerful capabilities (cap_add: " + ", ".join(sorted(set(caps) & DANGEROUS_CAPS)) + ")" + HIGH_MARK)
    elif caps:
        found.append(f"{name}: uses cap_add")
    options = _options(service)
    if any(word in option for option in options for word in UNCONFINED):
        found.append(f"{name}: turns off a security profile (security_opt)" + HIGH_MARK)
    elif options:
        found.append(f"{name}: uses security_opt")
    if service.get("devices"):
        found.append(f"{name}: uses devices")
    if _text(service.get("network_mode")) == "host":
        found.append(f"{name}: uses network_mode: host")
    return found


def findings(compose: dict) -> list[str]:
    result: list[str] = []
    for name, service in (compose.get("services") or {}).items():
        if isinstance(service, dict):
            result.extend(service_findings(name, service))
    return result
