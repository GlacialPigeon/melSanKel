"""Replace all data from a full backup (`mlsk backup restore`) and change the recovery key (`mlsk backup rotate-key`).

Restore (40.5, 40.6, 40.7): a clean installation of the same system, domain, user and LAN IP, then one command.
The archive is checked and decrypted first, the device is compared with the manifest, and only then do the services
stop. Existing data is moved aside, not deleted, and goes back by itself if the restored services are not healthy.
Tailscale is not part of an archive: after a restore the device signs in again.
"""
import plugins
import base64
import contextlib
import json
import os
import pwd
import shutil
import subprocess
import tarfile
import time
from pathlib import Path

import access
import accounts
import app_registry
import backup_archive
import backup_changes
import backup_inventory
import backup_manager as manager
import backup_restore_missing as missing
import backup_settings as rules
import change_journal
import extras
import history
import restore_extra
import restore_images
from interaction import ask, choice
from terminal_format import blank_line, columns, command_block, heading, name_list, status
from terminal_format import output as print

LABELS = {'os_id': 'System', 'domain': 'Domain', 'username': 'User', 'uid': 'User id', 'lan_ip': 'Address'}

# The data of an archive is the same on every architecture (40.6); the rest has to be equal.
MUST_MATCH = ('os_id', 'domain', 'username', 'uid', 'lan_ip')


# Services that stop before the others (AutoKuma, so that it does not report the stop of the rest).
_STOP_FIRST = {m.ID for m in plugins.load('services') if getattr(m, 'STOP_FIRST', False)}


def mismatches(archived, here):
    """What differs between the backup and this server: [(what, in the backup, here)]."""
    return [(LABELS[field], str(archived.get(field) or 'unknown'), str(here.get(field) or 'unknown'))
            for field in MUST_MATCH if archived.get(field) != here.get(field)]


def advice(different):
    found, hints = {label for label, _, _ in different}, []
    if 'Address' in found:
        hints.append('The server needs its old address before the installation: remove melSanKel, reserve the address in your router for this server, '
                     'restart the server and install again.')
    if found & {'System', 'Domain', 'User', 'User id'}:
        hints.append('Install on the same system, with the same domain and user as before.')
    return hints


def refusal(different, hints):
    """The whole message about a backup of another server."""
    width = max(len(label) for label, _, _ in different)
    return '\n'.join(['This server does not match the backup, nothing was changed:',
                      *(f'  {label:{width}}  {old} in the backup, {new} here' for label, old, new in different), *hints])


def key_shape(value):
    try:
        manager.recipient(value)
    except (ValueError, subprocess.CalledProcessError):
        return 'this is not a recovery key. It starts with AGE-SECRET-KEY-1.'
    return None


def extract_checked(archive, staging, ask_key=None):
    """Decrypt into `staging` and return the manifest. After three keys that do not fit the person chooses whether to go on (rule 12);
    with an `ask_key` of the caller the third one is the last."""
    asked = ask_key or (lambda: ask('recovery key', secret=True, check=key_shape))
    while True:
        for _ in range(3):
            key = asked()
            try:
                return backup_archive.extract(archive, staging, key)
            except (tarfile.ReadError, subprocess.CalledProcessError):
                pass
            except RuntimeError as exc:
                if 'Decryption failed' not in str(exc):
                    raise
            finally:
                key = ''
            status('', 'This key does not open the backup', 'error')
        if ask_key is None:
            blank_line()
            print('  A backup opens only with the key that was valid when it was made. An older backup may need an older key.')
            blank_line()
            print('  [1] Try again')
            print('  [2] Cancel')
            blank_line()
            if choice() == '1':
                blank_line()
                continue
        raise RuntimeError('The backup was not opened. Nothing was changed.')


def _restore_meta(path, meta):
    os.chown(path, meta['uid'], meta['gid'], follow_symlinks=False)
    if meta['type'] != 'link':
        os.chmod(path, meta['mode'])
        for name, value in meta.get('xattrs', {}).items():
            os.setxattr(path, name, base64.b64decode(value))
        os.utime(path, ns=(meta['mtime_ns'], meta['mtime_ns']))


