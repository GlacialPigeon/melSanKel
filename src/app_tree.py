"""The person's own files in an application folder: what is copied, what is refused.

A project folder holds the Compose file and whatever it refers to (configuration, scripts, a small amount of
prepared data). Nothing here follows a symbolic link, and a folder that is too big to be a configuration is
refused, because big data belongs in a Docker volume or an external path.
"""
from __future__ import annotations

import os
from pathlib import Path

from app_generate_wud import OVERRIDE_FILENAME
from app_manifest import ManifestError
from compose_files import SOURCE_OVERRIDES

STAGE_FILES = ("compose.yaml", "manifest.json", "dependencies.json", "README.txt")
# Names that melSanKel writes itself: a person's own folder must not use them.
RESERVED_NAMES = frozenset(STAGE_FILES) | {OVERRIDE_FILENAME, ".melsankel-state.json"}
MAX_EXTRA_FILES = 2000
MAX_EXTRA_BYTES = 20 * 1024 * 1024


def extra_files(folder: Path, *, also_skip: tuple[str, ...] = ()) -> list[str]:
    """Relative POSIX paths of the person's own files next to the Compose file, in a stable order."""
    folder = Path(folder)
    skip = set(STAGE_FILES) | set(SOURCE_OVERRIDES) | {".env", OVERRIDE_FILENAME, ".melsankel-state.json"} | set(also_skip)
    found: list[str] = []
    total = 0

    def walk(directory: Path, prefix: str) -> None:
        nonlocal total
        with os.scandir(directory) as listing:
            entries = sorted(listing, key=lambda item: item.name)
        for entry in entries:
            relative = prefix + entry.name
            if entry.is_symlink():
                raise ManifestError("the folder contains a symbolic link: " + relative)
            if entry.is_dir(follow_symlinks=False):
                walk(Path(entry.path), relative + "/")
            elif entry.is_file(follow_symlinks=False):
                if relative in skip:
                    continue
                found.append(relative)
                total += entry.stat(follow_symlinks=False).st_size
                if len(found) > MAX_EXTRA_FILES or total > MAX_EXTRA_BYTES:
                    raise ManifestError("the folder is too large for a project folder (more than "
                                        + str(MAX_EXTRA_FILES) + " files or 20 MiB); keep large data outside it")
            else:
                raise ManifestError("the folder contains a file that is not a regular file: " + relative)
    walk(folder, "")
    return found


def reserved_in(folder: Path, selected: str) -> list[str]:
    """Files of the person's folder that use a name melSanKel needs for itself."""
    folder = Path(folder)
    return sorted(name for name in RESERVED_NAMES - {"compose.yaml"}
                  if (folder / name).exists() or (folder / name).is_symlink()) + (
        ["compose.yaml"] if selected != "compose.yaml" and (folder / "compose.yaml").exists() else [])
