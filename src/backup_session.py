"""One full backup archive, written group by group while each group is stopped (D21, 4.11).

Everything that can go wrong is looked at when the session is made, while all services still run: the inventory,
the groups, the sizes and the free space. Then `write_group` copies one group at the moment the caller has stopped
it, and `finish` closes the archive. If anything fails, `abort` removes the unfinished file.

    session = backup_session.Session(root, recipient_key=public)   # plans, stops nothing
    session.groups                                                 # [{name, core, slugs, roots, size}]
    session.write_group('core')                                    # the caller stopped the core
    session.write_group('app:blog')                                # then the application
    archive = session.finish(downtimes)                            # the checked, encrypted file

`only`: the copy of a single service (backup_service).

Stopping and starting is not done here: the caller (backup_run) does it, with the machine it has.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import shutil
import stat
from pathlib import Path

import app_registry
import backup_archive
import backup_groups
import backup_inventory
import backup_manager as manager
import extras
from backup_estimate import label, size_text
from terminal_format import Progress


def _user_apps(root_dir: Path) -> set[str]:
    apps = json.loads((root_dir / '_lab/apps.json').read_text())
    # An extra service stops on its own too, so the core is not away for it.
    optional = {module.ID for module in extras.modules()}
    return {entry['slug'] for entry in apps if app_registry.is_user_app(entry) or entry['slug'] in optional}


def sizes(inventory: dict, groups: list[dict], directory) -> dict[str, int]:
    """The bytes of regular files in each group. Reads no content, only sizes."""
    result = {}
    for group in groups:
        total = 0
        for _, path in backup_inventory.entries(inventory, directory, only=set(group['roots'])):
            try:
                info = path.lstat()
            except OSError:
                continue
            if stat.S_ISREG(info.st_mode):
                total += info.st_size
        result[group['name']] = total
    return result


def new_stamp():
    return dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')


class Session:
    def __init__(self, root_dir=None, destination=None, inspect=True, recipient_key=None, only=None):
        self.root_dir = Path(root_dir) if root_dir else manager.root()
        self.directory = Path(destination) if destination else manager.staging_directory()
        self.stamp = new_stamp()
        self.dest = self.directory / f"melsankel-{self.stamp}-{'service-' + only if only else 'full'}.tar.gz.age"
        self.tmp = self.dest.with_name('.' + self.dest.name + '.partial')
        if self.dest.exists() or self.tmp.exists():
            raise RuntimeError('Backup filename already exists; existing data was kept.')
        self.recipient_key = recipient_key
        self.inventory = manager.plan_inventory(self.root_dir, inspect=inspect, only=only, place=self.directory)
        self.only = only
        self.changes = None  # backup_changes.Run, when there are big services and destinations for them
        self.groups = backup_groups.plan_groups(self.inventory, _user_apps(self.root_dir) if self.inventory.get('apps') else set())
        known = app_registry.names(self.root_dir)
        self.sizes = sizes(self.inventory, self.groups, self.directory)
        for group in self.groups:
            group['size'] = self.sizes[group['name']]
            group['names'] = [known.get(slug, slug) for slug in group['slugs']]
        self.size = sum(self.sizes.values())
        required = int(self.size * 1.03) + 256 * 1024 ** 2
        if shutil.disk_usage(self.directory).free < required:
            raise RuntimeError('Not enough free space for the backup; existing copies were kept.')
        configured = manager.settings()
        limit = configured.get('limits', {}).get('local', 0) if (configured.get('local') or {}).get('path') == str(self.directory) else 0
        if limit and manager.local_usage(self.directory) + required > limit:
            raise RuntimeError('The local space limit is reached; existing copies were kept.')
        self.writer = None
        self.done = []

    def _writer(self):
        if self.writer is None:
            header = {'version': backup_archive.VERSION, 'profile': 'full', 'created': self.stamp,
                      'inventory': self.inventory, 'host': manager.host_facts(), 'parts': backup_groups.parts(self.groups),
                      'producer': {'name': 'melSanKel', 'sources': {name: hashlib.sha256((Path(manager.__file__).parent / name).read_bytes()).hexdigest()
                                                                    for name in ('backup_manager.py', 'backup_inventory.py', 'backup_archive.py',
                                                                                 'backup_restore.py', 'backup_session.py', 'catalogue.py')}}}
            if self.only:
                header['only'] = self.only  # so that nobody restores everything from the copy of one service
            self.writer = backup_archive.Writer(self.tmp, self.recipient_key or manager.public_path().read_text().strip(), header)
        return self.writer

    def group(self, name):
        return next(group for group in self.groups if group['name'] == name)

    def write_group(self, name):
        """Copy one group. The caller has stopped everything that belongs to it."""
        group = self.group(name)
        if len(self.done) >= len(self.groups) or self.groups[len(self.done)]['name'] != name:
            raise RuntimeError('Backup groups must be copied in the planned order')
        selected = list(backup_inventory.entries(self.inventory, self.directory, only=set(group['roots'])))
        files = {archive_name: backup_inventory.metadata(path) for archive_name, path in selected}
        # One group is everything there is to copy; with user applications the core is one part of it.
        what = f"{'the data' if len(self.groups) == 1 else label(group)}, {size_text(group['size'])}"
        with Progress('Copying ' + what) as progress:
            self._writer().add_part(name, files, selected)
            progress.done(True, 'Copied ' + what)
        if self.changes:
            self.changes.finish(group['slugs'])
        self.done.append(name)
        return {'name': name, 'files': len(files), 'size': group['size']}

    def finish(self, groups=()):
        """Close the archive: end marker, rename, checksum. Returns the path."""
        writer = self._writer()
        try:
            writer.finish(groups)
            self.tmp.chmod(0o600)
            self.tmp.replace(self.dest)
            with self.dest.open('rb') as stream:
                digest = hashlib.file_digest(stream, 'sha256').hexdigest()
            checksum = Path(str(self.dest) + '.sha256')
            manager.atomic_text(checksum, f'{digest}  {self.dest.name}\n')
            manager._share_with_user(self.dest)
            manager._share_with_user(checksum)
        except BaseException:
            self.abort()
            raise
        return self.dest

    def abort(self):
        """Remove what is unfinished. The checked archive of an earlier run is never touched."""
        if self.writer is not None:
            self.writer.abort()
        self.tmp.unlink(missing_ok=True)