def _targets(manifest, root):
    """(item, target) for every folder and control file that is replaced. Unknown or unsafe roots refuse the restore."""
    apps = set(manifest['inventory'].get('apps', []))
    found = []
    for item in manifest['inventory']['roots']:
        name, target = item['archive'], Path(item['source'])
        if item['kind'] == 'config':
            continue
        if item['kind'] == 'control':
            if target.parent != root / '_lab' or target.name not in backup_inventory.CONTROL_FILES:
                raise RuntimeError('The backup holds an unexpected control file: ' + name)
        elif item['kind'] == 'volume' or name.startswith('_external/'):
            continue  # data of one application outside its folder: restore_extra puts it back
        elif name not in apps or target != root / name:
            raise RuntimeError('The backup holds an unexpected folder: ' + name)
        found.append((item, target))
    return found


def _put(content, manifest, item, target):
    """Copy one root from the decrypted folder to its place, with owner, mode and time as they were."""
    name = item['archive']
    files = {p: m for p, m in manifest['files'].items() if p == name or p.startswith(name + '/')}
    for archive_name, meta in sorted(files.items(), key=lambda value: (len(Path(value[0]).parts), value[0])):
        relative = Path(archive_name).relative_to(name)
        destination = target / relative if relative.parts else target
        destination.parent.mkdir(parents=True, exist_ok=True)
        if meta['type'] == 'directory':
            destination.mkdir(exist_ok=True)
        elif meta['type'] == 'link':
            destination.symlink_to(meta['target'])
        else:
            with (content / archive_name).open('rb') as source, destination.open('xb') as out:
                shutil.copyfileobj(source, out)
                out.flush()
                os.fsync(out.fileno())
    for archive_name, meta in sorted(files.items(), key=lambda value: len(Path(value[0]).parts), reverse=True):
        relative = Path(archive_name).relative_to(name)
        _restore_meta(target / relative if relative.parts else target, meta)


def replace_data(manifest, content, root, previous, skip=()):
    """Move what is there aside and put the archive in its place. Returns the list of (target, aside) moves."""
    moved = []
    try:
        for item, target in _targets(manifest, root):
            if item['archive'] in skip:
                continue
            aside = previous / item['archive']
            aside.parent.mkdir(parents=True, exist_ok=True)
            if target.exists() or target.is_symlink():
                shutil.move(str(target), str(aside))
                moved.append((target, aside))
            else:
                moved.append((target, None))
            _put(content, manifest, item, target)
            if aside.is_file() and target.name in history.NAMES:
                history.join(aside, target)
    except BaseException:
        undo(moved)
        raise
    return moved


def record_ownership(manifest, root):
    """Tell the journal about the new folders, so that the removal still knows them as part of melSanKel.

    A restore replaces every folder, and the journal knows a folder by its identity on the disk. Without this the
    removal would leave the data behind and call our containers foreign (found on a test VM).
    """
    if Path(root).resolve() != change_journal.MANAGED_ROOT:
        return
    try:
        for item, target in _targets(manifest, root):
            if item['kind'] != 'control' and target.is_dir():
                change_journal.reseal_managed_dir(str(target))
    except (OSError, RuntimeError, ValueError) as exc:
        status('  !', f'The restored folders were not recorded ({exc}). Before you uninstall melSanKel, run the restore again.', 'warning')


