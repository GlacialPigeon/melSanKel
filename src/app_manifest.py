"""Universal user-app manifest schema. No application-specific installation rules.

This module is deliberately side-effect free. It validates only the information
melSanKel needs to connect a Compose project to the shared infrastructure.
"""
from __future__ import annotations

import re
from pathlib import PurePosixPath
from typing import Any

SCHEMA_VERSION = 1
SLUG_RE = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$")
DEFAULT_GROUP = "Applications"  # where Homepage shows an application, when nothing else was chosen
PLAIN_ICON = "mdi-web"
INTEGRATIONS = ("npm", "dns", "https", "homepage", "kuma", "notifications", "wud", "backup")
DEFAULT_INTEGRATIONS = {
    "npm": True, "dns": True, "https": True, "homepage": True,
    "kuma": True, "notifications": True, "wud": True, "backup": True,
}


class ManifestError(ValueError):
    """A manifest cannot be used safely or is internally inconsistent."""


# Why an application cannot be prepared, as the person reads it after `Whoami cannot be started: `.
WUD_REASON = "What's Up Docker cannot follow its images or labels. Add it again without update notices"
NETWORK_REASON = "the network settings of the service with the web page cannot be used"


def _mapping(value: Any, field: str) -> dict:
    if not isinstance(value, dict):
        raise ManifestError(f"{field} must be a mapping")
    return value


