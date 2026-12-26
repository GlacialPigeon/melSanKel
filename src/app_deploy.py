"""Deployment readiness gate for universal Compose imports.

No application-specific rules and no mutations. Docker Compose is only asked
to render and validate its configuration; no containers are created or started.
"""
from __future__ import annotations

import copy
import json
import subprocess
from pathlib import Path

import yaml

from app_import import (deployment_preflight, inspect_compose,
                        _source_override_bytes, _parse_source_overrides)
from app_generate_wud import OVERRIDE_FILENAME, OPT_IN_LABELS, render_wud_override
from app_manifest import ManifestError, WUD_REASON, validate_manifest
from app_ports import check_ports, docker_bindings
from compose_files import files as compose_files, SOURCE_OVERRIDES


def _wud_only_labels_changed(before: dict, after: dict) -> bool:
    """The managed layer may add two WUD opt-ins, but change nothing else."""
    if not isinstance(after, dict):
        return False
    expected = copy.deepcopy(before)
    services = expected.get("services")
    if not isinstance(services, dict):
        return False
    for service in services.values():
        labels = service.setdefault("labels", {})
        if not isinstance(labels, dict):
            return False
        if any(key in labels and str(labels[key]).lower() != "true"
               for key in OPT_IN_LABELS):
            return False
        labels.update(OPT_IN_LABELS)
    return expected == after


def _managed_layer_applied(before: dict, after: dict, layer: dict) -> bool:
    """The full managed layer adds exactly its labels and lab network.

    The image in the layer must equal the effective image, so that Compose
    resolves the same configuration as before the layer existed.
    """
    from app_generate_wud import LAB_NETWORK
    if not isinstance(after, dict) or not isinstance(layer, dict):
        return False
    expected = copy.deepcopy(before)
    services = expected.get("services")
    if not isinstance(services, dict) or set(layer.get("services", {})) != set(services):
        return False
    for name, extra in layer["services"].items():
        service = services[name]
        if extra.get("image") != service.get("image"):
            return False
        labels = service.setdefault("labels", {})
        if not isinstance(labels, dict):
            return False
        if any(key in labels and str(labels[key]).lower() != "true"
               for key in OPT_IN_LABELS):
            return False
        labels.update(extra["labels"])
        if "networks" in extra:
            attached = service.get("networks")
            if not isinstance(attached, dict):
                attached = {"default": None}
            attached[LAB_NETWORK] = dict(extra["networks"][LAB_NETWORK])
            service["networks"] = attached
    if "networks" in layer:
        top = expected.setdefault("networks", {})
        top[LAB_NETWORK] = {"name": LAB_NETWORK, "external": True}

    def plain(value):
        # An empty network entry is the same as an absent setting.
        if isinstance(value, dict):
            return {key: plain(item) for key, item in value.items()
                    if item not in (None, {})}
        if isinstance(value, list):
            return [plain(item) for item in value]
        return value
    return plain(expected) == plain(after)