def adopt_disks(root):
    """The restored settings name the disks of the old installation by their identity. On a newly installed system the same
    places are on a new file system, and every backup would refuse to run. So they are accepted as they are here.

    The data was just written by this restore: the next backup notes its disk again. The local backup folder is accepted
    only on the same mount point: when its own disk is not connected, the system disk must not take its place.
    """
    (Path(root) / '_lab/data-mounts.json').unlink(missing_ok=True)
    try:
        data = manager.settings()
    except (OSError, RuntimeError):
        return  # the archive holds no usable backup settings; `finish` says that the schedule was not set up
    local = data.get('local')
    if not local:
        return
    path = Path(local['path'])
    try:
        here = backup_inventory.mount_identity(path)
        if here['target'] != local['mount'].get('target'):
            raise RuntimeError('The disk of the local backups is not connected')
        backup_inventory.check_expected_mount(path, here)
        account = pwd.getpwnam(manager.configured()['system']['username'])
        missing_folders = []
        folder = path
        while not folder.exists():
            missing_folders.append(folder)
            folder = folder.parent
        for folder in reversed(missing_folders):
            folder.mkdir(mode=0o700)
            os.chown(folder, account.pw_uid, account.pw_gid)
        if here != local['mount']:
            local['mount'] = here
            target = manager.settings_path()
            manager.atomic_text(target, rules.dump(data), 0o644)
            os.chown(target, account.pw_uid, account.pw_gid)
    except (OSError, RuntimeError, KeyError, subprocess.CalledProcessError) as exc:
        status('  !', f'The local backup folder {path} cannot be used here: {exc}. Connect its disk, or choose another folder with: '
                      'mlsk backup configure', 'warning')


def undo(moved):
    """Put back what was moved aside. What cannot be put back stays aside (`_all_back`) and keeps nothing else away."""
    for target, aside in reversed(moved):
        with contextlib.suppress(OSError):
            if target.is_dir() and not target.is_symlink():
                shutil.rmtree(target, ignore_errors=True)
            else:
                target.unlink(missing_ok=True)
            if aside is not None and os.path.lexists(aside) and not os.path.lexists(target):
                shutil.move(str(aside), str(target))


def _all_back(previous):
    """Whether nothing is left of what was moved aside; only then its folder goes."""
    if any(path.is_symlink() or not path.is_dir() for path in previous.rglob('*')):
        return False
    shutil.rmtree(previous, ignore_errors=True)
    return True


def default_archive(folder=None):
    """The newest archive of the saved local folder, offered when no path is given (43.1)."""
    try:
        return manager.latest()
    except (OSError, RuntimeError):
        return None


def access_again(people, restored=False):
    """People who left after the backup was made have their access again with it. Shown before the restore and at its end. {id: name}"""
    if not people:
        return
    names = list(people.values())
    if restored:
        for identifier, name in people.items():
            history.add('account.back', root=manager.root(), id=identifier, name=name)
    who = names[0] if len(names) == 1 else ', '.join(names[:-1]) + ' and ' + names[-1]
    blank_line()
    if restored:
        status('', f'{who} {"has" if len(names) == 1 else "have"} access again, because the backup is older. Take it away:', 'warning')
    else:
        status('', f'{who} lost access after this backup was made. The restore gives it back. Take it away again afterwards:', 'warning')
    blank_line()
    command_block(*(f'mlsk people remove "{name}"' for name in names))


