"""Per-application read-only probes for the existing App Manager integrations.

NPM and HTTPS share one per-application snapshot. Pi-hole DNS is queried at
the configured server. Homepage, AutoKuma, notifications and WUD reuse their
existing, isolated read-only draft validators. Backup remains unverified.
These checks never execute deployment or grant permission to do so.
"""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from app_integration_dns import pihole_dns_ready_for_saved
from app_integration_npm import check_npm_and_tls
from app_integration_homepage import homepage_draft_ready
from app_integration_kuma import autokuma_draft_ready
from app_integration_notifications import notifications_draft_ready
from app_integration_wud import wud_draft_ready


def make_probes(manifest: dict, domain: str, server_ip: str, *,
                stacks: Path | None = None,
                staged_compose: Path | None = None,
                npm_checker: Callable = check_npm_and_tls,
                dns_checker: Callable = pihole_dns_ready_for_saved,
                homepage_checker: Callable = homepage_draft_ready,
                kuma_checker: Callable = autokuma_draft_ready,
                notifications_checker: Callable = notifications_draft_ready,
                wud_checker: Callable = wud_draft_ready) -> dict:
    """Return lazy callbacks for validated integrations, without side effects.

    The optional stack and staged Compose paths are supplied by batch-check.
    Existing callers that only need NPM, DNS and HTTPS remain compatible.
    The absence of a staged Compose file makes WUD fail closed.
    """
    cache = None

    def npm_results() -> dict:
        nonlocal cache
        if cache is None:
            try:
                response = npm_checker(manifest, domain)
            except Exception:
                response = None
            cache = {
                key: isinstance(response, dict) and response.get(key) is True
                for key in ("npm", "https")
            }
        return cache

    def check_dns() -> bool:
        try:
            return dns_checker(manifest, domain, server_ip, server_ip) is True
        except Exception:
            return False

    probes = {
        "npm": lambda: npm_results()["npm"],
        "dns": check_dns,
        "https": lambda: npm_results()["https"],
    }

    if stacks is not None:
        root = Path(stacks)
        source = Path(staged_compose) if staged_compose is not None else None

        def strict_check(checker: Callable, *args) -> bool:
            try:
                return checker(*args) is True
            except Exception:
                return False

        probes.update({
            "homepage": lambda: strict_check(homepage_checker, manifest, domain, root),
            "kuma": lambda: strict_check(kuma_checker, manifest, domain, root),
            "notifications": lambda: strict_check(notifications_checker, manifest, root),
            "wud": (lambda: strict_check(wud_checker, manifest, root, source)
                    if source is not None else False),
        })

    return probes
