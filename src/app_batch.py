"""Read-only shared preflight for sequential, independent app deployments.

This module never writes project files or starts Docker. A successful report
is NOT permission to deploy until shared integrations and per-app rollback have
their own verified preflight and transaction support.
"""
from __future__ import annotations

import json
from pathlib import Path

from app_deploy import check_staged
from app_install import staged_files
from app_manifest import ManifestError, validate_manifest
from app_registry import read_user_apps
from app_ports import _overlap


def check_batch(stacks: Path, stages: list[Path], *, check=check_staged) -> dict:
    """Preflight all apps before starting; successful deployments stay committed."""
    stacks = Path(stacks)
    if not stages:
        raise ManifestError("choose at least one staged application")
    saved = {record["entry"]["slug"]: record for record in read_user_apps(stacks)}
    found = set()
    results = []
    hosts = {}
    published = []
    batch_conflicts = []
    for raw_stage in stages:
        stage = Path(raw_stage)
        manifest_path = stage / "manifest.json"
        if (not stage.is_dir() or stage.is_symlink() or
                manifest_path.is_symlink() or not manifest_path.is_file()):
            raise ManifestError("application folder or manifest is missing or unsafe")
        for name in ("compose.yaml", "dependencies.json", "README.txt"):
            artifact = stage / name
            if artifact.is_symlink() or not artifact.is_file():
                raise ManifestError("required staged file is missing or unsafe: " + name)
        manifest = validate_manifest(json.loads(manifest_path.read_text(encoding="utf-8")))
        slug = manifest["app"]["slug"]
        if slug in found:
            raise ManifestError("duplicate app in deployment batch: " + slug)
        found.add(slug)
        record = saved.get(slug)
        if record is None or record["manifest"] != manifest:
            raise ManifestError("application folder does not match saved app: " + slug)
        if record["entry"].get("deployment", "saved") != "saved":
            raise ManifestError("app is not a saved draft: " + slug)
        destination = stacks / slug
        if destination.exists() or destination.is_symlink():
            raise ManifestError("project destination already exists: " + slug)
        host = record["entry"].get("hostname")
        if host:
            if host in hosts:
                raise ManifestError("duplicate hostname in deployment batch")
            hosts[host] = slug
        from app_transaction import incomplete
        if incomplete(stacks, slug):
            raise ManifestError("unfinished transaction: " + slug)
        # Reject staged file mutation even if a validator returns success.
        watched = staged_files(stage)
        import hashlib
        if any((stage / name).is_symlink() or not (stage / name).is_file()
               for name in watched):
            raise ManifestError("unsafe staged file in batch: " + slug)
        before = {name: hashlib.sha256((stage / name).read_bytes()).digest()
                  for name in watched}
        result = check(stage)
        if (staged_files(stage) != watched or
                any((stage / name).is_symlink() or not (stage / name).is_file() or
                    hashlib.sha256((stage / name).read_bytes()).digest() != before[name]
                    for name in watched)):
            raise ManifestError("staged files changed during batch preflight: " + slug)
        if (manifest_path.is_symlink() or
                validate_manifest(json.loads(manifest_path.read_text(encoding="utf-8"))) != manifest):
            raise ManifestError("staged manifest changed during batch preflight: " + slug)
        if result.get("slug") != slug:
            raise ManifestError("preflight returned wrong app identifier")
        # A missing port inventory cannot prove that a batch is conflict-free.
        port_report = result.get("ports")
        if result.get("ready") is True and (
                not isinstance(port_report, dict) or
                not isinstance(port_report.get("ports"), list) or
                port_report.get("available_now") is not True):
            result = {**result, "ready": False,
                      "reason": "host port inventory is incomplete or unverified"}
            port_report = {"ports": []}
        # Failed individual checks may return no inventory or an error value.
        # Never attempt to iterate an unverified, non-mapping structure.
        bindings = port_report.get("ports") if isinstance(port_report, dict) else None
        if not isinstance(bindings, list):
            bindings = []
        for binding in bindings:
            if not isinstance(binding, dict) or not all(
                    key in binding for key in ("host", "port", "protocol")):
                raise ManifestError("invalid published-port inventory: " + slug)
            for other in published:
                if (binding["port"] == other["port"] and
                        binding["protocol"] == other["protocol"] and
                        _overlap(binding["host"], other["host"])):
                    batch_conflicts.append({"first_app": other["app"],
                                            "second_app": slug,
                                            "port": binding["port"],
                                            "protocol": binding["protocol"]})
            published.append({**binding, "app": slug})
        results.append(result)
    blockers = [{"slug": item["slug"], "reason": item.get("reason", "preflight failed")}
                for item in results if item.get("ready") is not True]
    return {"ready": not blockers and not batch_conflicts,
            "applications": results, "count": len(results),
            "order": [item["slug"] for item in results],
            "batch_port_conflicts": batch_conflicts,
            "blockers": blockers,
            "scope": "compose-only",
            "execution_mode": "sequential",
            "rollback_scope": "failed-app-only",
            "successful_apps_remain_deployed": True,
            "integrations_verified": False,
            "execution_enabled": False}


def check_batch_infrastructure(stacks: Path, stages: list[Path], *,
                               check=check_staged, probes=None,
                               probe_factory=None, probe_factory_with_stage=None) -> dict:
    """Compose and integration preflight for every selected app, fail closed.

    Probes must be provided by reviewed read-only integration adapters.
    This function never grants deployment execution rights: resource ownership
    and transactional rollback still need validation by the deploy coordinator.
    """
    from app_integration_preflight import check_integrations
    report = check_batch(stacks, stages, check=check)
    saved = {record["entry"]["slug"]: record for record in read_user_apps(stacks)}
    checked = {}
    blockers = list(report["blockers"])
    # check_batch validates staged manifests in selection order. Preserve the
    # exact stage path for probes that must inspect its Compose file.
    stage_by_slug = dict(zip(report["order"], stages))
    for slug in report["order"]:
        manifest = saved[slug]["manifest"]
        app_probes = probes
        if probe_factory_with_stage is not None or probe_factory is not None:
            try:
                app_probes = (probe_factory_with_stage(manifest, stage_by_slug[slug])
                              if probe_factory_with_stage is not None
                              else probe_factory(manifest))
            except Exception:
                # Preserve fail-closed results without exposing connection details.
                app_probes = {name: (lambda: False)
                              for name in ("npm", "dns", "https", "homepage",
                                           "kuma", "notifications", "wud")}
        result = check_integrations(manifest, app_probes)
        checked[slug] = result
        blockers.extend({"slug": slug, "reason": reason}
                        for reason in result["blockers"])
    return {**report,
            "ready": report["ready"] and not blockers,
            "blockers": blockers,
            "integration_checks": checked,
            "integrations_verified": not blockers,
            "execution_enabled": False}