def restore(host, archive_path, *, ask_key=None, confirm_word=None):
    """The restore on an installed melSanKel (`sudo mlsk backup restore`). For `host` see `replace`."""
    root = manager.root()
    archive = Path(archive_path).expanduser().absolute()
    if not archive.is_file():
        raise RuntimeError('There is no file ' + str(archive))
    manager.verify_checksum(archive)
    stamp = time.strftime('%Y%m%dT%H%M%S')
    staging = root / '_lab' / 'staging' / ('restore-' + stamp)
    staging.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    heading('RESTORE FROM A BACKUP')
    print('  The backup is opened and checked first. Nothing is stopped or changed yet.')
    blank_line()
    try:
        manifest = extract_checked(archive, staging / 'content', ask_key)
        content = staging / 'content'
        if manifest.get('only'):
            raise RuntimeError('This is the copy of one service, not a full backup. Its file name must not be changed.')
        here = manager.host_facts()
        difference = mismatches(manifest['host'], here)
        if difference:
            raise RuntimeError(refusal(difference, advice(difference)))
        _targets(manifest, root)
        restore_extra.roots_of(manifest)
        apps = manifest['inventory'].get('apps', [])
        known = app_registry.names(content)
        blank_line()
        columns([('Backup', manager.archive_time(archive.name) if manager.ARCHIVE_RE.fullmatch(archive.name) else archive.name), (' ', archive.name),
                 ('Services', name_list(sorted((known.get(slug, slug) for slug in apps), key=str.casefold)))])
        incomplete = missing.find(manifest)
        lines = missing.left_lines(manifest, known) + missing.notice_lines(incomplete, known)
        if lines:
            blank_line()
        for line in lines:
            print(line)
        again = accounts.lost_after(root, manifest['created'])
        access_again(again)
        blank_line()
        print('  This replaces all data of the services, the accounts, passwords and backup settings with those of the backup.')
        print('  The recovery key of that time applies again. All services stop meanwhile, Pi-hole included.')
        blank_line()
        word = (confirm_word or (lambda: ask('type RESTORE to continue (Enter cancels)', optional=True, check=restore_word)))()
        if word != 'RESTORE':
            raise RuntimeError('Nothing was changed.')
        replace(host, manifest, content, root, archive.name, stamp, beside=archive.parent)
        history.restored(root, manifest['created'])
        access_again(again, restored=True)
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def applications(content):
    """(core services, user applications that ran, user applications that did not) of an unpacked backup, by its registry."""
    apps = json.loads((Path(content) / '_lab/apps.json').read_text())
    wanted = None
    if (Path(content) / '_lab/app-intent.json').is_file():
        wanted = json.loads((Path(content) / '_lab/app-intent.json').read_text())
    core, running, stopped = [], [], []
    for entry in apps:
        if not app_registry.is_user_app(entry):
            core.append(entry['slug'])
        elif entry['deployment'] == 'deployed' and (wanted is None or wanted.get(entry['slug']) is True):
            running.append(entry['slug'])
        else:
            stopped.append(entry['slug'])
    return core, running, stopped


def _bring_documents(manifest, content, root, name, stamp, beside):
    """(folder, services that stay without their data). Everything is here before a service stops."""
    folder = root / '_lab/staging' / ('changes-' + stamp)
    if not manifest['inventory'].get('changes'):
        return folder, set()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    while True:
        missing_ones = backup_changes.fetch_for(manifest, content, backup_changes.stamp_of(name), beside, folder)
        if not missing_ones:
            return folder, set()
        for slug, why in missing_ones.items():
            label, keeps = backup_changes.names().get(slug, (slug, 'data'))
            status('', f'The {keeps} of {label} were not found' + (f': {why}' if why else ''), 'warning')
        blank_line()
        print('  They are in the folder restic, in the same place as the backups. Connect that disk or device first.')
        blank_line()
        print('  [1] Try again')
        print('  [2] Restore everything else, without them')
        print('  [3] Cancel')
        blank_line()
        picked = choice(('1', '2', '3'))
        blank_line()
        if picked == '2':
            return folder, set(missing_ones)
        if picked == '3':
            raise RuntimeError('Nothing was changed.')


def replace(host, manifest, content, root, name, stamp, new_device=False, beside=None):
    """The documents of the big services are brought first, then everything is replaced (`_replace`)."""
    documents, without = _bring_documents(manifest, content, root, name, stamp, beside)
    try:
        return _replace(host, manifest, content, root, name, stamp, new_device, documents, without)
    finally:
        shutil.rmtree(documents, ignore_errors=True)


