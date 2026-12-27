"""Persistent user-app drafts, isolated from active Docker projects.

One saved draft has a canonical staging folder. The caller holds the global
maintenance lock; this module never starts Docker or changes integrations.
"""
from __future__ import annotations

import shutil
import json
import uuid
from pathlib import Path

import history

from app_import import prepare as prepare_compose
from app_image import prepare_image
from app_install import _promote_no_replace, staged_files, _digest
from app_manifest import ManifestError, SLUG_RE, validate_manifest
from app_registry import read_user_apps, register, update_saved, _atomic_json, _read_list


def draft_directory(root: Path, slug: str) -> Path:
    if not isinstance(slug, str) or not SLUG_RE.fullmatch(slug):
        raise ManifestError("invalid draft slug")
    return Path(root) / "_lab" / "app-drafts" / slug


def _create(root: Path, slug: str, domain: str, builder) -> dict:
    root = Path(root)
    if root.is_symlink() or not root.is_dir():
        raise ManifestError("data folder is missing or unsafe")
    base = root / "_lab"
    if base.is_symlink():
        raise ManifestError("registry directory must not be a symlink")
    drafts = base / "app-drafts"
    if drafts.is_symlink():
        raise ManifestError("draft directory must not be a symlink")
    drafts.mkdir(parents=True, exist_ok=True)
    destination = draft_directory(root, slug)
    if destination.exists() or destination.is_symlink():
        raise ManifestError("you have an application with this short name already")
    if any(record["entry"]["slug"] == slug for record in read_user_apps(root)):
        raise ManifestError("you have an application with this short name already")
    temporary = drafts / (".pending-" + uuid.uuid4().hex)
    published = False
    checksums = {}
    try:
        manifest = builder(temporary)
        if manifest["app"]["slug"] != slug:
            raise ManifestError("draft identity mismatch")
        checksums = {name: _digest(temporary / name) for name in staged_files(temporary)}
        _promote_no_replace(temporary, destination)
        published = True
        result = register(root, manifest, domain)
        history.add("app.added", root=root, id=slug, name=manifest["app"]["name"])
        return {"slug": slug, "path": str(destination),
                "deployment": result["deployment"], "docker_started": False}
    except Exception:
        # If registration may have written the authoritative user record,
        # retain the draft for safe reconciliation instead of removing data.
        persisted = None
        try:
            persisted = read_user_apps(root)
        except (OSError, ValueError):
            pass
        if (persisted is not None and
                not any(record["entry"]["slug"] == slug for record in persisted)
                and published and destination.is_dir()
                and not destination.is_symlink()):
            # Remove only a draft that is exactly what this attempt wrote, file for file.
            try:
                names = set(staged_files(destination))
                unchanged = names == set(checksums) and all(
                    not (destination / name).is_symlink() and
                    _digest(destination / name) == checksums[name] for name in names)
            except (OSError, ManifestError):
                unchanged = False
            if unchanged:
                shutil.rmtree(destination)
        raise
    finally:
        if temporary.is_dir() and not temporary.is_symlink():
            shutil.rmtree(temporary)


def create_image(root: Path, image: str, name: str, slug: str, domain: str,
                 *, port: int | None = None, subdomain: str | None = None,
                 data_path: str | None = None, env: dict | None = None,
                 integrations: dict | None = None, backup_exclude: list | None = None,
                 homepage: dict | None = None) -> dict:
    return _create(root, slug, domain, lambda target: prepare_image(
        image, target, name, slug, port=port, subdomain=subdomain,
        data_path=data_path, env=env, integrations=integrations, backup_exclude=backup_exclude, homepage=homepage))


def create_compose(root: Path, source: Path, name: str, slug: str,
                   domain: str, *, service: str | None = None,
                   port: int | None = None,
                   subdomain: str | None = None,
                   include_folder: bool = False, accept_review: bool = False,
                   integrations: dict | None = None, backup_exclude: list | None = None,
                   homepage: dict | None = None) -> dict:
    return _create(root, slug, domain, lambda target: prepare_compose(
        source, target, name, slug, service=service, port=port,
        subdomain=subdomain, include_folder=include_folder,
        accept_review=accept_review, integrations=integrations, backup_exclude=backup_exclude, homepage=homepage))


def update_manifest(root: Path, slug: str, manifest: dict, domain: str) -> dict:
    """Edit one canonical saved draft and both registry views transactionally.

    Caller holds the global operation lock. On an interrupted partial edit,
    preparation is blocked by the surviving app transaction until reconciled.
    """
    from app_transaction import (begin, mark, finish, incomplete, STEPS,
                                 mark_rolled_back, require_recovery)
    root = Path(root)
    stage = draft_directory(root, slug)
    path = stage / "manifest.json"
    if stage.is_symlink() or not stage.is_dir() or path.is_symlink() or not path.is_file():
        raise ManifestError("canonical saved draft is missing or unsafe")
    saved = [item for item in read_user_apps(root)
             if item["entry"]["slug"] == slug]
    if len(saved) != 1 or saved[0]["entry"].get("deployment", "saved") != "saved":
        raise ManifestError("only a saved draft can be edited")
    previous = saved[0]["manifest"]
    if validate_manifest(json.loads(path.read_text(encoding="utf-8"))) != previous:
        raise ManifestError("staged manifest differs from authoritative saved draft")
    updated = validate_manifest(manifest)
    if updated["app"]["slug"] != slug:
        raise ManifestError("draft slug cannot be changed")
    if incomplete(root, slug):
        raise ManifestError("unfinished draft transaction requires recovery")
    if updated == previous:
        return dict(saved[0]["entry"])
    begin(root, slug)
    try:
        mark(root, slug, "project", "running")
        result = update_saved(root, slug, updated, domain)
        _atomic_json(path, updated)
        _verify_edit(root, slug, updated)
        mark(root, slug, "project", "done")
        for step in STEPS:
            if step != "project":
                mark(root, slug, step, "skipped")
        finish(root, slug)
        return result
    except Exception:
        try:
            update_saved(root, slug, previous, domain)
            _atomic_json(path, previous)
            _verify_edit(root, slug, previous)
            mark_rolled_back(root, slug)
        except Exception:
            try:
                require_recovery(root, slug)
            except Exception:
                pass
        raise


def _verify_edit(root: Path, slug: str, expected: dict) -> None:
    stage = draft_directory(root, slug) / "manifest.json"
    if (stage.is_symlink() or
            validate_manifest(json.loads(stage.read_text(encoding="utf-8"))) != expected):
        raise ManifestError("staged draft verification failed")
    registered = next((item for item in read_user_apps(root)
                       if item["entry"]["slug"] == slug), None)
    if registered is None or registered["manifest"] != expected:
        raise ManifestError("persistent draft verification failed")
    combined = _read_list(root / "_lab" / "apps.json")
    indexed = next((item for item in combined if item["slug"] == slug), None)
    if indexed != registered["entry"]:
        raise ManifestError("combined draft view verification failed")
