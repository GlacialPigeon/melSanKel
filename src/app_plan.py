"""Deterministic, read-only integration plan for a user Compose app.

Never performs network, Docker, certificate, DNS or persistent registry writes.
Values here describe intended infrastructure, not proof of its availability.
"""
from __future__ import annotations

from app_manifest import registry_entry, validate_manifest


def plan(manifest: dict, domain: str) -> dict:
    m = validate_manifest(manifest)
    entry = registry_entry(m, domain)
    integrations = m["integrations"]
    web = m["web"]
    actions = []
    if web["enabled"]:
        hostname = entry["hostname"]
        if integrations["dns"]:
            actions.append({"component": "pihole", "action": "dns_record", "hostname": hostname})
        if integrations["npm"]:
            actions.append({
                "component": "npm", "action": "proxy_host",
                "hostname": hostname, "upstream_service": web["service"],
                "upstream_port": web["port"], "upstream_scheme": "http",
                "access": "private",
            })
        if integrations["https"]:
            actions.append({
                "component": "certificate", "action": "reuse_wildcard",
                "hostname": hostname, "request_new_certificate": False,
            })
        if integrations["homepage"]:
            actions.append({"component": "homepage", "action": "link", "url": entry["url"]})
        if integrations["kuma"]:
            actions.append({
                "component": "autokuma", "action": "http_monitor",
                "url": entry["url"], "active": False,
            })
    elif integrations["kuma"]:
        actions.append({
            "component": "autokuma", "action": "container_monitor",
            "active": False, "requires_supported_monitor_type": True,
        })
    if integrations["notifications"]:
        actions.append({
            "component": "notifications", "action": "reuse_channels",
            "sources": ["kuma", "watch"], "create_app_bot": False,
        })
    if integrations["wud"]:
        actions.append({
            "component": "wud", "action": "observe_compose_images",
            "automatic_updates": False,
        })
    if integrations["backup"]:
        actions.append({
            "component": "backup", "action": "review_data_paths",
            "include_unverified_paths": False,
        })
    return {
        "schema_version": 1,
        "slug": entry["slug"],
        "hostname": entry["hostname"],
        "url": entry["url"],
        "mode": "plan_only",
        "actions": actions,
        "preconditions": [
            "Service and its external dependencies have been reviewed",
            "No conflicting slug, hostname, Docker ports or networks",
            "Application upstream is reachable by Nginx Proxy Manager",
            "Requested hostname is covered by an existing valid wildcard certificate",
            "Integrations can be created without modifying unrelated resources",
        ],
    }