def _replace(host, manifest, content, root, name, stamp, new_device, documents, without):
    """Stop, put the data of the backup in place and start. `host` provides running(), stop(), up(), healthy(), create().

    The core comes first and as a whole: when it does not run, everything goes back to what it was. After it every user
    application on its own: one that cannot start is named at the end and stops nothing else.
    """
    apps = manifest['inventory'].get('apps', [])
    incomplete = missing.find(manifest)
    core, running_apps, stopped_apps = ([slug for slug in group if slug in apps] for group in applications(content))
    big = [slug for slug in manifest['inventory'].get('changes') or [] if slug in apps]
    # An extra service is no reason to undo a restore: it starts after the core, like an application.
    optional = {module.ID for module in extras.modules()}
    core, late = [slug for slug in core if slug not in optional], [slug for slug in core if slug in optional]
    stays = () if new_device else without  # a server that has the service keeps what is there
    started = [slug for slug in running_apps if slug not in incomplete]
    extra = restore_extra.roots_of(manifest)
    running = host.running()
    blank_line()
    failed = restore_images.fetch_all(content, [*core, *late, *started, *(slug for slug in stopped_apps if slug in extra)],
                                      manifest['inventory'].get('images') or {}, host.platform(), core=core,
                                      notice=lambda: _missing_programs(running))
    previous = root / '_lab' / ('restore-previous-' + stamp)
    _notice(host, 'info', 'Restore starting',
            f'All data is replaced with the backup {name}.\nAll services stop now, Pi-hole too. You get a message when it is done.')
    moved = []
    try:
        host.stop(sorted(running, key=lambda slug: 0 if slug in _STOP_FIRST else 1))
        moved = replace_data(manifest, content, root, previous, stays)
        for slug in big:
            if slug not in without:
                backup_changes.put(documents / slug, root / slug)
        missing.mark_prepared(root, incomplete)
        host.up(core)
        if not host.healthy(core):
            raise RuntimeError('The restored services are not healthy.')
    except BaseException as exc:
        stop_if_possible(host, core)
        undo(moved)
        back = 'the previous data is back in place' if _all_back(previous) else f'not all previous data is back, the rest is in {previous}'
        known = app_registry.names(root)
        down = app_registry.spoken(bring_back(host, sorted(running), known), known)
        _notice(host, 'critical', 'Restore failed',
                ('The data from before is back and the services run again.' if not down and not previous.exists() else
                 ('Not all data from before is back.' if previous.exists() else 'The data from before is back.') + (f' Not running: {down}.' if down else ''))
                + '\nThe reason is in the terminal where the restore was started.')
        if isinstance(exc, Exception):
            raise RuntimeError(f'The restore failed and {back}: {exc}') from None
        raise
    notes, done = [], set()
    known = app_registry.names(content)
    for slug in [*started, *stopped_apps]:
        if slug in extra and slug not in incomplete and slug not in failed:
            try:
                host.create(slug)
                notes += restore_extra.put_back(manifest, content, slug, app_registry.project_name(slug), _put, previous, stamp, done)
            except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as exc:
                failed[slug] = f'its data outside the folder was not restored: {exc}'
                missing.mark_prepared(root, {slug: []})
                continue
        if slug in started and slug not in failed:
            try:
                host.up([slug])
            except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
                failed[slug] = 'it did not start: ' + str(exc).splitlines()[0]
    for slug in late:
        if slug in without and slug not in stays:
            failed[slug] = f"its {backup_changes.names()[slug][1]} were not found"
        elif slug not in failed:
            try:
                host.up([slug])
            except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
                failed[slug] = 'it did not start: ' + str(exc).splitlines()[0]
    # What ran here and is not in the backup stopped with the others. Its folder was not touched, so it goes on.
    here = app_registry.names(root)
    for slug in sorted(set(running) - set(apps)):
        if slug in here and (root / slug / 'compose.yaml').is_file():
            try:
                host.up([slug])
            except manager.FAILS as exc:
                failed[slug] = 'it did not start: ' + (str(exc).splitlines() or [''])[0]
    record_ownership(manifest, root)
    adopt_disks(root)
    shutil.rmtree(previous, ignore_errors=True)
    _end_maintenance(host)
    manager.atomic_text(manager.verified_marker(), 'verified\n', 0o644)
    status('  ✓', 'The data is restored and the core services are running', 'success')
    for line in notes:
        print('  ' + line)
    for slug, why in sorted(failed.items()):
        status('  !', f'{known.get(slug, slug)} is not running: {why}', 'warning')
    if failed:
        blank_line()
        print('  Everything else is restored. When the cause is gone, start it with:')
        blank_line()
        command_block(*(f'mlsk start {slug}' for slug in sorted(failed)))
        blank_line()
        print('  If its data was not restored, run the restore again.')
    names = app_registry.spoken(sorted(failed), known)
    _notice(host, 'warning' if failed else 'info', 'Restore finished',
            'All data is back and the services run.' if not failed
            else f'The core services run again. Not running: {names}.\nThe reason is in the terminal where the restore was started.')
    finish(host, new_device)
    return failed


