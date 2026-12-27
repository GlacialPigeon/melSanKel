"""Versioned full archives with authenticated decryption and safe staging extraction."""
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import tarfile
from pathlib import Path, PurePosixPath

MANIFEST = 'melsankel-manifest.json'
PART = 'melsankel-part-{}.json'  # the files of one part come right after this list of them
SKIP = 'melsankel-skip-{}.json'  # after a part that could not be copied: whatever is there of it does not count
END = 'melsankel-end.json'  # the last member: without it the archive is not complete
VERSION = 5  # 5: a part can be skipped; 4: the archive is written in parts (core, then one per application); no compatibility (18.2)
HOST_FIELDS = ('os_id', 'os_version', 'domain', 'username', 'uid', 'lan_ip', 'architecture')


def member_name(value):
    p = PurePosixPath(value)
    if not value or p.is_absolute() or '..' in p.parts or str(p) != value or '\\' in value:
        raise RuntimeError('Backup contains an unsafe path')
    return p


def validate_manifest(manifest):
    if manifest.get('version') != VERSION or manifest.get('profile') != 'full':
        raise RuntimeError('This backup was made by an older version of melSanKel. To read it, use the old version of melSanKel.')
    host = manifest.get('host')
    if not isinstance(host, dict) or any(not isinstance(host.get(field), str) for field in HOST_FIELDS):
        raise RuntimeError('Invalid full backup manifest')
    files = manifest.get('files')
    inventory = manifest.get('inventory', {})
    if not isinstance(files, dict) or not isinstance(inventory.get('roots'), list):
        raise RuntimeError('Invalid full backup manifest')
    for name, item in files.items():
        member_name(name)
        if item.get('type') not in ('file', 'directory', 'link'):
            raise RuntimeError('Unsupported backup entry')
        for field in ('uid','gid','mode','mtime_ns'):
            if type(item.get(field)) is not int:raise RuntimeError('Invalid backup metadata')
        if not 0<=item['mode']<=0o7777 or not 0<=item['uid']<2**32-1 or not 0<=item['gid']<2**32-1:
            raise RuntimeError('Invalid backup permissions or ownership')
        if item['type']=='file' and (type(item.get('size')) is not int or item['size']<0 or not re.fullmatch('[a-f0-9]{64}',item.get('sha256',''))):
            raise RuntimeError('Invalid file metadata')
        if item['type']=='link' and (not isinstance(item.get('target'),str) or not item['target'] or '\0' in item['target']):
            raise RuntimeError('Invalid link metadata')
        for parent in PurePosixPath(name).parents:
            if str(parent) in files and files[str(parent)].get('type') != 'directory':
                raise RuntimeError('Backup contains a non-directory parent')
    for root in inventory['roots']:
        member_name(root['archive'])
        if root.get('kind') not in ('bind','volume','control','config') or '..' in Path(root['source']).parts or not Path(root['source']).is_absolute():
            raise RuntimeError('Invalid restore root')
    parts = validate_parts(manifest.get('parts'), inventory['roots'])
    for name in files:
        if not any(name in roots or any(name.startswith(r + '/') for r in roots) for _, roots in parts):
            raise RuntimeError('Unmapped backup entry')
    for name, item in files.items():
        if not any(name == r['archive'] or name.startswith(r['archive'] + '/') for r in inventory['roots']):
            raise RuntimeError('Unmapped backup entry')
        if item['type'] == 'link':
            parent = next(r for r in inventory['roots'] if name == r['archive'] or name.startswith(r['archive'] + '/'))
            original = Path(parent['source']) / PurePosixPath(name).relative_to(parent['archive'])
            target = Path(item['target'])
            target = Path(os.path.normpath(target if target.is_absolute() else original.parent / target))
            if not any(target == Path(r['source']) or Path(r['source']) in target.parents for r in inventory['roots']):
                raise RuntimeError('Backup link escapes inventoried data')


