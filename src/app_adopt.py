"""Take an application folder that melSanKel prepared before back into the registry: `mlsk app adopt`.

This is what the person does after `mlsk uninstall` (the folders stay, the registry does not, D15) or after
restoring only a folder. The folder holds everything needed: `manifest.json`, `compose.yaml`, its own files.
Adopting writes the registry entry and sets the state `prepared`; it never starts Docker and never changes the
folder. `mlsk app deploy SLUG` starts it afterwards, with the same checks as for every application.
"""
from __future__ import annotations

import json
from pathlib import Path

import app_registry
import history
from app_import import deployment_preflight
from app_manifest import ManifestError, validate_manifest
from compose_files import SOURCE_OVERRIDES
from app_generate_wud import OVERRIDE_FILENAME


def _folder(root: Path, target: str) -> Path:
    """The folder named by a slug or by a path; it has to be a direct sub-folder of the data folder."""
    root = Path(root).resolve()
    if not isinstance(target, str) or not target.strip():
        raise ManifestError("name the application folder or its identifier")
    path = Path(target).expanduser()
    folder = path if (path.is_absolute() or "/" in target) else root / target
    if folder.is_symlink():
        raise ManifestError("the application folder must not be a link")
    folder = folder.resolve()
    if folder.parent != root:
        raise ManifestError(f"the folder must be directly inside the data folder ({root}). Move it there first.")
    if not folder.is_dir():
        raise ManifestError(f"this application folder was not found: {folder}")
    return folder


def _manifest(folder: Path) -> dict:
    path = folder / "manifest.json"
    if path.is_symlink() or not path.is_file():
        raise ManifestError("the folder has no manifest.json, so melSanKel cannot tell what this application is")
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ManifestError("manifest.json cannot be read") from None
    return validate_manifest(document)


def _review_notice(folder: Path, findings: list[str]) -> str | None:
    """A note when the findings of the dependency check were not accepted for exactly this Compose file."""
    if not findings:
        return None
    try:
        record = json.loads((folder / "dependencies.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        record = {}
    if isinstance(record, dict) and record.get("accepted_findings") == findings:
        return None
    return ("The dependency check has findings that were not accepted for this folder, so deploy will stop. "
            "Remove it and add it again with the wizard, or list them in accept_findings (sudo mlsk app apply).")


def adopt(root: Path, target: str, domain: str, *, preflight=deployment_preflight) -> dict:
    """Register the folder as a prepared application. Returns {slug, state, notices}. The caller holds the operation lock."""
    root = Path(root)
    folder = _folder(root, target)
    manifest = _manifest(folder)
    slug = manifest["app"]["slug"]
    if folder.name != slug:
        raise ManifestError(f"the folder is called {folder.name}, but its manifest says {slug}. "
                            "Rename the folder to the identifier and try again.")
    compose = folder / "compose.yaml"
    if compose.is_symlink() or not compose.is_file():
        raise ManifestError("the folder has no compose.yaml")
    if any((folder / name).is_symlink() for name in (*SOURCE_OVERRIDES, ".env")):
        raise ManifestError("the folder holds a link where a file is expected")
    if any(item["entry"]["slug"] == slug for item in app_registry.read_user_apps(root)):
        raise ManifestError(f"{slug} is registered already. Nothing was changed.")
    checked = preflight(compose)
    if checked["blockers"]:
        raise ManifestError("the folder is not complete: " + "; ".join(checked["blockers"]))
    notices = []
    review = _review_notice(folder, checked["findings"])
    if review:
        notices.append(review)
    if manifest["integrations"]["wud"] and not (folder / OVERRIDE_FILENAME).is_file():
        notices.append("The update layer for What's Up Docker is missing, so deploy will stop. "
                       "Add the application again with the wizard to get it.")
    app_registry.register(root, manifest, domain)
    try:
        app_registry.set_deployment(root, slug, "prepared")
    except Exception:
        # Never leave a half-adopted entry: a saved draft without a draft folder is not usable.
        app_registry.unregister(root, slug)
        raise
    history.add("app.added", root=root, id=slug, name=app_registry.names(root).get(slug, slug))
    return {"slug": slug, "state": "prepared", "notices": notices}
