"""Read-only, stable start-order planner for optional cross-project dependencies.

Docker Compose remains responsible for dependencies inside the same project.
Only explicitly declared dependencies between registered projects are handled.
"""
from __future__ import annotations

from collections.abc import Callable

from app_manifest import ManifestError, SLUG_RE


def _is_deployed(record: dict) -> bool:
    entry = record["entry"]
    return entry.get("deployment") == "deployed" or entry.get("always") is True


def plan_start(records: list[dict], selected: list[str], *,
               is_running: Callable[[str], bool] | None = None) -> dict:
    """Return a deterministic topological order, without starting services."""
    if not selected or len(set(selected)) != len(selected) or any(
            not isinstance(name, str) or not SLUG_RE.fullmatch(name)
            for name in selected):
        raise ManifestError("select distinct valid application identifiers")
    indexed = {record["entry"]["slug"]: record for record in records}
    selected_set = set(selected)
    blockers = []
    dependencies = {}
    for slug in selected:
        record = indexed.get(slug)
        if record is None or not _is_deployed(record):
            blockers.append(slug + ": application is not deployed")
            dependencies[slug] = []
            continue
        declared = record["manifest"].get("dependencies", [])
        dependencies[slug] = list(declared)
        for dep in declared:
            if dep not in indexed:
                blockers.append(slug + ": missing dependency " + dep)
            elif dep not in selected_set:
                other = indexed[dep]
                if not _is_deployed(other):
                    blockers.append(slug + ": dependency is not deployed: " + dep)
                elif is_running is None:
                    blockers.append(slug + ": dependency running state not checked: " + dep)
                else:
                    try:
                        if is_running(dep) is not True:
                            blockers.append(slug + ": dependency is not running: " + dep)
                    except Exception:
                        blockers.append(slug + ": dependency running state is unknown: " + dep)

    pending = set(selected)
    order = []
    while pending:
        eligible = [slug for slug in selected if slug in pending and
                    not any(dep in pending for dep in dependencies[slug])]
        if not eligible:
            raise ManifestError("cyclic cross-project application dependencies")
        for slug in eligible:
            order.append(slug)
            pending.remove(slug)
    return {
        "ready": not blockers,
        "order": order,
        "blockers": blockers,
        "execution_enabled": False,
        "intra_project_dependencies": "docker-compose",
        "read_only": True,
    }