def validate_parts(parts, roots):
    """[(name, set of root archive names)] of the planned parts. Every root belongs to exactly one part."""
    if not isinstance(parts, list) or not parts:
        raise RuntimeError('Invalid full backup manifest')
    known = {root['archive'] for root in roots}
    seen, result = set(), []
    for part in parts:
        if not isinstance(part, dict) or not isinstance(part.get('name'), str) or not part['name'] \
                or not isinstance(part.get('roots'), list) or any(not isinstance(item, str) for item in part['roots']):
            raise RuntimeError('Invalid full backup manifest')
        names = set(part['roots'])
        if len(names) != len(part['roots']) or not names <= known or names & seen:
            raise RuntimeError('Invalid full backup manifest')
        seen |= names
        result.append((part['name'], names))
    if len({name for name, _ in result}) != len(result) or seen != known:
        raise RuntimeError('Invalid full backup manifest')
    return result


def _member(name, document):
    raw = json.dumps(document, sort_keys=True).encode()
    info = tarfile.TarInfo(name); info.size = len(raw); info.mode = 0o600
    return info, io.BytesIO(raw)


class Writer:
    """One archive written in parts, one after the other, into a single encrypted stream.

    The header lists the parts that are planned. Each part is written as the list of its files followed by the files,
    so a reader knows every file before it meets it. `finish` writes the end marker: an archive without it is never
    accepted. Nothing is ever appended to a finished file; an interrupted writer removes what it made.

    A part with `may_fail` leaves the archive usable when its data cannot be read: `skip` then says that it is not there.
    """

    def __init__(self, destination, recipient, header):
        header = {key: value for key, value in header.items() if key not in ('files', 'groups')}
        validate_manifest({**header, 'files': {}})
        self.destination, self.header = destination, header
        self.counts = header  # what a reader will see: without the skipped parts
        self.parts = [part['name'] for part in header['parts']]
        self.roots = dict(validate_parts(header['parts'], header['inventory']['roots']))
        self.written, self.files, self.stopped, self.tar, self.listed = [], {}, False, None, None
        self.process = subprocess.Popen(['age', '-r', recipient, '-o', str(destination)], stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            self.tar = tarfile.open(fileobj=self.process.stdin, mode='w|gz')
            self.tar.addfile(*_member(MANIFEST, header))
        except BaseException:
            self.abort()
            raise

    def add_part(self, name, files, selected, may_fail=False):
        """Write the part `name`: `files` is {archive name: metadata}, `selected` the [(archive name, path)] to copy."""
        if self.stopped:
            raise RuntimeError('The backup writer was stopped.')
        try:
            if len(self.written) >= len(self.parts) or name != self.parts[len(self.written)]:
                raise RuntimeError('Backup parts must be written in the planned order')
            if set(files) != {archive for archive, _ in selected} or set(files) & set(self.files):
                raise RuntimeError('Backup part does not match its file list')
            roots = self.roots[name]
            for archive in files:
                if not any(archive == root or archive.startswith(root + '/') for root in roots):
                    raise RuntimeError('Backup entry is outside its part: ' + archive)
            validate_manifest({**self.counts, 'files': {**self.files, **files}})
            self._list(name, files)
            _copy(self.tar, files, selected)
            self.files.update(files)
            self.written.append(name)
        except BaseException as error:
            if not may_fail or not isinstance(error, (OSError, RuntimeError, ValueError)) or self.process.poll() is not None:
                self.abort()
            raise

    def _list(self, name, files):
        self.tar.addfile(*_member(PART.format(len(self.written)), {'name': name, 'files': files}))
        self.listed = name

    def skip(self, name, apps, reason):
        """The part `name` is not in this archive. `apps`: the services that belong to it."""
        if self.stopped:
            raise RuntimeError('The backup writer was stopped.')
        try:
            if len(self.written) >= len(self.parts) or name != self.parts[len(self.written)]:
                raise RuntimeError('Backup parts must be written in the planned order')
            if self.listed != name:
                self._list(name, {})
            marker = {'name': name, 'apps': list(apps), 'reason': str(reason)}
            self.counts = _without(self.counts, {name: marker})
            validate_manifest({**self.counts, 'files': self.files})  # nothing that is written already may lead into it
            self.tar.addfile(*_member(SKIP.format(len(self.written)), marker))
            self.written.append(name)
        except BaseException:
            self.abort()
            raise

    def finish(self, groups=()):
        if self.stopped:
            raise RuntimeError('The backup writer was stopped.')
        try:
            if self.written != self.parts:
                raise RuntimeError('The backup is not complete: not every part was written')
            self.tar.addfile(*_member(END, {'parts': self.parts, 'groups': list(groups)}))
            self.tar.close()
            self.process.stdin.close()
            self.process.stderr.read()
            if self.process.wait() != 0:
                raise RuntimeError('Backup encryption failed')
            self.process.stderr.close()
            return {**self.counts, 'files': self.files, 'groups': list(groups)}
        except BaseException:
            self.abort()
            raise

    def abort(self):
        """Stop writing and remove the unfinished file. Safe to call twice."""
        self.stopped = True
        try:
            if self.tar is not None:
                self.tar.close()  # so that the stream does not try to finish itself later, into a closed pipe
        except (OSError, ValueError, tarfile.TarError):
            pass
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait()
        for pipe in (self.process.stdin, self.process.stderr):
            try:
                pipe.close()
            except (OSError, ValueError):
                pass
        Path(self.destination).unlink(missing_ok=True)


class _Whole:
    """A file that always gives as much as was asked for. When the disk fails in the middle, zeros follow: the archive stays readable for
    the other parts, and `problem` says why this file does not count."""

    def __init__(self, stream, name):
        self.stream, self.name, self.problem = stream, name, None

    def read(self, size):
        data = b''
        if not self.problem:
            try:
                data = self.stream.read(size)
            except OSError as error:
                self.problem = error
            if len(data) < size and not self.problem:
                self.problem = RuntimeError('Data changed during backup: ' + self.name)
        return data + bytes(size - len(data))


def _copy(archive, files, selected):
    """The files of one part, with the checks that nothing changed while they were copied."""
    for name, path in selected:
        meta = files[name]
        info = tarfile.TarInfo(name)
        info.uid, info.gid, info.mode = meta['uid'], meta['gid'], meta['mode']
        info.mtime = meta['mtime_ns'] / 1e9
        if meta['type'] == 'directory':
            info.type = tarfile.DIRTYPE
            archive.addfile(info)
        elif meta['type'] == 'link':
            info.type = tarfile.SYMTYPE; info.linkname = meta['target']
            archive.addfile(info)
        else:
            before = path.stat()
            info.size = meta['size']
            with path.open('rb') as stream:
                whole = _Whole(stream, name)
                archive.addfile(info, whole)
            if whole.problem:
                raise whole.problem
            after = path.stat()
            if (before.st_ino, before.st_size, before.st_mtime_ns) != (after.st_ino, after.st_size, after.st_mtime_ns):
                raise RuntimeError('Data changed during backup: ' + name)
            with path.open('rb') as stream:
                if hashlib.file_digest(stream, 'sha256').hexdigest() != meta['sha256']:
                    raise RuntimeError('Data changed during backup: ' + name)
    for name, path in selected:
        meta = files[name]
        if meta['type'] == 'directory' and path.stat().st_mtime_ns != meta['mtime_ns']:
            raise RuntimeError('Directory changed during backup: ' + name)


def write(destination, recipient, manifest, selected):
    """The whole archive in one part (tests and tools that have everything at once)."""
    header = {key: value for key, value in manifest.items() if key != 'files'}
    header.setdefault('parts', [{'name': 'all', 'roots': [root['archive'] for root in manifest['inventory']['roots']]}])
    if len(header['parts']) != 1:
        raise RuntimeError('write() writes one part; use Writer for more')
    writer = Writer(destination, recipient, header)
    writer.add_part(header['parts'][0]['name'], manifest['files'], selected)
    writer.finish()


def _without(header, skipped):
    """The header as if the skipped parts had never been planned. {part: its marker}"""
    gone = {root for part in header['parts'] if part['name'] in skipped for root in part['roots']}
    apps = {slug: marker['reason'] for marker in skipped.values() for slug in marker['apps']}
    inventory = {**header['inventory'], 'roots': [root for root in header['inventory']['roots'] if root['archive'] not in gone],
                 'apps': [slug for slug in header['inventory'].get('apps', []) if slug not in apps],
                 'images': {name: image for name, image in (header['inventory'].get('images') or {}).items() if name.split('/')[0] not in apps},
                 'left_out': {**(header['inventory'].get('left_out') or {}), **apps}}
    if 'changes' in inventory:
        inventory['changes'] = [slug for slug in inventory['changes'] if slug not in apps]
    return {**header, 'inventory': inventory, 'parts': [part for part in header['parts'] if part['name'] not in skipped]}


def _read_json(tar, entry, available, what):
    if not entry.isfile() or entry.size > available:
        raise RuntimeError('Invalid ' + what)
    try:
        value = json.loads(tar.extractfile(entry).read())
    except ValueError:
        raise RuntimeError('Invalid ' + what) from None
    if not isinstance(value, dict):
        raise RuntimeError('Invalid ' + what)
    return value


def extract(archive, destination, key):
    """Links remain manifest entries until root-owned restore applies checked data.

    The archive is read once, in order: the header, then for every part its file list and its files, then the end
    marker. A file that no list has named yet, a file listed twice and anything after the end marker is refused.
    A part with the mark that it was skipped is taken out again, and the manifest does not name it any more.
    """
    process = subprocess.Popen(['age', '-d', '-i', '-', str(archive)], stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    process.stdin.write((key + '\n').encode()); process.stdin.close()
    try:
        destination.mkdir(mode=0o700, parents=True)
        seen = set(); header = None; files = {}; planned = []; finished = None
        part = {}; damaged = ''; skipped = {}; ignored = set()
        available = shutil.disk_usage(destination).free - 256 * 1024**2
        total = 0
        with tarfile.open(fileobj=process.stdout, mode='r|gz') as tar:
            for entry in tar:
                member_name(entry.name)
                if entry.name in seen:
                    raise RuntimeError('Duplicate backup entry')
                seen.add(entry.name)
                if finished is not None:
                    raise RuntimeError('Unlisted backup entry')
                if entry.name == MANIFEST:
                    if header is not None or len(seen) != 1:
                        raise RuntimeError('Invalid backup manifest')
                    header = _read_json(tar, entry, available, 'backup manifest')
                    validate_manifest({**header, 'files': {}})
                    planned = [(item['name'], set(item['roots'])) for item in header['parts']]
                    written = 0
                    continue
                if header is None:
                    raise RuntimeError('Unlisted backup entry')
                if written and entry.name == SKIP.format(written - 1) and part['name'] not in skipped:
                    marker = _read_json(tar, entry, available, 'backup part')
                    if marker.get('name') != part['name'] or part['name'] == 'core' or not isinstance(marker.get('reason'), str) \
                            or not isinstance(marker.get('apps'), list) or not set(marker['apps']) <= set(header['inventory'].get('apps', [])):
                        raise RuntimeError('Invalid backup part')
                    skipped[part['name']], damaged = marker, ''
                    ignored |= seen & set(part['files'])
                    for name in part['files']:
                        del files[name]
                    for root in planned[written - 1][1]:
                        shutil.rmtree(destination / root, ignore_errors=True)
                        if (destination / root).is_file():
                            (destination / root).unlink()
                    continue
                if damaged and entry.name in (PART.format(written), END):
                    raise RuntimeError('Restored checksum mismatch: ' + damaged)
                if entry.name == PART.format(written) and written < len(planned):
                    part = _read_json(tar, entry, available, 'backup part')
                    if part.get('name') != planned[written][0] or not isinstance(part.get('files'), dict) or set(part['files']) & set(files):
                        raise RuntimeError('Invalid backup part')
                    roots = planned[written][1]
                    if any(not any(name == root or name.startswith(root + '/') for root in roots) for name in part['files']):
                        raise RuntimeError('Backup entry is outside its part')
                    validate_manifest({**header, 'files': {**files, **part['files']}})
                    files.update(part['files'])
                    written += 1
                    continue
                if entry.name == END:
                    finished = _read_json(tar, entry, available, 'backup end marker')
                    if written != len(planned) or finished.get('parts') != [name for name, _ in planned]:
                        raise RuntimeError('Incomplete full backup')
                    continue
                if entry.name not in files:
                    raise RuntimeError('Unlisted backup entry')
                meta = files[entry.name]
                target = destination / entry.name
                if meta['type'] == 'link':
                    if not entry.issym() or entry.linkname != meta['target']:
                        raise RuntimeError('Backup link mismatch')
                    continue
                target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                if meta['type'] == 'directory':
                    if not entry.isdir():
                        raise RuntimeError('Backup directory mismatch')
                    target.mkdir(mode=0o700, exist_ok=True)
                else:
                    if not entry.isfile() or entry.size != meta['size']:
                        raise RuntimeError('Backup file mismatch')
                    total += entry.size
                    if total > available:
                        raise RuntimeError('Not enough space to verify and restore the full backup')
                    digest = hashlib.sha256()
                    with target.open('xb') as out:
                        target.chmod(0o600)
                        source = tar.extractfile(entry)
                        for data in iter(lambda: source.read(1024 * 1024), b''):
                            out.write(data); digest.update(data)
                    if digest.hexdigest() != meta['sha256']:
                        damaged = damaged or entry.name  # an error, unless the part is marked as skipped
        while process.stdout.read(1024 * 1024):
            pass
        process.stderr.read()
        if process.wait() != 0:
            raise RuntimeError('Decryption failed; check the recovery key and archive')
        members = set(files) | ignored | {MANIFEST, END} | {PART.format(index) for index in range(len(planned))} | \
            {SKIP.format(index) for index, (name, _) in enumerate(planned) if name in skipped}
        if header is None or finished is None or seen != members:
            raise RuntimeError('Incomplete full backup')
        manifest = {**(_without(header, skipped) if skipped else header), 'files': files, 'groups': finished.get('groups', [])}
        (destination / MANIFEST).write_text(json.dumps(manifest)); (destination / MANIFEST).chmod(0o600)
        verify(destination)
        return manifest
    except BaseException:
        if process.poll() is None:
            process.kill()
        process.wait()
        shutil.rmtree(destination, ignore_errors=True)
        raise
    finally:
        process.stdout.close(); process.stderr.close()


def verify(destination):
    manifest = json.loads((destination / MANIFEST).read_text())
    validate_manifest(manifest)
    actual = {p.relative_to(destination).as_posix() for p in destination.rglob('*') if p.is_file()}
    expected = {name for name, item in manifest['files'].items() if item['type'] == 'file'} | {MANIFEST}
    if actual != expected:
        raise RuntimeError('Staging file list differs from full backup manifest')
    for name, meta in manifest['files'].items():
        path = destination / name
        if path.is_symlink():
            raise RuntimeError('Unsafe staging symbolic link')
        if meta['type'] == 'file':
            with path.open('rb') as stream:
                if path.stat().st_size != meta['size'] or hashlib.file_digest(stream, 'sha256').hexdigest() != meta['sha256']:
                    raise RuntimeError('Staged checksum mismatch: ' + name)
        elif meta['type'] == 'directory' and not path.is_dir():
            raise RuntimeError('Staging directory is missing')
    return manifest
