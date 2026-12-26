"""Safe preparation of a user Docker Compose application.

Preparation is intentionally offline: no Docker calls, image pulls, network,
registration, DNS or proxy changes. The source is never modified. The prepared
manifest and Compose copy are staged outside the running stack directory.
"""
from __future__ import annotations

import json
import os
import shutil
import stat
import tempfile
from pathlib import Path

import yaml

import app_risk
from app_manifest import ManifestError, validate_manifest
from compose_files import SOURCE_OVERRIDES

MAX_COMPOSE_BYTES = 2 * 1024 * 1024


def _source_override_bytes(folder: Path, selected_source: Path) -> dict[str, bytes]:
    """Read only supported neighbouring Compose layers; never follow symlinks."""
    overrides = {}
    for name in SOURCE_OVERRIDES:
        if name == selected_source.name:
            continue
        path = folder / name
        if path.is_symlink():
            raise ManifestError("the Compose file must be an ordinary file, not a link")
        if not path.exists():
            continue
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as stream:
                if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                    raise ManifestError("the Compose file must be an ordinary file, not a link")
                data = stream.read(MAX_COMPOSE_BYTES + 1)
        except OSError as exc:
            raise ManifestError("the Compose file must be an ordinary file, not a link") from exc
        if len(data) > MAX_COMPOSE_BYTES:
            raise ManifestError("the Compose file is larger than 2 MiB")
        overrides[name] = data
    return overrides


def _parse_source_overrides(contents: dict[str, bytes]) -> list[dict]:
    """Validate source override YAML without requiring each service to declare an image."""
    documents = []
    for data in contents.values():
        try:
            document = yaml.safe_load(data.decode("utf-8"))
        except (UnicodeError, yaml.YAMLError) as exc:
            raise ManifestError("the Compose file is not valid YAML") from exc
        if not isinstance(document, dict):
            raise ManifestError("the services in the Compose file are not written correctly")
        services = document.get("services", {})
        if not isinstance(services, dict) or any(
                not isinstance(name, str) or not isinstance(service, dict)
                for name, service in services.items()):
            raise ManifestError("the services in the Compose file are not written correctly")
        documents.append(document)
    return documents


def inspect_compose(source: Path) -> dict:
    source = Path(source)
    if source.is_symlink() or not source.is_file():
        raise ManifestError("the Compose file must be an ordinary file, not a link")
    if source.stat().st_size > MAX_COMPOSE_BYTES:
        raise ManifestError("the Compose file is larger than 2 MiB")
    if source.suffix not in (".yaml", ".yml"):
        raise ManifestError("the name of the Compose file must end in .yaml or .yml")
    try:
        value = yaml.safe_load(source.read_text(encoding="utf-8"))
    except (UnicodeError, yaml.YAMLError) as exc:
        raise ManifestError("the Compose file is not valid YAML") from exc
    if not isinstance(value, dict) or not isinstance(value.get("services"), dict) or not value["services"]:
        raise ManifestError("the Compose file has no services")
    # This is intentionally a structural check, not per-app validation.
    for name, service in value["services"].items():
        if not isinstance(name, str) or not isinstance(service, dict):
            raise ManifestError("the services in the Compose file are not written correctly")
        if not (service.get("image") or service.get("build")):
            raise ManifestError(f"the service {name} has no image")
    return value



def dependency_report(compose: dict) -> list[str]:
    """Identify features that require preserving the original Compose project context.

    This is a generic, conservative inventory, not an application validator.
    """
    findings = []
    if compose.get("include"):
        findings.append("Compose includes other files")
    for section in ("configs", "secrets"):
        if compose.get(section):
            findings.append("Compose declares " + section)
    for name, service in compose.get("services", {}).items():
        for key in ("build", "env_file", "extends", "volumes", "configs", "secrets", "develop"):
            if service.get(key):
                findings.append(name + ": uses " + key)
        if isinstance(service.get("environment"), dict):
            if any(isinstance(value, str) and "${" in value for value in service["environment"].values()):
                findings.append(name + ": uses environment interpolation")
    # Settings that give an application more power over this device (app_risk).
    findings.extend(app_risk.findings(compose))
    return findings


def deployment_preflight(source: Path) -> dict:
    """Check generic local Compose dependencies without interpreting app internals.

    Does not promise the application will start. A Compose validation by Docker
    is still required before any deployment.
    """
    source = Path(source)
    document = inspect_compose(source)
    project_dir = source.resolve().parent
    documents = [document] + _parse_source_overrides(
        _source_override_bytes(project_dir, source))
    findings = list(dict.fromkeys(
        finding for item in documents for finding in dependency_report(item)))
    blockers = []

    def check_file(label: str, value: object) -> None:
        if not isinstance(value, str) or not value.strip():
            blockers.append(label + ": invalid path")
            return
        path = Path(value)
        if path.is_absolute():
            # Absolute paths may be system-specific or sensitive; never copy them.
            findings.append(label + ": absolute path requires explicit review")
            return
        candidate = project_dir / path
        if ".." in path.parts or candidate.is_symlink():
            blockers.append(label + ": unsafe relative path")
        elif not candidate.exists():
            blockers.append(label + ": missing file " + value)

    for current in documents:
      for name, service in current.get("services", {}).items():
        env_files = service.get("env_file", [])
        if isinstance(env_files, (str, dict)):
            env_files = [env_files]
        if not isinstance(env_files, list):
            blockers.append(name + ": invalid env_file")
        else:
            for item in env_files:
                if isinstance(item, dict):
                    path = item.get("path")
                    if item.get("required", True) is False:
                        continue
                else:
                    path = item
                check_file(name + " env_file", path)

        build = service.get("build")
        if build:
            context = build if isinstance(build, str) else build.get("context", ".") if isinstance(build, dict) else None
            if not isinstance(context, str):
                blockers.append(name + ": invalid build context")
            elif "${" in context:
                findings.append(name + ": dynamic build context requires explicit review")
            else:
                path = Path(context)
                if path.is_absolute():
                    findings.append(name + ": absolute build context requires review")
                elif ".." in path.parts or (project_dir / path).is_symlink():
                    blockers.append(name + ": unsafe build context")
                elif not (project_dir / path).is_dir():
                    blockers.append(name + ": missing build context")

    return {
        "ready_for_deployment": not blockers and not findings,
        "requires_review": bool(findings),
        "findings": list(dict.fromkeys(findings)),
        "blockers": list(dict.fromkeys(blockers)),
        "docker_compose_validation": "NOT_RUN",
    }


