"""Apps that were backed up without some of their folders (4.5).

An app can leave folders out of the backup (`backup: exclude:` in melsankel.yaml). After a restore such an app has
its compose project and the data that was copied, but not the left-out folders, so starting it could make it
create empty ones and look healthy. It is put back to `prepared` and not started; the person is told which
folders are missing. When the data is back in place, `mlsk app deploy SLUG` starts it.
"""
from __future__ import annotations

from pathlib import Path

import app_registry
import backup_selection


def find(manifest: dict) -> dict[str, list[str]]:
    """{slug: [path, ...]} of user apps whose backup left something out. Core services are always complete, and the folders of the big
    ones are not in the archive but beside it (backup_changes.py)."""
    found: dict[str, list[str]] = {}
    beside = manifest.get('inventory', {}).get('changes') or []
    for item in manifest.get('inventory', {}).get('roots', []):
        slug = item.get('app')
        left = backup_selection.missing_paths(item) if slug else []
        if not left or slug in beside:
            continue
        found.setdefault(slug, []).extend(f"{item['archive']}/{path}" for path in left)
    return {slug: sorted(paths) for slug, paths in found.items()}


def mark_prepared(root: Path, found: dict[str, list[str]]) -> list[str]:
    """Set each app to `prepared` in the restored registry. Returns the apps that were changed."""
    changed = []
    for slug in sorted(found):
        try:
            app_registry.set_deployment(Path(root), slug, 'prepared')
        except app_registry.ManifestError:
            continue  # not registered as a user app in the restored registry
        changed.append(slug)
    return changed


def notice_lines(found: dict[str, list[str]], known=None) -> list[str]:
    lines = []
    for slug in sorted(found):
        lines.append(f'  {(known or {}).get(slug, slug)} was backed up without these folders: ' + ', '.join(found[slug]))
    if lines:
        lines.append('  They are restored, but not started. Put the folders back, then start them with: ' + ', '.join(f'sudo mlsk app deploy {slug}' for slug in sorted(found)))
    return lines
