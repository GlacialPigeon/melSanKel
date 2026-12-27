"""One service alone: a copy of it (`mlsk backup now NAME`), its restore from any backup, and the way back (`mlsk backup undo`).

The other services keep running and keep everything that changed since the backup. A backup is always complete; what comes back is chosen at
the restore: everything of the service, only its data or only its settings. What is replaced is moved aside, never deleted: it goes back by
itself when the service does not start, and by hand until the next full backup.

A copy of one service stays on this server, is counted on its own and never pushes a full backup out."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
from pathlib import Path

import accounts
import app_registry
import backup_changes
import backup_manager as manager
import backup_restore as full
import backup_session
import history
import history_versions
import plugins
import restore_extra
import restore_images
from catalogue import read_env
from interaction import choice
from terminal_format import Progress, blank_line, command_block, heading, status
from terminal_format import output as print

NAME_RE = re.compile(r'^melsankel-(\d{8}T\d{6}Z)-service-([a-z0-9][a-z0-9-]*)\.tar\.gz\.age$')
KEEP, SHOWN = 3, 9
EVERYTHING, DATA, SETTINGS = 'everything', 'data', 'settings'
PASSWORD = re.compile(r'PASSWORD|PASSWD|_PASS$')


def _module(slug):
    return next((module for module in plugins.load('services') if module.ID == slug), None)


def _menu(labels):
    """The position of the answer, from 0."""
    blank_line()
    for number, label in enumerate(labels, 1):
        print(f'  [{number}] {label}')
    blank_line()
    answer = int(choice([str(number) for number in range(1, len(labels) + 1)])) - 1
    blank_line()
    return answer


# --- the copy ---------------------------------------------------------------------------------------------------

def copies(slug, directory):
    """The finished copies of one service, newest first."""
    return sorted((path for path in Path(directory).glob('melsankel-*-service-*.tar.gz.age') if (match := NAME_RE.fullmatch(path.name)) and match[2] == slug
                   and Path(str(path) + '.sha256').is_file()), key=lambda path: path.name, reverse=True)


def backup(host, slug, name):
    """Only this service stops, for as long as it takes to copy it."""
    if not manager.public_path().exists():
        raise RuntimeError('Backups are not set up. Run: mlsk backup configure')
    session = backup_session.Session(manager.root(), only=slug)
    running = {found: parts for found, parts in host.running().items() if found == slug}
    resume = manager.root() / '_lab/backup-resume.json'
    if resume.exists():
        raise RuntimeError('Services from an interrupted backup are not running. Run: sudo mlsk internal backup-recover')
    manager.atomic_text(resume, json.dumps(running, indent=2) + '\n', 0o644)
    archive, failed = None, []
    try:
        if running:
            host.stop([slug])
        for group in session.groups:
            session.write_group(group['name'])
        archive = session.finish()
    except BaseException:
        session.abort()
        raise
    finally:
        failed = host.restart(running)
    if failed:
        raise RuntimeError(f'{name} did not start again after the copy. Run: sudo mlsk internal backup-recover')
    for old in copies(slug, archive.parent)[KEEP:]:
        old.unlink()
        Path(str(old) + '.sha256').unlink(missing_ok=True)
    status('', f'{name} is backed up. The other services kept running', 'success')
    return archive


# --- which part of a service -------------------------------------------------------------------------------------

def is_setting(slug, relative, directory):
    """`relative`: the path below the folder of the service. Files beside compose.yaml are settings, and the folders that the service names."""
    first, *deeper = Path(relative).parts
    return first in getattr(_module(slug), 'SETTINGS', ()) or not deeper and not directory


def _wanted(slug, relative, directory, part):
    return part == EVERYTHING or is_setting(slug, relative, directory) == (part == SETTINGS)


def selection(manifest, slug, part):
    """The files of the backup that come back, with the folder of the service itself."""
    found = {}
    for name, meta in manifest['files'].items():
        if name == slug:
            found[name] = meta
        elif name.startswith(slug + '/') and _wanted(slug, name[len(slug) + 1:], meta['type'] == 'directory', part):
            found[name] = meta
    return found


def parts_of(manifest, slug):
    """Which parts a person can choose: with only one kind of files there is nothing to choose."""
    several = len(selection(manifest, slug, DATA)) > 1 and len(selection(manifest, slug, SETTINGS)) > 1
    return (EVERYTHING, DATA, SETTINGS) if several else (EVERYTHING,)


def why_only_everything(manifest, content, root, slug):
    """Data and settings of different times do not always fit together. The reason, or ''."""
    images = manifest['inventory'].get('images') or {}
    if any(digest and not restore_images.present(image, digest) for image, digest in restore_images.needed(Path(root) / slug, slug, images)):
        return 'the program was updated'
    old, new = (read_env(folder / slug / '.env') if (folder / slug / '.env').is_file() else {} for folder in (Path(content), Path(root)))
    if any(old.get(key) != new.get(key) for key in {*old, *new} if PASSWORD.search(key)):
        return 'a password was changed'
    return ''


# --- the restore -------------------------------------------------------------------------------------------------

def undo_folder():
    return manager.root() / '_lab/service-undo'


def forget_undo():
    """After a full backup the way back ends: that backup holds the state from now on."""
    shutil.rmtree(undo_folder(), ignore_errors=True)


def _move(source, target, wanted):
    """Move the chosen children of a folder. Folders are moved whole, so nothing is copied and it takes no space."""
    target.mkdir(mode=0o700, parents=True, exist_ok=True)
    for child in sorted(source.iterdir()):
        if wanted(child.name, child.is_dir() and not child.is_symlink()):
            shutil.move(str(child), str(target / child.name))


def _back(folder, aside, wanted, changed):
    """Put back what was moved aside, in place of what is there now."""
    for child in list(folder.iterdir()):
        directory = child.is_dir() and not child.is_symlink()
        if wanted(child.name, directory):
            shutil.rmtree(child) if directory else child.unlink()
    _move(aside / 'files', folder, lambda _name, _directory: True)
    for target, kept, inside in reversed(changed):
        restore_extra._undo(Path(target), Path(kept) if kept else None, inside)


def _start(host, slug):
    host.up([slug])
    if not host.healthy([slug]):
        raise RuntimeError('it is not healthy')
    after = getattr(_module(slug), 'after_restore', None)
    if after:
        after(host)


def replace(host, manifest, content, slug, name, part, when, documents=None):
    """Stop the service, put the chosen part in place, start it. When it does not run, everything is as it was."""
    root, stamp = manager.root(), time.strftime('%Y%m%dT%H%M%S')
    folder, images = root / slug, manifest['inventory'].get('images') or {}
    if part != DATA:
        restore_images.fetch_all(content, [slug], images, host.platform(), core=[slug])
    aside, changed = root / '_lab' / ('service-undo-' + stamp), []
    folder.mkdir(mode=0o700, exist_ok=True)  # gone after a restore from a backup that did not have this service
    wanted = lambda child, directory: _wanted(slug, child, directory, part)
    host.stop([slug])  # when it does not stop, nothing was changed
    try:
        _move(folder, aside / 'files', wanted)
        full._put(content, {'files': selection(manifest, slug, part)}, {'archive': slug}, folder)
        if documents:
            for child in list(folder.iterdir()):
                shutil.rmtree(child) if child.is_dir() and not child.is_symlink() else child.unlink()
            _move(documents, folder, lambda _name, _directory: True)
        if part != SETTINGS and slug in restore_extra.roots_of(manifest) and app_registry.is_user_app(_entry(slug)):
            host.create(slug)
            restore_extra.put_back(manifest, content, slug, app_registry.project_name(slug), full._put, aside / 'extra', stamp, set(), changed)
        _start(host, slug)
    except BaseException as error:
        full.stop_if_possible(host, [slug])
        _back(folder, aside, wanted, changed)
        shutil.rmtree(aside, ignore_errors=True)
        host.up([slug])
        if isinstance(error, Exception):
            raise RuntimeError(f'{name} was not restored, it runs as before: {error}') from None
        raise
    note = {'slug': slug, 'name': name, 'part': part, 'backup': when, 'time': time.time(), 'changed': [[str(a), str(b) if b else None, c] for a, b, c in changed]}
    manager.atomic_text(aside / 'undo.json', json.dumps(note, indent=2) + '\n')
    forget_undo()
    # The way back names its own folder, so the folder gets its final place before the note is written for good.
    note['changed'] = [[a, b.replace(str(aside), str(undo_folder()), 1) if b else None, c] for a, b, c in note['changed']]
    aside.rename(undo_folder())
    manager.atomic_text(undo_folder() / 'undo.json', json.dumps(note, indent=2) + '\n')


def _entry(slug):
    return next((entry for entry in json.loads((manager.root() / '_lab/apps.json').read_text()) if entry['slug'] == slug), None)


def services():
    """[(slug, name)] of what is installed, as in `mlsk list`."""
    return [(entry['slug'], entry['name']) for entry in json.loads((manager.root() / '_lab/apps.json').read_text())
            if not app_registry.is_user_app(entry) or entry['deployment'] == 'deployed']


def _choose_backup(slug):
    """The newest backups on this server that can hold the service, or one of the copies of it."""
    directory = manager.staging_directory()
    found = sorted([*(directory / name for name in manager.finished_archives(directory)), *copies(slug, directory)], key=lambda path: path.name, reverse=True)
    if not found:
        raise RuntimeError('There is no backup on this server. Give the backup file: sudo mlsk backup restore PATH')
    print('  From which backup?')
    shown = found[:SHOWN]
    return shown[_menu([when_made(path.name) + ('  only this service' if NAME_RE.fullmatch(path.name) else '') for path in shown])]


def when_made(name):
    match = NAME_RE.fullmatch(name)
    if match:
        return manager.archive_time(f'melsankel-{match[1]}-full.tar.gz.age')
    return manager.archive_time(name) if manager.ARCHIVE_RE.fullmatch(name) else name


def restore(host, archive=None, *, ask_key=None):
    """The guided restore of one service. `archive`: the file that the person named; a copy of one service names the service too."""
    listed = services()
    copy_of = NAME_RE.fullmatch(archive.name) if archive else None
    if copy_of:
        slug = copy_of[2]
    else:
        print('  Which one?')
        slug = listed[_menu([name for _, name in listed])][0]
    name = dict(listed).get(slug)
    if not name:
        raise RuntimeError(f'{slug} is not installed on this server, so it cannot be restored alone')
    if not archive and backup_changes.services([slug]):
        return _restore_from_store(host, slug, name)
    archive = archive or _choose_backup(slug)
    manager.verify_checksum(archive)
    staging = manager.root() / '_lab/staging' / ('service-' + time.strftime('%Y%m%dT%H%M%S'))
    staging.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        manifest = full.extract_checked(archive, staging / 'content', ask_key)
        content = staging / 'content'
        difference = full.mismatches(manifest['host'], manager.host_facts())
        if difference:
            raise RuntimeError(full.refusal(difference, full.advice(difference)))
        if slug not in manifest['inventory'].get('apps', []) or slug not in manifest['files']:
            older = manager.last_with(slug)
            raise RuntimeError(f'This backup does not hold {name}' + (f'. The backup from {manager.archive_time(older)} does' if older and older != archive.name else ''))
        blank_line()
        documents = None
        if slug in manifest['inventory'].get('changes', []):
            missing = backup_changes.fetch_for(manifest, content, backup_changes.stamp_of(archive.name), archive.parent, staging / 'changes')
            if missing:
                raise RuntimeError(f'The {backup_changes.names()[slug][1]} of {name} for this backup were not found' + (f': {missing[slug]}' if missing[slug] else ''))
            documents = staging / 'changes' / slug
            blank_line()
        available, part = (EVERYTHING,) if documents else parts_of(manifest, slug), EVERYTHING
        if len(available) > 1:
            print('  Which part?')
            part = available[_menu(['Everything of this service', 'Only its data', 'Only its settings'])]
        reason = why_only_everything(manifest, content, manager.root(), slug) if part != EVERYTHING else ''
        if reason:
            status('', f'Only everything of {name} can be restored from this backup: {reason} since then', 'warning')
            part = EVERYTHING
            blank_line()
        when = when_made(archive.name)
        stamp = manifest['created']
        again = {} if part == SETTINGS else accounts.lost_after(manager.root(), stamp, slug)
        _agree(name, when, again)
        replace(host, manifest, content, slug, name, part, when, documents)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    _restored(name, slug, stamp, again, accounts_too=part != SETTINGS)


def _agree(name, when, again):
    print(f'  {name} goes back to {when}. What changed in it since then is lost. The other services stay as they are.')
    full.access_again(again)
    if _menu(['Restore it', 'Cancel']):
        raise RuntimeError('Nothing was changed.')


def _restore_from_store(host, slug, name):
    """A big service has its copies outside the archives, and they go further back. The recovery key is not needed on this server."""
    found, said = {}, []
    for place in manager.selected():
        try:
            store = backup_changes.store(place)
            for item in store.copies(slug) if store.exists() else ():
                found.setdefault(item['stamp'], (store, item['id']))
        except (OSError, RuntimeError, ValueError) as error:
            said.append(str(error))
    if not found:
        raise RuntimeError(f'There is no backup of {name}' + (': ' + '; '.join(said) if said else ''))
    print('  From which backup?')
    stamps = sorted(found, reverse=True)
    dates = {stamp: manager.archive_time(f'melsankel-{stamp}-full.tar.gz.age') for stamp in stamps}
    stamp = stamps[_menu([dates[stamp] for stamp in stamps])]
    again = accounts.lost_after(manager.root(), stamp, slug)
    _agree(name, dates[stamp], again)
    staging = manager.root() / '_lab/staging' / ('service-' + time.strftime('%Y%m%dT%H%M%S'))
    try:
        store, copy_id = found[stamp]
        with Progress(f'Bringing the backup of {name}') as progress:
            store.fetch(copy_id, staging / slug)
            progress.done(True, f'Brought the backup of {name}')
        # The Compose file in the copy names the exact images, so nothing else is needed.
        restore_images.fetch_all(staging, [slug], {}, host.platform(), core=[slug])
        replace(host, {'files': {}, 'inventory': {'roots': []}}, staging, slug, name, EVERYTHING, dates[stamp], staging / slug)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    _restored(name, slug, stamp, again)


def _people(name, slug, stamp, again=None):
    """The accounts in this service are older than the list of people now."""
    changed = accounts.restored(manager.root(), stamp, slug)
    full.access_again(again, restored=True)
    if changed and not again:
        blank_line()
        print(f'  The accounts in {name} are older than your list of people. Bring them up to date with: mlsk people apply')


def _restored(name, slug, stamp, again, accounts_too=True):
    status('', f'{name} is restored', 'success')
    history.restored(manager.root(), stamp, slug, name)
    print('  Something is wrong? Bring back what was there before:')
    blank_line()
    command_block('sudo mlsk backup undo')
    if accounts_too:
        _people(name, slug, stamp, again)


def undo(host):
    """Back to the moment before the last restore of one service."""
    folder = undo_folder()
    try:
        note = json.loads((folder / 'undo.json').read_text())
    except (OSError, ValueError):
        raise RuntimeError('There is nothing to bring back. This works after the restore of one service, until the next full backup.') from None
    slug, name = note['slug'], note['name']
    heading('UNDO A RESTORE')
    print(f"  {name} goes back to what it was before the restore. What changed in it since the restore is lost.")
    if _menu(['Bring it back', 'Cancel']):
        raise RuntimeError('Nothing was changed.')
    host.stop([slug])
    _back(manager.root() / slug, folder, lambda child, directory: _wanted(slug, child, directory, note['part']), note['changed'])
    forget_undo()
    history.add('service.restore_undone', root=manager.root(), id=slug, name=name)
    try:
        _start(host, slug)
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        raise RuntimeError(f'{name} is back as it was, but it does not run: {error}. Look at: mlsk logs {slug}') from None
    finally:
        history_versions.look_quietly(manager.root(), tell=False, only=slug)
    status('', f'{name} is back as it was before the restore', 'success')
    if note['part'] != SETTINGS:
        _people(name, slug, time.strftime('%Y%m%dT%H%M%SZ', time.gmtime(note['time'])))
