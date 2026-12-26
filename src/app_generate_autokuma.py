"""Pure static HTTP monitor generator for App Manager web applications.

Matches existing melSanKel AutoKuma monitor defaults and returns only an
in-memory model or JSON string. Does not write files or activate monitors.
"""
from __future__ import annotations

import json
from app_manifest import ManifestError, registry_entry, validate_manifest

MONITOR_STATUSES = ["200-399", "401", "403"]


def build_autokuma_monitor(manifest: dict, domain: str) -> dict:
    """Build one HTTP monitor, inactive until the later start integration."""
    normalized = validate_manifest(manifest)
    if normalized["integrations"]["kuma"] is not True:
        raise ManifestError("AutoKuma integration is not enabled")
    if not normalized["web"]["enabled"]:
        raise ManifestError("headless AutoKuma monitor type is not verified")
    entry = registry_entry(normalized, domain)
    if not entry["hostname"] or not entry["url"]:
        raise ManifestError("web address is missing")
    return {
        "type": "http",
        "name": entry["name"],
        "url": entry["url"],
        "interval": 60,
        "max_retries": 2,
        "maxredirects": 0,
        "active": False,
        "accepted_statuscodes": list(MONITOR_STATUSES),
        "description": "melSanKel: HTTPS domain.",
    }


def render_autokuma_monitor(manifest: dict, domain: str) -> str:
    """Render stable UTF-8 compatible JSON with trailing newline."""
    return json.dumps(
        build_autokuma_monitor(manifest, domain),
        indent=2, ensure_ascii=False,
    ) + "\n"