def stop_if_possible(host, slugs):
    """Before the data from before comes back. What the restore has put there can be so broken that it does not even stop."""
    try:
        host.stop(slugs)
    except manager.FAILS:
        for slug in slugs:
            with contextlib.suppress(*manager.FAILS):
                host.stop([slug])


def bring_back(host, slugs, known):
    """Start what ran before. One service that does not start keeps no other one away; returns those that do not run."""
    try:
        host.up(slugs)
        return []
    except manager.FAILS:
        pass
    down = []
    for slug in slugs:
        try:
            host.up([slug])
        except manager.FAILS as error:
            status('', f'{known.get(slug, slug)} did not start: {(str(error).splitlines() or [""])[0]}', 'error')
            down.append(slug)
    return down


def _missing_programs(running):
    """Before the first download: why it takes a while, and that nothing has stopped yet (on a new server nothing runs)."""
    print('  Some programs are missing on this server and are downloaded first.' + (' Your services keep running meanwhile.' if running else ''))
    blank_line()


def _end_maintenance(host):
    """End the maintenance window that came back with the Uptime Kuma data.

    Uptime Kuma is copied while the window of the backup is open, so every restored copy has it. Left open, it would
    keep all monitors in maintenance and no alert would ever go out (found on a test VM). The restore never fails here.
    """
    end = getattr(host, 'maintenance', None)
    if end is None:
        return
    try:
        end(False)
    except Exception:
        status('  !', 'The Uptime Kuma maintenance window could not be ended. End it in Uptime Kuma under Maintenance.', 'warning')


def _notice(host, level, title, body):
    """One message about the restore. The restore never fails because a message did not go out."""
    send = getattr(host, 'notify', None)
    if send is None:
        return
    try:
        send(level, title, body)
    except Exception:
        pass


def uses_tailscale() -> bool:
    try:
        return access.uses(manager.configured(), 'tailscale')
    except (OSError, RuntimeError, ValueError, KeyError):
        return False


def tailscale_signed_in(run=subprocess.run) -> bool:
    """True while this device is signed in to Tailscale. A restore does not touch Tailscale, so on the same device it stays so."""
    try:
        result = run(['tailscale', 'status', '--json'], capture_output=True, text=True, timeout=15)
        return json.loads(result.stdout or '{}').get('BackendState') == 'Running'
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def finish(host, new_device=False):
    from backup_timer import apply, write_monitor
    bot = getattr(host, 'telegram_bot', None)
    try:
        if bot is not None and bot():
            status('  ✓', 'The Telegram bot is on, as it was in the backup', 'success')
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as exc:
        status('', f'The Telegram bot was not started: {exc}. Start it with:', 'warning')
        command_block('sudo mlsk telegram bot enable')
    try:
        data = manager.settings()
        write_monitor(data)
        apply()
        status('  ✓', 'The backup schedule is set up again', 'success')
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as exc:
        status('', f'The backup schedule was not set up again: {exc}. Set it up with:', 'warning')
        command_block('sudo mlsk backup timer')
    names = getattr(host, 'names', None)
    try:
        if names is not None and names():
            status('  ✓', 'The names of your services lead to this server', 'success')
    except (OSError, RuntimeError, ValueError, SystemExit, subprocess.CalledProcessError) as exc:
        status('', f'The names of your services were not checked: {exc}. Try it again with:', 'warning')
        command_block('mlsk repair proxy')
    if new_device:
        return  # scripts/restore.sh goes on
    blank_line()
    signed_in = not uses_tailscale() or tailscale_signed_in()
    print('  Now check everything and make a new backup:' if signed_in else '  Now sign in to Tailscale, check everything and make a new backup:')
    blank_line()
    command_block(*(() if signed_in else ('sudo tailscale up',)), 'mlsk doctor', 'sudo mlsk backup now')