def _review_accepted(folder: Path, local: dict) -> bool:
    """The person agreed to exactly the findings that the dependency check reports now."""
    try:
        record = json.loads((Path(folder) / "dependencies.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return (isinstance(record, dict) and isinstance(record.get("accepted_findings"), list)
            and record["accepted_findings"] == local["findings"])


def explain(result: dict) -> str:
    """Why `check_staged` said no, for the person who added the application."""
    reason = result.get("reason") or "it did not pass the check"
    if reason.startswith("Requested host ports"):
        taken = sorted({item.get("requested", item.get("second", {})).get("port") for item in result.get("ports", {}).get("conflicts", [])} - {None})
        return "it wants to open a port on this server that is taken already" + (": " + ", ".join(map(str, taken)) if taken else "")
    if reason.startswith("Compose dependencies"):
        found = result.get("local", {}).get("findings", [])
        return "these settings were not accepted" + (": " + ", ".join(found) if found else "")
    if reason.startswith("Docker Compose configuration"):
        return "Docker does not accept its Compose file. To see why, run docker compose config --quiet in its folder"
    if reason.startswith(("Docker Compose validation", "Cannot inspect")):
        return "Docker does not answer"
    return reason


def check_staged(folder: Path, *, docker="docker", verify_wud=False,
                 _capture_wud=False, project_dir=None) -> dict:
    if _capture_wud and not verify_wud:
        raise ValueError("WUD document requires WUD preview")
    folder = Path(folder)
    if not folder.is_dir() or folder.is_symlink():
        raise ManifestError("staged application directory is missing or unsafe")
    manifest_path = folder / "manifest.json"
    compose_path = folder / "compose.yaml"
    if any(p.is_symlink() for p in (manifest_path, compose_path,
                                    *(folder / name for name in SOURCE_OVERRIDES))):
        raise ManifestError("staged manifest and Compose must not be symlinks")
    manifest = validate_manifest(json.loads(manifest_path.read_text(encoding="utf-8")))
    if manifest["source"]["file"] != "compose.yaml":
        raise ManifestError("staged manifest must refer to compose.yaml")
    compose_document = inspect_compose(compose_path)
    local = deployment_preflight(compose_path)
    if local["blockers"] or (local["requires_review"] and not _review_accepted(folder, local)):
        return {
            "ready": False, "slug": manifest["app"]["slug"],
            "reason": "Compose dependencies require review",
            "local": local, "compose": "NOT_RUN",
        }
    # Docker's own published-port inventory catches bindings that a socket
    # probe alone may miss. Failure to read the inventory blocks readiness.
    try:
        docker_ports = docker_bindings(docker=docker)
    except RuntimeError:
        return {
            "ready": False, "slug": manifest["app"]["slug"],
            "reason": "Cannot inspect existing Docker published ports",
            "local": local, "compose": "NOT_RUN",
        }
    # Docker Compose resolves the effective image, services and ports across
    # every user-supplied source layer. Never use the base YAML for port safety.
    # Do not pass the optional managed WUD layer until it is generated and
    # transactionally attached by the later integration phase.
    source_files = compose_files(folder)
    command = [docker, "compose", "--project-directory", str(folder)]
    for source in source_files:
        command.extend(["-f", str(source)])
    command.extend(["config", "--format", "json", "--no-env-resolution"])
    # The JSON output can contain interpolated secrets. It is only inspected
    # in memory and never returned or exposed in diagnostics.
    try:
        proc = subprocess.run(
            command, cwd=folder, capture_output=True, text=True,
            timeout=30, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {
            "ready": False, "slug": manifest["app"]["slug"],
            "reason": "Docker Compose validation unavailable: " + type(exc).__name__,
            "local": local, "compose": "NOT_RUN",
        }
    invalid_config = proc.returncode != 0
    if not invalid_config:
        try:
            effective = json.loads(proc.stdout)
            services = effective["services"]
            if (not isinstance(services, dict) or not services or
                    any(not isinstance(item, dict) or
                        not isinstance(item.get("image"), str) or
                        not item["image"].strip()
                        for item in services.values())):
                invalid_config = True
        except (TypeError, ValueError, KeyError):
            invalid_config = True
    if invalid_config:
        return {
            "ready": False, "slug": manifest["app"]["slug"],
            "reason": "Docker Compose configuration rejected (details withheld to protect secrets)",
            "local": local, "compose": "FAIL",
        }
    if manifest["web"]["enabled"] and manifest["web"]["service"] not in services:
        raise ManifestError("web service named in manifest does not exist in Compose")
    managed_yaml = None
    # Preview only. Do not publish the generated layer until the deployment
    # lifecycle and its recovery rules have been tested separately.
    if verify_wud and manifest["integrations"]["wud"]:
        managed_path = folder / OVERRIDE_FILENAME
        if managed_path.exists() or managed_path.is_symlink():
            raise ManifestError(WUD_REASON)
        source_documents = [compose_document] + _parse_source_overrides(
            _source_override_bytes(folder, compose_path))
        try:
            managed_yaml = render_wud_override(
                manifest, effective, source_overrides=source_documents,
                project_dir=project_dir)
        except ManifestError:
            return {
                "ready": False, "slug": manifest["app"]["slug"],
                "reason": WUD_REASON,
                "local": local, "compose": "FAIL",
            }
        try:
            managed_proc = subprocess.run(
                [*command[:-4], "-f", "-", *command[-4:]],
                cwd=folder, input=managed_yaml, capture_output=True, text=True,
                timeout=30, check=False,
            )
            applied = json.loads(managed_proc.stdout) if not managed_proc.returncode else None
            ok = (_wud_only_labels_changed(effective, applied) if project_dir is None
                  else _managed_layer_applied(effective, applied,
                                              yaml.safe_load(managed_yaml)))
            if managed_proc.returncode or not ok:
                return {
                    "ready": False, "slug": manifest["app"]["slug"],
                    "reason": WUD_REASON,
                    "local": local, "compose": "FAIL",
                }
        except (OSError, subprocess.TimeoutExpired, ValueError, TypeError):
            return {
                "ready": False, "slug": manifest["app"]["slug"],
                "reason": WUD_REASON,
                "local": local, "compose": "FAIL",
            }
    ports = check_ports(effective, docker_ps=docker_ports)
    if not ports["available_now"]:
        return {
            "ready": False, "slug": manifest["app"]["slug"],
            "reason": "Requested host ports conflict with Docker or host bindings",
            "local": local, "ports": ports, "compose": "NOT_RUN",
        }
    return {
        "ready": True, "slug": manifest["app"]["slug"],
        "reason": "Compose structure validated; deployment integrations not checked",
        "local": local, "ports": ports, "compose": "PASS",
        **({"_managed_wud_yaml": managed_yaml}
           if _capture_wud and managed_yaml is not None else {}),
    }
