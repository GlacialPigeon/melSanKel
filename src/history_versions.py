"""Updates for the history (src/history.py). They have many ways: the page of What's Up Docker, Telegram, a command. So the containers are
looked at instead, with every run of the checks: another image than the last time is an update, whoever made it."""
from __future__ import annotations

import json
import os
import subprocess
import time
from pathlib import Path

import app_registry
import file_owner
import history

FILE = '_lab/history-versions.json'  # {'seen': {container: [image, id of the image]}, 'started': {service: [who, when]}}
UPDATER = {'type': 'program', 'name': "What's Up Docker"}
FORMAT = '{{.Name}}\t{{index .Config.Labels "com.docker.compose.project"}}\t{{.Config.Image}}\t{{.Image}}'
RECENT = 3600  # seconds in which an update that somebody started is theirs


def running() -> dict:
    """{container: (Compose project, image, id of the image)}, or nothing when Docker does not answer."""
    names = subprocess.run(['docker', 'ps', '-a', '--format', '{{.Names}}'], capture_output=True, text=True, timeout=60)
    if names.returncode or not names.stdout.split():
        return {}
    told = subprocess.run(['docker', 'inspect', '--format', FORMAT, *names.stdout.split()], capture_output=True, text=True, timeout=60)
    rows = [line.split('\t') for line in told.stdout.splitlines()]
    return {row[0].lstrip('/'): tuple(row[1:]) for row in rows if len(row) == 4 and row[1]}


def version(image: str) -> str:
    """`name:1.2@sha256:...` is 1.2; nothing when the name says no version."""
    tag = image.split('@')[0].rsplit('/', 1)[-1].partition(':')[2]
    return tag if tag not in ('', 'latest') else ''


def _load(root) -> dict:
    try:
        data = json.loads((Path(root) / FILE).read_text())
        return {'seen': dict(data['seen']), 'started': dict(data['started'])}
    except (OSError, ValueError, KeyError, TypeError):
        return {'seen': {}, 'started': {}}


def _save(root, data) -> None:
    path = Path(root) / FILE
    temporary = path.with_name('.' + path.name + '.tmp')
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o644)
    with os.fdopen(fd, 'w') as stream:
        json.dump(data, stream)
    file_owner.as_folder(temporary, path)
    os.replace(temporary, path)


def started(root, service) -> None:
    """Whoever does this starts an update of the service now."""
    data = _load(root)
    data['started'][service] = [history.actor(), int(time.time())]
    _save(root, data)


def look(root, tell=True, only=None, containers=None) -> None:
    """`tell=False` only remembers what is there, for example after a restore; `only`: that service alone. A container that is new here is
    no update."""
    now, data = running() if containers is None else containers, _load(root)
    if not now:
        return
    names, seen = app_registry.names(root), dict(data['seen'])
    services = {app_registry.project_name(slug): slug for slug in names if only in (None, slug)}
    for container, (project, image, identifier) in sorted(now.items()):
        service, before = services.get(project), seen.get(container)
        if not service:
            continue
        seen[container] = [image, identifier]
        if not tell or not before or before[1] == identifier:
            continue
        who, when = data['started'].get(service, (None, 0))
        alone = sum(other[0] == project for other in now.values()) == 1
        history.add('service.updated', root=root, id=service, name=names[service], by=who if time.time() - when < RECENT else UPDATER,
                    before=version(before[0]), to=version(image), part='' if alone or container == project else container)
    fresh = {service: item for service, item in data['started'].items() if time.time() - item[1] < RECENT}
    if seen != data['seen'] or fresh != data['started']:
        _save(root, {'seen': seen, 'started': fresh})


def look_quietly(root, **options) -> None:
    """The history never stops the work."""
    try:
        look(root, **options)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        pass
