"""Data of user applications outside their folder: Docker volumes and external folders (_volumes/ and _external/).

They belong to single applications, so a problem with one of them stops that application only, never the restore.
Nothing is lost: what a volume holds now is kept until the application runs, and an external folder that is not empty is
renamed, never deleted.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import backup_inventory

SYSTEM = ('/proc', '/sys', '/dev', '/run', '/etc', '/usr', '/bin', '/sbin', '/lib', '/boot', '/var/lib/docker', '/var/lib/containerd')


def roots_of(manifest: dict) -> dict[str, list[dict]]:
    """{slug: [root, ...]} of the volumes and external folders of every application."""
    found: dict[str, list[dict]] = {}
    for item in manifest['inventory']['roots']:
        if item['kind'] == 'volume' or item['archive'].startswith('_external/'):
            slugs = {binding.get('app') for binding in item.get('bindings') or []} - {None}
            if not slugs:
                raise RuntimeError('The backup holds data that belongs to no application: ' + item['archive'])
            for slug in sorted(slugs):
                found.setdefault(slug, []).append(item)
    return found


def _docker(*args):
    result = subprocess.run(['docker', *args], capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError('Docker did not answer: ' + ' '.join(args[:2]))
    return result.stdout


def volume_folder(item: dict, slug: str, project: str) -> Path:
    """Where Docker keeps the volume now. The containers were created before, so also a volume without a name is found."""
    for binding in item['bindings']:
        if binding['app'] != slug:
            continue
        ids = _docker('ps', '-aq', '--filter', 'label=com.docker.compose.project=' + project,
                      '--filter', 'label=com.docker.compose.service=' + binding['service']).split()
        for container in json.loads(_docker('inspect', *ids)) if ids else []:
            for mount in container.get('Mounts') or []:
                if mount.get('Type') == 'volume' and mount.get('Destination') == binding['target']:
                    volume = json.loads(_docker('volume', 'inspect', mount['Name']))[0]
                    if volume.get('Driver') != 'local' or volume.get('Options'):
                        raise RuntimeError('its Docker volume uses another driver')
                    return Path(volume['Mountpoint'])
    raise RuntimeError('its Docker volume was not created')


def external_problem(target: Path) -> str:
    """Why an external folder cannot be put back here, or ''."""
    inside = [Path(name) for name in SYSTEM]
    if not target.is_absolute() or target == Path('/') or any(target == p or p in target.parents for p in inside):
        return f'{target} is a system folder'
    if any(parent.is_symlink() for parent in (target, *target.parents)):
        return f'{target} leads through a link'
    if str(target).startswith(('/mnt/', '/media/')) and backup_inventory.mount_identity(target).get('target') == '/':
        return f'the disk for {target} is not connected'
    if os.path.ismount(target):
        return f'{target} is a disk of its own, empty it or unmount it first' if any(target.iterdir()) else ''
    return ''


def put_back(manifest, content, slug, project, put, previous: Path, stamp: str, done: set, changed: list | None = None) -> list[str]:
    """Restore the extra data of one application. Returns notes for the person.

    `put(content, manifest, item, target)` copies one root with owner, mode and time (backup_restore). `done` holds the
    roots that are in place already: two applications can share one. When something fails, what this call changed is undone.
    `changed` gets [(place, what was there before, whether only the content was moved)], for a way back later.
    """
    notes, changed = [], [] if changed is None else changed
    try:
        for item in roots_of(manifest).get(slug, []):
            if item['archive'] in done:
                continue
            aside = None
            if item['kind'] == 'volume':
                target = volume_folder(item, slug, project)
                aside = previous / item['archive']
                aside.mkdir(parents=True, exist_ok=True)
                changed.append((target, aside, True))
                for child in list(target.iterdir()):
                    shutil.move(str(child), str(aside / child.name))
            else:
                target = Path(item['source'])
                problem = external_problem(target)
                if problem:
                    raise RuntimeError(problem)
                mounted = os.path.ismount(target)
                if os.path.lexists(target) and not mounted and (not target.is_dir() or any(target.iterdir())):
                    aside = target.with_name(target.name + '.before-restore-' + stamp)
                    target.rename(aside)
                    notes.append(f'{slug}: {target} was not empty. The old one is kept as {aside}')
                changed.append((target, aside, mounted))
            put(content, manifest, item, target)
        done.update(item['archive'] for item in roots_of(manifest).get(slug, []))
        return notes
    except BaseException:
        for target, aside, inside in reversed(changed):
            _undo(target, aside, inside)
        changed.clear()
        raise


def _undo(target: Path, aside: Path | None, inside: bool) -> None:
    """`inside`: the folder itself stays (a volume or a mounted disk), only what is in it goes back."""
    if inside:
        for child in list(target.iterdir()):
            shutil.rmtree(child) if child.is_dir() and not child.is_symlink() else child.unlink()
        for child in list(aside.iterdir()) if aside else ():
            shutil.move(str(child), str(target / child.name))
        return
    if target.is_dir() and not target.is_symlink():
        shutil.rmtree(target)
    else:
        target.unlink(missing_ok=True)
    if aside is not None:
        aside.rename(target)
