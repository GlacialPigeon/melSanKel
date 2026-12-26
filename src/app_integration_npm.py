"""Read-only NPM inventory acquisition for App Manager preflight.

Reuses the existing NPM client without its interactive authenticate() method.
One standard authentication token request is needed to perform read-only GETs.
No NPM configuration writes, credential prompts or local file changes occur.
This is an internal adapter; it does not authorize application deployment.
"""
from __future__ import annotations

from collections.abc import Callable

from app_integration_readonly import (
    npm_hostname_available, wildcard_certificate_available,
)


def read_npm_inventory(client_factory: Callable | None = None) -> tuple[list, list] | None:
    """Fetch NPM proxy hosts and certificates once, failing closed on any error.

    Authentication can issue a temporary NPM bearer token. It is held only in
    memory, removed from the client after use, and never included in the result.
    The existing Npm.authenticate() can prompt or update settings, so it must
    not be used by this preflight adapter.
    """
    client = None
    try:
        if client_factory is None:
            from cli.proxy import Npm
            client_factory = Npm
        client = client_factory()
        login = client.login
        if (not isinstance(login, dict) or
                not isinstance(login.get("identity"), str) or not login["identity"] or
                not isinstance(login.get("secret"), str) or not login["secret"]):
            return None
        auth = client.request("/tokens", login, timeout=8)
        token = auth.get("token") if isinstance(auth, dict) else None
        if not isinstance(token, str) or not token:
            return None
        client.token = token
        proxies = client.request("/nginx/proxy-hosts", timeout=8)
        certificates = client.request("/nginx/certificates", timeout=8)
        if not isinstance(proxies, list) or not isinstance(certificates, list):
            return None
        return proxies, certificates
    except Exception:
        # Deliberately do not expose endpoint responses, tokens or passwords.
        return None
    finally:
        if client is not None:
            try:
                client.token = ""
            except Exception:
                pass


def check_npm_and_tls(manifest: dict, domain: str, *,
                      client_factory: Callable | None = None,
                      now=None) -> dict[str, bool]:
    """Check NPM name collisions and its wildcard inventory without mutation.

    False means blocked or not verified; passing does not test proxy routing,
    TLS private keys, DNS, or integration rollback.
    """
    snapshot = read_npm_inventory(client_factory)
    if snapshot is None:
        return {"npm": False, "https": False}
    proxies, certs = snapshot
    try:
        return {
            "npm": npm_hostname_available(manifest, domain, proxies),
            "https": wildcard_certificate_available(manifest, domain, certs, now=now),
        }
    except (ValueError, KeyError, TypeError):
        return {"npm": False, "https": False}
