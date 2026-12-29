"""Big services in the backup: only what changed is copied (restic), straight to every destination.

A service with CHANGES_ONLY in its file is not in the archive. Its whole folder goes into a store of its own next to the archives, in the
folder `restic`. Everything there is encrypted with a password that lies in `_lab/restic-password`, and that file is in every archive: whoever
opens an archive with the recovery key can open the store too.

One backup of the services makes one copy in every store, and both have the same time as their mark. The copy is made twice: first while the
service runs, which takes as long as it takes, and once more while it stands still, so it is away only for the last changes.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
from pathlib import Path

import backup_manager as manager
import backup_settings as rules
import plugins
import rclone_config
from terminal_format import Progress

FOLDER, PASSWORD = 'restic', 'restic-password'
HOST = 'melsankel'  # the same on every server, so that a copy after a restore goes on from the one before
KEEP = ('--keep-daily', '7', '--keep-weekly', '4', '--keep-monthly', '12')
READ_BACK = '2%'  # of the content, another part every week
STAMP = re.compile(r'\d{8}T\d{6}Z')


class Missing(RuntimeError):
    """The store or the copy is not there."""


def services(slugs) -> list[str]:
    return [module.ID for module in plugins.load('services') if getattr(module, 'CHANGES_ONLY', False) and module.ID in slugs]


def names() -> dict[str, tuple[str, str]]:
    """{service: (its name, what a person keeps in it)}"""
    return {module.ID: (module.LABEL, getattr(module, 'KEEPS', 'data')) for module in plugins.load('services') if getattr(module, 'CHANGES_ONLY', False)}


def stamp_of(archive: str) -> str:
    return STAMP.search(archive)[0]


def ensure_password(lab: Path) -> Path:
    path = lab / PASSWORD
    if not path.exists():
        manager.atomic_text(path, secrets.token_urlsafe(32) + '\n')
        owner = lab.stat()
        if os.geteuid() == 0:
            os.chown(path, owner.st_uid, owner.st_gid)
    return path


class Store:
    """The store on one destination. `lab`: the folder with the connection and the password, also that of an opened backup."""

    def __init__(self, name: str, address: str, lab: Path):
        self.name, self.address, self.lab = name, address, Path(lab)
        self.label = rules.LABELS.get(name, name)

    @property
    def local(self) -> bool:
        return not self.address.startswith('rclone:')

    def _run(self, *args, password=None, cwd=None, **options):
        environment = {**os.environ, 'RESTIC_REPOSITORY': self.address, 'RESTIC_PASSWORD_FILE': str(password or self.lab / PASSWORD),
                       'RESTIC_CACHE_DIR': str(manager.root() / '_lab/restic-cache'), 'RCLONE_CONFIG': str(self.lab / 'rclone.conf'),
                       'RCLONE_CONTIMEOUT': '15s', 'RCLONE_TIMEOUT': '2m', 'RCLONE_RETRIES': '2', 'RESTIC_PROGRESS_FPS': '0.01'}
        return subprocess.run(['restic', *args], capture_output=True, text=True, env=environment, cwd=cwd, **options)

    def reason(self, said: str) -> str:
        text = said.lower()
        if 'no space left' in text and self.local:
            return 'the disk of the backups is full'
        if 'wrong password' in text or 'no key found' in text:
            return 'the copies there were made with another password'
        address = self.address.removeprefix('rclone:')
        config = rclone_config.section(self.lab.parent, address.split(':', 1)[0]) if not self.local else {}
        said = '\n'.join(line for line in said.splitlines() if 'unable to open repository' not in line.lower() or 'rclone' in line.lower())
        return rclone_config.reason(said, config.get('host', ''), rclone_config.reasons_of(address))

    def call(self, *args, **options) -> str:
        result = self._run(*args, **options)
        if result.returncode:
            raise RuntimeError(f'{self.label}: {self.reason(result.stderr)}')
        return result.stdout

    def exists(self) -> bool:
        """False only when there certainly is no store. A destination that does not answer raises."""
        if self.local:
            return (Path(self.address) / 'config').is_file()
        result = subprocess.run(['rclone', '--config', str(self.lab / 'rclone.conf'), 'lsf', self.address.removeprefix('rclone:'), '--max-depth', '1',
                                 '--contimeout', '15s', '--timeout', '2m', '--retries', '2'], capture_output=True, text=True)
        if result.returncode == 0:
            return 'config' in result.stdout.split()
        if 'directory not found' in result.stderr.lower():
            return False
        raise RuntimeError(f'{self.label}: {self.reason(result.stderr)}')

    def prepare(self) -> None:
        if self.exists():
            self.call('unlock')  # what an interrupted run left; only this server writes here
            return
        self.call('init')

    def copy(self, slug: str, stamp: str, unfinished=False) -> None:
        """The folder of the service. A file that changes meanwhile is no failure of the first pass."""
        tags = ('--tag', slug, '--tag', 'unfinished' if unfinished else stamp)
        result = self._run('backup', '--quiet', '--host', HOST, *tags, '.', cwd=manager.root() / slug)
        if result.returncode and not (unfinished and result.returncode == 3):
            raise RuntimeError(f'{self.label}: {self.reason(result.stderr)}')

    def all(self) -> list[dict]:
        return [{'id': item['id'], 'tags': item.get('tags') or []} for item in json.loads(self.call('snapshots', '--json') or '[]') or []]

    def copies(self, slug: str) -> list[dict]:
        """[{'id', 'stamp'}] of the finished copies of one service, newest first."""
        found = []
        for item in self.all():
            stamp = next((tag for tag in item['tags'] if STAMP.fullmatch(tag)), None)
            if stamp and slug in item['tags']:
                found.append({'id': item['id'], 'stamp': stamp})
        return sorted(found, key=lambda item: item['stamp'], reverse=True)

    def clean(self, archives=(), keep_all=True) -> None:
        """Seven days, four weeks and twelve months, and every copy that belongs to an archive that is still there."""
        found, removed = self.all(), False
        unfinished = [item['id'] for item in found if 'unfinished' in item['tags']]
        if unfinished:
            self.call('forget', '--quiet', *unfinished)
        marks = [part for name in archives for part in ('--keep-tag', stamp_of(name))]
        for slug in names():
            stamps = sorted(tag for item in found if slug in item['tags'] for tag in item['tags'] if STAMP.fullmatch(tag))
            if len(stamps) > 1:  # the newest one always stays
                self.call('forget', '--quiet', '--tag', slug, '--group-by', '', *(KEEP if keep_all else ()), '--keep-tag', stamps[-1], *marks)
                removed = True
        if unfinished or removed:
            self.call('prune', '--quiet')
        self.share()

    def share(self) -> None:
        """The person can copy the folder of the backups, also this part of it."""
        if self.local and os.geteuid() == 0:
            owner = Path(self.address).parent.stat()
            for path in [Path(self.address), *Path(self.address).rglob('*')]:
                os.chown(path, owner.st_uid, owner.st_gid, follow_symlinks=False)

    def forget(self, slug: str) -> None:
        """Every copy of one service, for good."""
        found = [item['id'] for item in self.all() if slug in item['tags']]
        if found:
            self.call('forget', '--quiet', *found)
            self.call('prune', '--quiet')
            self.share()

    def check(self) -> tuple[str, str]:
        """(state, detail) for the weekly look: everything is there, and a part of the content is read back."""
        result = self._run('check', '--quiet', '--read-data-subset', READ_BACK)
        if not result.returncode:
            return 'ok', ''
        reason = self.reason(result.stderr)
        damaged = any(word in result.stderr.lower() for word in ('pack ', 'damaged', 'does not match', 'contains errors', 'repository contains'))
        return ('critical', f'{self.label}: a part of the saved files is damaged') if damaged else ('warning', f'{self.label}: {reason}')

    def size(self, copy_id: str) -> int:
        return int(json.loads(self.call('stats', '--json', '--mode', 'restore-size', copy_id)).get('total_size', 0))

    def fetch(self, copy_id: str, target: Path) -> None:
        target.mkdir(mode=0o700, parents=True, exist_ok=True)
        if shutil.disk_usage(target).free < self.size(copy_id) * 1.05 + 1024 ** 3:
            raise RuntimeError('There is not enough free space on this server for the files of the backup')
        self.call('restore', copy_id, '--quiet', '--target', str(target))


def store(name: str, root=None) -> Store:
    root = Path(root) if root else manager.root()
    place = str(manager.local_directory() / FOLDER) if name == 'local' else 'rclone:' + manager.target(name).remote_path(root) + '/' + FOLDER
    return Store(name, place, root / '_lab')


def stores_for(content: Path, beside: Path | None) -> list[Store]:
    """Where the documents of an opened backup can be: next to the file, in the local folder, on the other devices."""
    lab, found = Path(content) / '_lab', []
    if beside and (Path(beside) / FOLDER / 'config').is_file():
        found.append(Store('next to the backup', str(Path(beside) / FOLDER), lab))
    try:
        data = rules.load(lab / 'backup-settings.json')
    except (OSError, ValueError, RuntimeError):
        return found
    local = (data.get('local') or {}).get('path')
    if local and (Path(local) / FOLDER / 'config').is_file():
        found.append(Store('local', str(Path(local) / FOLDER), lab))
    return found + [Store(name, 'rclone:' + manager.target(name).remote_path(Path(content)) + '/' + FOLDER, lab) for name in data.get('remotes', [])]


def find(slug: str, stamp: str, places: list[Store]) -> tuple[Store, str]:
    """(store, id) of the copy that belongs to a backup. Raises Missing with what each place said."""
    said = []
    for place in places:
        try:
            if place.exists():
                for item in place.copies(slug):
                    if item['stamp'] == stamp:
                        return place, item['id']
        except RuntimeError as error:
            said.append(str(error))
    raise Missing('; '.join(said))


class Run:
    """The copies of one backup run, on every destination. A destination that fails is left out from then on; `errors` says why."""

    def __init__(self, destinations, stamp: str):
        self.stamp, self.errors, self.done = stamp, {}, set()
        self.destinations = list(destinations)

    def _each(self, action):
        for name in self.destinations:
            if name not in self.errors:
                try:
                    action(store(name))
                except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
                    self.errors[name] = str(error)[:200]

    def ahead(self, slugs, running=True) -> None:
        """While the services run. The line stays, otherwise the second copy looks like the first one of a stopped service."""
        for slug in services(slugs):
            label, keeps = names()[slug]
            with Progress(f'Copying the {keeps} of {label}' + (', it keeps running' if running else '')) as progress:
                self._each(lambda place: (place.prepare(), place.copy(slug, self.stamp, unfinished=True)))
                if running and len(self.errors) < len(self.destinations):
                    progress.done(True, f'Copied the {keeps} of {label} while it was running')
                else:
                    progress.clear()

    def finish(self, slugs) -> None:
        """While they stand still."""
        for slug in services(slugs):
            label, keeps = names()[slug]
            with Progress(f'Copying the last changes in {label}') as progress:
                self._each(lambda place: place.copy(slug, self.stamp))
                good = len(self.errors) < len(self.destinations)
                progress.done(good, f'Copied the last changes in {label}' if good else f'The {keeps} of {label} were not copied')
            self.done.add(slug)

    def clean(self, name: str, archives, keep_all=True) -> None:
        if self.done and name not in self.errors:
            store(name).clean(archives, keep_all)


# --- a new recovery key -------------------------------------------------------------------------------------------

def add_password(destinations) -> None:
    """Both passwords open the stores from here on; the new one is in the next archive. `remove_old_passwords` ends it."""
    lab = manager.root() / '_lab'
    if not (lab / PASSWORD).exists():
        return
    places = [place for place in map(store, destinations) if place.exists()]
    handle, new = tempfile.mkstemp(prefix='.restic-password-', dir=lab)
    with os.fdopen(handle, 'w') as stream:
        stream.write(secrets.token_urlsafe(32) + '\n')
    try:
        for place in places:
            place.call('key', 'add', '--new-password-file', new)
        owner = (lab / PASSWORD).stat()
        if os.geteuid() == 0:
            os.chown(new, owner.st_uid, owner.st_gid)
        os.replace(new, lab / PASSWORD)
    finally:
        Path(new).unlink(missing_ok=True)


def remove_old_passwords(destinations) -> None:
    for place in map(store, destinations):
        if place.exists():
            for key in json.loads(place.call('key', 'list', '--json')):
                if not key['current']:
                    place.call('key', 'remove', key['id'])


# --- the way back --------------------------------------------------------------------------------------------------

def fetch_for(manifest: dict, content: Path, stamp: str, beside: Path | None, target: Path) -> dict[str, str]:
    """Bring the big services of a backup into `target`, before anything stops. {service: why not} of those that were not found."""
    places, missing = stores_for(content, beside), {}
    for slug in manifest['inventory'].get('changes') or []:
        label, keeps = names().get(slug, (slug, 'data'))
        try:
            place, copy_id = find(slug, stamp, places)
            with Progress(f'Bringing the {keeps} of {label}') as progress:
                place.fetch(copy_id, target / slug)
                progress.done(True, f'Brought the {keeps} of {label}')
        except Missing as error:
            missing[slug] = str(error)
    return missing


def put(source: Path, folder: Path) -> None:
    """In place of what the archive has put there. The folder itself keeps its owner."""
    here = folder.stat()
    if os.geteuid() == 0:
        os.chown(source, here.st_uid, here.st_gid)
    os.chmod(source, here.st_mode & 0o7777)
    shutil.rmtree(folder, ignore_errors=True)
    shutil.move(str(source), str(folder))
