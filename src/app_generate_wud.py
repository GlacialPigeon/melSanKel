"""Pure WUD Compose override generator for new App Manager applications.

Returns only an in-memory model or YAML text. No file writes, Docker updates,
container starts, changes to the original Compose, or WUD API calls.
"""
from __future__ import annotations

import re
from pathlib import Path

import yaml

from app_integration_wud import _compose_label_ready, _labels
from app_manifest import ManifestError, NETWORK_REASON, WUD_REASON, validate_manifest

OVERRIDE_FILENAME = "compose.melsankel.yaml"
OPT_IN_LABELS = {"wud.watch": "true", "wud.watch.digest": "true"}
LAB_NETWORK = "mlsk_lab"
MANAGED_LABEL = "io.melsankel.managed"
APP_LABEL = "io.melsankel.app"
DISPLAY_LABEL = "wud.display.name"
FILE_LABEL = "wud.compose.file"
SERVICE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")


def _check_source_overrides(overrides, service_names: set[str]) -> None:
    """Reject explicit WUD opt-outs before a managed layer can override them.

    Source overrides are unmerged Compose documents in their original order.
    Effective image selection is checked separately by Docker Compose.
    """
    if not isinstance(overrides, (list, tuple)):
        raise ManifestError(WUD_REASON)
    for document in overrides:
        if not isinstance(document, dict) or "include" in document or "extends" in document:
            raise ManifestError("unsupported Compose document or include")
        services = document.get("services", {})
        if not isinstance(services, dict):
            raise ManifestError(WUD_REASON)
        for name, service in services.items():
            if (name not in service_names or not isinstance(service, dict) or
                    "extends" in service):
                raise ManifestError("unsupported Compose service definition")
            labels = _labels(service)
            if labels is None:
                raise ManifestError(WUD_REASON)
            for key in OPT_IN_LABELS:
                if (key in labels and labels[key] is not True and
                        str(labels[key]).lower() != "true"):
                    raise ManifestError(WUD_REASON)


def _managed_service(normalized: dict, name: str, service: dict,
                     project_dir, main: str) -> dict:
    """The extra settings of one service in the full managed layer.

    The image is repeated on purpose: WUD rewrites the Compose file named by
    `wud.compose.file`, so it rewrites this layer and never the user's file.
    The layer comes last, so its image is the one that Compose uses.
    """
    image = service.get("image")
    if not isinstance(image, str) or not image.strip():
        raise ManifestError(WUD_REASON)
    labels = _labels(service)
    if labels is None:
        raise ManifestError(WUD_REASON)
    slug = normalized["app"]["slug"]
    added = {MANAGED_LABEL: "true", APP_LABEL: slug,
             FILE_LABEL: str(Path(project_dir) / OVERRIDE_FILENAME)}
    for key in (MANAGED_LABEL, APP_LABEL, FILE_LABEL):
        if key in labels:
            raise ManifestError(WUD_REASON)
    if DISPLAY_LABEL not in labels:
        added[DISPLAY_LABEL] = normalized["app"]["name"] + (
            "" if name == main else " / " + name)
    return {"image": image, "labels": {**OPT_IN_LABELS, **added}}


def build_wud_override(manifest: dict, compose: dict, *,
                       source_overrides=(), project_dir=None) -> dict:
    """Generate opt-in labels for every service, without modifying inputs.

    With `project_dir` (the final folder of the project) the layer is the full
    managed layer: image, labels for WUD and melSanKel, and the shared lab
    network for the web service when the proxy integration is on.
    """
    normalized = validate_manifest(manifest)
    if normalized["integrations"]["wud"] is not True:
        raise ManifestError("WUD integration is not enabled")
    if not isinstance(compose, dict) or "include" in compose or "extends" in compose:
        raise ManifestError("unsupported Compose document or include")
    services = compose.get("services")
    if not isinstance(services, dict) or not services:
        raise ManifestError("Compose services must be a non-empty mapping")
    if any(not isinstance(name, str) or SERVICE_NAME.fullmatch(name) is None
           or not isinstance(service, dict) or "extends" in service
           for name, service in services.items()):
        raise ManifestError("unsupported Compose service definition")
    if (normalized["web"]["enabled"] and
            normalized["web"]["service"] not in services):
        raise ManifestError("web service is absent from Compose")
    _check_source_overrides(source_overrides, set(services))
    try:
        source = yaml.safe_dump(compose, sort_keys=False, allow_unicode=True)
        verified = _compose_label_ready(source.encode("utf-8"))
    except (TypeError, ValueError, UnicodeError, yaml.YAMLError):
        verified = False
    if not verified:
        raise ManifestError(WUD_REASON)
    if project_dir is None:
        return {"services": {
            name: {"labels": dict(OPT_IN_LABELS)} for name in services
        }}
    web = normalized["web"]
    main = web["service"] if web["enabled"] else next(iter(services))
    layer = {"services": {name: _managed_service(normalized, name, service,
                                                 project_dir, main)
                          for name, service in services.items()}}
    if web["enabled"] and normalized["integrations"].get("npm"):
        service = services[web["service"]]
        top = compose.get("networks")
        top = top if isinstance(top, dict) else {}
        current = service.get("networks") or {"default": {}}
        if isinstance(current, list):
            current = {item: {} for item in current}
        if service.get("network_mode") or not isinstance(current, dict):
            raise ManifestError(NETWORK_REASON)
        if LAB_NETWORK in current or LAB_NETWORK in top:
            # The person already joined the lab network: that is fine when it is the external one of melSanKel.
            declared = top.get(LAB_NETWORK) or {}
            if LAB_NETWORK in current and isinstance(declared, dict) and declared.get("external"):
                return layer
            raise ManifestError(NETWORK_REASON)
        # Keep every network the service already has: a merge only adds keys.
        attached = {key: {} for key in current}
        attached[LAB_NETWORK] = {"aliases": [normalized["app"]["slug"]]}
        layer["services"][web["service"]]["networks"] = attached
        layer["networks"] = {LAB_NETWORK: {"external": True, "name": LAB_NETWORK}}
    return layer


def render_wud_override(manifest: dict, compose: dict, *,
                        source_overrides=(), project_dir=None) -> str:
    """Render deterministic Compose YAML for later managed storage."""
    return yaml.safe_dump(
        build_wud_override(manifest, compose, source_overrides=source_overrides,
                           project_dir=project_dir),
        sort_keys=False, allow_unicode=True,
    )
