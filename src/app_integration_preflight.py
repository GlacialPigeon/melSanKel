"""Fail-closed, read-only integration preflight dispatcher.

The checks are supplied by existing integration modules. Until a real probe is
wired and verified, an enabled integration is always a blocker. This module
does not make network calls, change files, or mark deployment safe.
"""
from __future__ import annotations

from collections.abc import Callable

from app_manifest import INTEGRATIONS, validate_manifest


def check_integrations(manifest: dict, probes: dict[str, Callable[[], bool]] | None = None) -> dict:
    normalized = validate_manifest(manifest)
    enabled = [name for name in INTEGRATIONS if normalized["integrations"][name]]
    probes = probes or {}
    checks = {}
    blockers = []
    for name in enabled:
        probe = probes.get(name)
        if not callable(probe):
            checks[name] = "NOT_CHECKED"
            blockers.append(name + ": no verified read-only integration probe")
            continue
        try:
            verified = probe()
        except Exception:
            verified = False
        if verified is True:
            checks[name] = "PASS"
        else:
            checks[name] = "FAIL"
            blockers.append(name + ": integration preflight not verified")
    return {
        "ready": not blockers,
        "checks": checks,
        "blockers": blockers,
        "verified_integrations": enabled if not blockers else [],
        "read_only": True,
    }