def _nonempty(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ManifestError(f"{field} must be a non-empty string")
    return value.strip()


def group_problem(value: str) -> str | None:
    """Why this cannot be the name of a group on Homepage; None when it can."""
    if len(value) > 40 or not value.isprintable():
        return "use at most 40 characters"
    return None


def description_problem(value: str) -> str | None:
    """Why this cannot stand below the name on Homepage; None when it can."""
    if len(value) > 80 or not value.isprintable():
        return "use at most 80 characters"
    return None


def icon_name(value: str) -> str:
    """The name of the file from what a person writes: the site shows `Uptime Kuma`, the file is `uptime-kuma`. A link to its page works too."""
    value = re.sub(r"^(?:https?://)?(?:www\.)?dashboardicons\.com/icons/", "", value.strip(), flags=re.I).strip("/")
    return re.sub(r"\s+", "-", value.lower())


def icon_problem(value: str) -> str | None:
    """Why this cannot be the name of an icon; None when it can. Whether the icon exists is not checked here."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,79}", value):
        return "write only its name, for example nextcloud"
    return None


def validate_manifest(document: Any) -> dict:
    """Return a normalized copy of a universal manifest.

    Does not inspect an application's internal configuration, touch files, or
    validate Docker Compose itself. Those checks belong to the import layer.
    """
    doc = _mapping(document, "manifest")
    allowed = {"schema_version", "app", "source", "web", "integrations", "dependencies", "backup"}
    if set(doc) - allowed:
        raise ManifestError("unknown manifest fields: " + ", ".join(sorted(set(doc) - allowed)))
    if type(doc.get("schema_version")) is not int or doc["schema_version"] != SCHEMA_VERSION:
        raise ManifestError("unsupported schema_version")

    app = _mapping(doc.get("app"), "app")
    if set(app) - {"name", "slug", "group", "icon", "description"}:
        raise ManifestError("unknown app fields")
    name = _nonempty(app.get("name"), "app.name")
    slug = _nonempty(app.get("slug"), "app.slug")
    if app["slug"] != slug:
        raise ManifestError("app.slug must not contain surrounding whitespace")
    if not SLUG_RE.fullmatch(slug):
        raise ManifestError("app.slug must be lowercase letters, numbers and single hyphens")
    group = _nonempty(app.get("group", DEFAULT_GROUP), "app.group")
    icon = icon_name(_nonempty(app.get("icon", PLAIN_ICON), "app.icon"))
    if group_problem(group):
        raise ManifestError("app.group: " + group_problem(group))
    if icon_problem(icon):
        raise ManifestError("app.icon: " + icon_problem(icon))
    description = app.get("description", "")
    if not isinstance(description, str):
        raise ManifestError("app.description must be a text")
    description = description.strip()
    if description_problem(description):
        raise ManifestError("app.description: " + description_problem(description))

    source = _mapping(doc.get("source"), "source")
    if set(source) != {"type", "file"} or source["type"] != "compose":
        raise ManifestError("source requires type: compose and a relative file")
    filename = _nonempty(source["file"], "source.file")
    path = PurePosixPath(filename)
    if path.is_absolute() or ".." in path.parts or "\\" in filename or filename.startswith(".") or path.suffix not in (".yaml", ".yml"):
        raise ManifestError("source.file must be a safe relative YAML path")

    web = _mapping(doc.get("web", {"enabled": False}), "web")
    if not isinstance(web.get("enabled"), bool):
        raise ManifestError("web.enabled must be a boolean")
    enabled = web["enabled"]
    if enabled:
        if set(web) != {"enabled", "service", "port", "subdomain"}:
            raise ManifestError("web requires enabled, service, port and subdomain")
        service = _nonempty(web["service"], "web.service")
        subdomain = _nonempty(web["subdomain"], "web.subdomain")
        if not SLUG_RE.fullmatch(subdomain):
            raise ManifestError("web.subdomain must be a DNS-safe single label")
        if not isinstance(service, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]*", service):
            raise ManifestError("invalid web.service")
        port = web["port"]
        if type(port) is not int or not 1 <= port <= 65535:
            raise ManifestError("web.port must be an integer between 1 and 65535")
        normalized_web = {"enabled": True, "service": service, "port": port, "subdomain": subdomain}
    else:
        if set(web) != {"enabled"}:
            raise ManifestError("disabled web must contain only enabled: false")
        normalized_web = {"enabled": False}

    integrations = _mapping(doc.get("integrations", {}), "integrations")
    if set(integrations) - set(INTEGRATIONS):
        raise ManifestError("unknown integrations")
    merged = {**DEFAULT_INTEGRATIONS, **integrations}
    for key, value in merged.items():
        if type(value) is not bool:
            raise ManifestError(f"integrations.{key} must be boolean")
    if not enabled:
        if integrations.get("npm") or integrations.get("dns") or integrations.get("https") or integrations.get("homepage"):
            raise ManifestError("web integrations require an enabled web interface")
        for key in ("npm", "dns", "https", "homepage"):
            merged[key] = False
    else:
        if merged["https"] and not (merged["npm"] and merged["dns"]):
            raise ManifestError("automatic HTTPS requires NPM and DNS")
        if merged["homepage"] and not merged["https"]:
            raise ManifestError("Homepage requires an HTTPS address")

    dependencies = doc.get("dependencies")
    if dependencies is not None:
        if not isinstance(dependencies, list) or len(dependencies) > 64:
            raise ManifestError("dependencies must be a list of at most 64 app identifiers")
        if any(not isinstance(item, str) or not SLUG_RE.fullmatch(item) or
               item == slug for item in dependencies):
            raise ManifestError("dependencies must contain valid other app identifiers")
        if len(set(dependencies)) != len(dependencies):
            raise ManifestError("dependencies must not contain duplicate apps")

    result = {
        "schema_version": SCHEMA_VERSION,
        "app": {"name": name, "slug": slug, "group": group, "icon": icon, "description": description},
        "source": {"type": "compose", "file": filename},
        "web": normalized_web,
        "integrations": merged,
    }
    # Preserve backward compatibility with existing saved manifests that
    # predate declared inter-project dependencies.
    if dependencies is not None:
        result["dependencies"] = list(dependencies)
    if "backup" in doc:
        import backup_selection
        try:
            section = backup_selection.validate_section(doc["backup"])
        except backup_selection.SelectionError as error:
            raise ManifestError(str(error)) from None
        if section["exclude"]:
            if not merged["backup"]:
                raise ManifestError("backup.exclude needs the application to be in the backup")
            result["backup"] = section
    return result


def registry_entry(manifest: dict, domain: str) -> dict:
    """Build fields compatible with the existing _lab/apps.json readers.

    Registration and persistence are intentionally handled by a later stage.
    """
    m = validate_manifest(manifest)
    web = m["web"]
    if web["enabled"]:
        suffix = _nonempty(domain, "domain").strip(".")
        if not re.fullmatch(r"[a-zA-Z0-9.-]+", suffix):
            raise ManifestError("invalid domain")
        hostname = f'{web["subdomain"]}.{suffix}'
        url = f"https://{hostname}"
    else:
        hostname = ""
        url = ""
    return {
        "slug": m["app"]["slug"], "name": m["app"]["name"],
        "group": m["app"]["group"], "icon": m["app"]["icon"], "description": m["app"]["description"],
        "hostname": hostname,
        "url": url, "port": None, "internal_port": web.get("port"),
        "hostnet": False, "path": "/", "scheme": "http",
        "always": False, "main": web.get("service", ""),
        "deployment": "saved", "integrations": dict(m["integrations"]),
        "backup_exclude": list(m.get("backup", {}).get("exclude", [])),
        "routes": [], "needs_hardware": False, "source": "",
        "notes": [], "login": "",
    }
