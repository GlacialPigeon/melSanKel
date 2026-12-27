"""What Docker holds, and what of it melSanKel did not create (U1, 13.2).

The removal deletes Docker together with `/var/lib/docker`. Before that the owner sees how many containers, images
and volumes are not melSanKel's. They can only exist if they were created after the installation, because the
installation itself needs a server without any container.

A container is ours when it carries our label and belongs to one of our Compose projects, or is the helper that
WUD creates to replace itself. An image is ours when its repository is one of the repositories in our Compose files
(older versions of it stay on the disk after an update) or when it has no name at all (what an update leaves
behind). A volume is ours when it belongs to one of our Compose projects or to one of our containers: Docker makes one
without a name for a folder that only the image asks for.

The applications the owner added are not foreign either: the preview names them in lines of their own.
"""
from __future__ import annotations

import re
from pathlib import Path

LABEL = 'io.melsankel.managed'
# WUD starts a container with this name to replace itself and leaves it behind when it is done.
HELPER_NAMES = ('wud-self-update',)
UNNAMED = re.compile(r'[0-9a-f]{64}')
NAMES = 'foreign_names'  # for the text only; `--json` keeps the counts
IMAGE_LINE = re.compile(r'^\s*image:\s*["\']?([^\s"\']+)')


def repository(ref: str) -> str:
    """`registry:5000/name:tag@sha256:...` -> `registry:5000/name`."""
    ref = ref.split('@')[0]
    head, _, last = ref.rpartition('/')
    return (head + '/' if head else '') + last.split(':')[0]


def compose_repositories(projects) -> set[str]:
    found = set()
    for path in projects:
        compose = Path(path) / 'compose.yaml'
        for line in compose.read_text().splitlines():
            match = IMAGE_LINE.match(line)
            if match:
                found.add(repository(match.group(1)))
    return found


def _lines(run, *args):
    ok, out = run(['docker', *args])
    return out.splitlines() if ok else None


def inventory(projects, run, apps=()) -> dict:
    """Counts of what Docker holds. `run(argv)` returns (ok, output). Unreadable Docker is `available: False`.

    `apps`: the folders of the applications added with the App Manager. What belongs to them is not counted as foreign."""
    names = {'mlsk-' + Path(path).name for path in projects}
    repositories = compose_repositories(projects)
    app_names = {'mlsk-' + Path(path).name for path in apps}
    app_repositories = compose_repositories(path for path in apps if (Path(path) / 'compose.yaml').is_file())
    containers = _lines(run, 'ps', '-a', '--no-trunc', '--format',
                        '{{.Names}}\t{{.Label "' + LABEL + '"}}\t{{.Label "com.docker.compose.project"}}\t{{.Image}}\t{{.Mounts}}')
    images = _lines(run, 'image', 'ls', '--format', '{{.ID}}\t{{.Repository}}\t{{.Tag}}')
    volumes = _lines(run, 'volume', 'ls', '--format', '{{.Name}}\t{{.Label "com.docker.compose.project"}}')
    if containers is None or images is None or volumes is None:
        return {'available': False, 'containers': 0, 'foreign_containers': [], 'images': 0, 'foreign_images': 0,
                'volumes': 0, 'our_volumes': 0, 'foreign_volumes': 0}
    foreign_containers, mounted = [], {True: set(), False: set()}
    for line in containers:
        name, managed, project, image, mounts = (line.split('\t') + [''] * 5)[:5]
        ours = (managed == 'true' and project in names) or (name in HELPER_NAMES and repository(image) in repositories)
        if not ours and project not in app_names:
            foreign_containers.append(name)
        else:
            mounted[ours].update(mounts.split(','))
    image_ids = {}
    for line in images:
        image_id, repo, tag = (line.split('\t') + ['', ''])[:3]
        image_ids.setdefault(image_id, (repo, tag))
    foreign_images = [repo + (':' + tag if tag not in ('', '<none>') else '') for repo, tag in image_ids.values()
                      if repo not in repositories | app_repositories and repo != '<none>']
    volumes = [(line.split('\t') + [''])[:2] for line in volumes]
    foreign_volumes = [name for name, owner in volumes if owner not in names | app_names and name not in mounted[True] | mounted[False]]
    our_volumes = sum(1 for name, owner in volumes if owner in names or name in mounted[True])
    return {'available': True, 'containers': len(containers), 'foreign_containers': foreign_containers,
            'images': len(image_ids), 'foreign_images': len(foreign_images),
            'volumes': len(volumes), 'our_volumes': our_volumes, 'foreign_volumes': len(foreign_volumes),
            NAMES: [('container', foreign_containers), ('image', sorted(foreign_images)), ('volume', sorted(foreign_volumes))]}


def foreign_text(counts: dict) -> str:
    """What Docker holds besides melSanKel, by name and only what is there: it is deleted too, so a count is not enough.
    A volume without a name has 64 random characters; those are only counted."""
    kinds = [(kind, found) for kind, found in counts[NAMES] if found]
    amounts = [f"{len(found)} {kind}{'' if len(found) == 1 else 's'}" for kind, found in kinds]
    parts = []
    for kind, found in kinds:
        named = [name for name in found if not (kind == 'volume' and UNNAMED.fullmatch(name))]
        unnamed = len(found) - len(named)
        if unnamed and (named or len(kinds) > 1):
            named.append(f"{unnamed} volume{'' if unnamed == 1 else 's'} without a name")
        parts += named
    several = sum(len(found) for _, found in kinds) > 1
    return ('Docker also holds ' + (', '.join(amounts[:-1]) + ' and ' if amounts[1:] else '') + amounts[-1] + (' that belong' if several else ' that belongs') + ' to no service here'
            + (': ' + ', '.join(parts) if parts else '') + ('. They are' if several else '. It is') + ' deleted too.')


def foreign_count(counts: dict) -> int:
    return len(counts['foreign_containers']) + counts['foreign_images'] + counts['foreign_volumes']


def remove_helpers(projects, run) -> list:
    """The container WUD leaves after it replaced itself (our WUD image only)."""
    repositories = compose_repositories(projects)
    results = []
    for name in HELPER_NAMES:
        ok, out = run(['docker', 'inspect', '--format', '{{.Config.Image}}', name])
        if not ok or repository(out.strip()) not in repositories:
            continue
        removed, reason = run(['docker', 'rm', '-f', name])
        results.append({'container': name, 'status': 'REMOVED' if removed else 'FAILED', 'detail': '' if removed else reason})
    return results