# --- Key rotation -------------------------------------------------------------------------------

def restore_word(value):
    return None if value == 'RESTORE' else 'the answer was not RESTORE.'


def _rotate_word(value):
    return None if value == 'ROTATE' else 'the answer was not ROTATE.'


def rotate_key(host, *, create_key, confirm_word=None, run=None):
    """A new recovery key. The old copies go only after the new backup is verified everywhere (40.5 b, 43.2 point 6)."""
    import backup_run
    run = run or backup_run.run
    data = manager.settings()
    names = rules.selected(data)
    if not names:
        raise RuntimeError('There is no backup destination. Add one with: mlsk backup configure')
    down = [rules.LABELS[name] for name in names if not manager.reachable(name)]
    if down:
        raise RuntimeError(f"{', '.join(down)} cannot be reached. Fix the connection, or remove that destination first with: mlsk backup configure")
    heading('CHANGE THE RECOVERY KEY')
    print('  Use this when the key is lost or someone else may know it.')
    blank_line()
    print('  1. You get a new key and save it')
    print('  2. A new full backup is made with it, all services stop for a few minutes')
    print('  3. When it is checked everywhere, all old backups are deleted')
    blank_line()
    print('  A destination that you removed earlier keeps its copies. They need the old key.')
    blank_line()
    word = (confirm_word or (lambda: ask('type ROTATE to continue (Enter cancels)', optional=True, check=_rotate_word)))()
    if word != 'ROTATE':
        raise RuntimeError('Nothing was changed.')
    new_key, public = create_key()
    backup_changes.add_password(names)
    record = run(host, reason='rotate-key', public=public, retain=False, keep=True)
    archive = record['archive']
    with_temp = manager.staging_directory() / ('.melsankel-rotate-' + os.urandom(6).hex())
    try:
        source = manager.staging_directory() / archive
        if not source.is_file():
            raise RuntimeError('The new backup is not on this server any more. The old key and the old backups were kept.')
        manager.restore(source, with_temp / 'check', new_key, allow_staging=True)
    finally:
        shutil.rmtree(with_temp, ignore_errors=True)
    # The new backup is everywhere, so the new key counts from here on, also when a destination is gone in the middle of the rest.
    manager.atomic_text(manager.public_path(), public + '\n', 0o644)
    manager.atomic_text(manager.verified_marker(), 'verified\n', 0o644)
    history.add('backup.key', root=manager.root())
    kept = []
    for name in names:
        try:
            if name == 'local':
                manager.delete_local_copies(keep=archive)
            else:
                manager.delete_remote_copies(name, keep=archive)
            place = backup_changes.store(name)
            if place.exists():
                place.clean([archive], keep_all=False)
            backup_changes.remove_old_passwords([name])
        except manager.FAILS:
            kept.append(rules.spoken(name))
    if not data.get('local'):
        for leftover in (source, Path(str(source) + '.sha256')):
            leftover.unlink(missing_ok=True)
    if kept:
        status('', f"The recovery key was changed. The old backups in the {' and the '.join(kept)} could not all be deleted. The old key still opens them.", 'warning')
        return
    status('  ✓', 'The recovery key was changed and the old backups were deleted', 'success')
    print('  Only the new key opens your backups now.')