def _copy_folder(source: Path, temp: Path) -> None:
    """Copy the person's own files and `.env` next to the Compose file, with the same relative paths."""
    from app_tree import extra_files, reserved_in
    folder = source.parent
    clash = reserved_in(folder, source.name)
    if clash:
        raise ManifestError("the folder already uses a name that melSanKel needs: " + ", ".join(clash)
                            + ". Rename it and try again.")
    names = extra_files(folder, also_skip=(source.name,))
    env = folder / ".env"
    if env.is_symlink() or (env.exists() and not env.is_file()):
        raise ManifestError("the .env file must be a regular file")
    if env.exists():
        names.append(".env")
    for name in names:
        target = temp / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(folder / name, target)
        target.chmod(0o600 if name == ".env" else (folder / name).stat().st_mode & 0o777)


def prepare(source: Path, destination: Path, name: str, slug: str,
            service: str | None = None, port: int | None = None,
            subdomain: str | None = None, *, include_folder: bool = False,
            accept_review: bool = False, integrations: dict | None = None,
            backup_exclude: list | None = None, homepage: dict | None = None) -> dict:
    """Prepare a self-contained staging directory without touching active apps.

    With `include_folder` the whole folder of the Compose file (its `.env` and the files it refers to) is copied.
    With `accept_review` the person has seen the findings of the dependency check and agreed to them; the
    agreement holds only for exactly those findings. `homepage` is its `group` and `icon` there.
    """
    compose = inspect_compose(source)
    source_path = Path(source)
    source_overrides = _source_override_bytes(source_path.parent, source_path)
    override_documents = _parse_source_overrides(source_overrides)
    dependencies = list(dict.fromkeys(
        finding for item in [compose, *override_documents]
        for finding in dependency_report(item)))
    if (service is None) != (port is None):
        raise ManifestError("service and port must be supplied together for a web app")
    if service is not None and service not in compose["services"]:
        raise ManifestError("the service with the web page is not in the Compose file")
    web = {"enabled": False} if service is None else {
        "enabled": True, "service": service, "port": port, "subdomain": subdomain or slug,
    }
    document = {
        "schema_version": 1,
        "app": {"name": name, "slug": slug, **(homepage or {})},
        "source": {"type": "compose", "file": "compose.yaml"},
        "web": web,
    }
    if integrations:
        document["integrations"] = integrations
    if backup_exclude:
        document["backup"] = {"exclude": list(backup_exclude)}
    manifest = validate_manifest(document)
    destination = Path(destination)
    if destination.is_symlink() or destination.exists():
        raise ManifestError("staging destination already exists")
    if not destination.parent.is_dir() or destination.parent.is_symlink():
        raise ManifestError("staging parent directory must already exist and be safe")
    # Preserve supported neighbouring overrides; external dependencies remain out of scope.
    source = Path(source).resolve()
    if source.parent == destination.parent.resolve():
        raise ManifestError("save the configuration outside the source directory")
    temp = Path(tempfile.mkdtemp(prefix=".mlsk-app-", dir=destination.parent))
    try:
        if include_folder:
            _copy_folder(source, temp)
        shutil.copyfile(source, temp / "compose.yaml")
        for filename, contents in source_overrides.items():
            (temp / filename).write_bytes(contents)
        (temp / "manifest.json").write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        (temp / "README.txt").write_text(
            "Preparation only. Containers are not deployed; no integration is configured.\n"
            "Relative bind mounts, env_file, build contexts, includes and secrets may refer\n"
            "to files outside this staging directory. Review those dependencies before\n"
            "deployment. Never deploy this folder without a complete dependency check.\n",
            encoding="utf-8")
        record = {"requires_review": bool(dependencies), "findings": dependencies}
        if accept_review:
            # Judged on the folder as it will be installed: the same check that decides readiness later.
            checked = deployment_preflight(temp / "compose.yaml")
            if checked["blockers"]:
                raise ManifestError("the folder is not complete: " + "; ".join(checked["blockers"]))
            record["accepted_findings"] = checked["findings"]
        (temp / "dependencies.json").write_text(
            json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(temp, destination)
        return manifest
    finally:
        if temp.exists():
            shutil.rmtree(temp)
