"""Pure read-only validation of NPM inventory and existing wildcard certificate.

These checks accept snapshots from an authenticated, read-only NPM client.
They make no HTTP, Docker, filesystem or credential calls. Passing either
check is not a full integration preflight or permission to deploy.
"""
from __future__ import annotations

import datetime as dt

import certificates as certificate_setup
from app_manifest import registry_entry, validate_manifest


def _identity(manifest: dict, domain: str) -> tuple[str, str] | None:
    normalized = validate_manifest(manifest)
    if not normalized["web"]["enabled"]:
        return None
    hostname = registry_entry(normalized, domain)["hostname"].lower()
    suffix = hostname.split(".", 1)[1]
    return hostname, suffix


def npm_hostname_available(manifest: dict, domain: str, proxy_hosts: object) -> bool:
    """True only if a well-formed NPM proxy inventory has no conflicting host."""
    identity = _identity(manifest, domain)
    if identity is None or not isinstance(proxy_hosts, list):
        return False
    hostname, suffix = identity
    wildcard = "*." + suffix
    for proxy in proxy_hosts:
        if not isinstance(proxy, dict):
            return False
        names = proxy.get("domain_names")
        if not isinstance(names, list):
            return False
        for name in names:
            if not isinstance(name, str):
                return False
            candidate = name.rstrip(".").lower()
            if candidate in (hostname, wildcard):
                return False
    return True


def wildcard_certificate_available(manifest: dict, domain: str, certificates: object,
                                   *, now: dt.datetime | None = None) -> bool:
    """Confirm an unexpired, matching wildcard in NPM's inventory.

    The inventory alone cannot prove that a private key is readable or that
    NPM can serve the certificate. Those require separate infrastructure probes.
    """
    identity = _identity(manifest, domain)
    if identity is None or not isinstance(certificates, list):
        return False
    _, suffix = identity
    wanted = "*." + suffix
    current = now if now is not None else dt.datetime.now(dt.timezone.utc)
    if current.tzinfo is None or current.utcoffset() is None:
        return False
    for certificate in certificates:
        if not isinstance(certificate, dict):
            return False
        names = certificate.get("domain_names")
        if not isinstance(names, list) or any(not isinstance(name, str) for name in names):
            return False
        if (certificate.get("provider") != certificate_setup.way().NPM_PROVIDER or
                wanted not in {name.rstrip(".").lower() for name in names}):
            continue
        identifier = certificate.get("id")
        expiry = certificate.get("expires_on")
        if type(identifier) is not int or identifier < 1 or not isinstance(expiry, str):
            return False
        try:
            end = dt.datetime.fromisoformat(expiry.replace("Z", "+00:00"))
        except ValueError:
            return False
        if end.tzinfo is None:
            end = end.replace(tzinfo=dt.timezone.utc)
        if end.utcoffset() is None:
            return False
        if end > current:
            return True
    return False
