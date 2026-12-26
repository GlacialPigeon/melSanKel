"""Offline staged Compose generation from an explicit Docker image reference.

No Docker pull, network request, container creation or source modification.
For complex images, settings, secrets and data volumes must be configured and
reviewed separately before deployment.
"""
from __future__ import annotations

import re
import tempfile
from pathlib import Path

import yaml

from app_import import prepare
from app_manifest import ManifestError, SLUG_RE

_IMAGE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_./:-]*(?:@sha256:[a-f0-9]{64})?$")


def validate_image_ref(value: str) -> str:
    if (not isinstance(value, str) or len(value) > 255 or
            not _IMAGE.fullmatch(value) or "//" in value or
            any(part in ("", ".", "..") for part in value.split("/"))):
        raise ManifestError("this is not the name of a Docker image")
    has_digest = "@sha256:" in value
    last_segment = value.split("/")[-1]
    if not has_digest and ":" not in last_segment:
        raise ManifestError("the version is missing")
    if not has_digest and last_segment.rsplit(":", 1)[-1].lower() == "latest":
        raise ManifestError("latest is not a version, choose a number")
    return value


def _valid_env(values: dict) -> dict:
    for key, value in values.items():
        if (not isinstance(key, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key)
                or not isinstance(value, str) or "\n" in value or "\r" in value or "\x00" in value):
            raise ManifestError("invalid environment variable: " + str(key))
    return values


def prepare_image(image: str, destination: Path, name: str, slug: str,
                  *, port: int | None = None, subdomain: str | None = None,
                  data_path: str | None = None, env: dict | None = None,
                  integrations: dict | None = None, backup_exclude: list | None = None,
                  homepage: dict | None = None) -> dict:
    """`data_path` is a path inside the container that keeps its data in ./data; `env` goes to a private .env."""
    image = validate_image_ref(image)
    if not isinstance(slug, str) or not SLUG_RE.fullmatch(slug):
        raise ManifestError("invalid app slug")
    if port is not None and (type(port) is not int or not 1 <= port <= 65535):
        raise ManifestError("invalid internal service port")
    services = {
        "app": {
            "image": image,
            "restart": "unless-stopped",
        }
    }
    # Never publish ports on the LAN/WAN automatically. The managed layer joins
    # the web service to the lab network when the application is prepared.
    if data_path:
        if (not isinstance(data_path, str) or not data_path.startswith("/") or ".." in data_path.split("/")
                or ":" in data_path or len(data_path) > 255 or re.search(r"\s", data_path)):
            raise ManifestError("the data path must be an absolute path inside the container, for example /data")
        services["app"]["volumes"] = ["./data:" + data_path]
    env = _valid_env(env or {})
    if env:
        services["app"]["env_file"] = [".env"]
    compose = {"services": services}
    with tempfile.TemporaryDirectory(prefix="mlsk-image-stage-") as temp:
        source = Path(temp) / "compose.yaml"
        source.write_text(yaml.safe_dump(compose, sort_keys=False),
                          encoding="utf-8")
        if env:
            private = Path(temp) / ".env"
            private.write_text("".join(key + "=" + value + "\n" for key, value in env.items()), encoding="utf-8")
            private.chmod(0o600)
        # What melSanKel wrote itself needs no review; the person only chose the image, a data path and variables.
        return prepare(source, destination, name, slug,
                       service="app" if port is not None else None,
                       port=port, subdomain=subdomain, include_folder=True, accept_review=True,
                       integrations=integrations, backup_exclude=backup_exclude, homepage=homepage)
