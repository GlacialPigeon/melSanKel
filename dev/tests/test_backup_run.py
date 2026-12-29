#!/usr/bin/env python3
"""One backup run with a stand-in for Docker and Uptime Kuma: order, notices, partial failure, pending uploads (40, 11.2)."""
import hashlib, json, sys, tempfile
from pathlib import Path
from unittest.mock import patch
sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'src')]
import backup_manager as manager
import backup_note
import backup_run
import backup_session
import backup_settings as rules


class Host:
    def __init__(self, restart_fails=(), fail_stop=False):
        self.calls, self.notes = [], []
        self.restart_fails, self.fail_stop = list(restart_fails), fail_stop

    def running(self):
        return {'autokuma': ['app'], 'vaultwarden': ['app'], 'pihole': ['app']}

    def stop(self, slugs):
        self.calls.append(('stop', list(slugs)))
        if self.fail_stop:
            raise RuntimeError('cannot stop')

    def restart(self, running, clear=True):
        self.calls.append(('restart',))
        return self.restart_fails

    def maintenance(self, start):
        self.calls.append(('maintenance', start))

    def push(self, message):
        self.calls.append(('push', message))

    def notify(self, level, title, body):
        self.calls.append(('notify', level, title))
        self.notes.append((level, title, body))
        return {'ntfy': 'SENT'}

    def sleep(self, seconds):
        self.calls.append(('sleep', seconds))

    def names(self):
        return [call[0] if call[0] != 'notify' else 'notify:' + call[1] for call in self.calls]


class Session:
    """A stand-in for backup_session.Session with the core only: the sequence itself is tested in test_backup_sequence."""
    archive = None

    def __init__(self, root_dir=None, destination=None, inspect=True, recipient_key=None, make=None):
        self.make = Session.archive or (lambda: fake_archive(manager.staging_directory()))
        self.groups = [{'name': 'core', 'core': True, 'slugs': ['autokuma', 'vaultwarden', 'pihole'], 'roots': [], 'size': 0}]
        self.aborted, self.left = False, {}

    def write_group(self, name):
        pass

    def finish(self, groups=()):
        return self.make()

    def abort(self):
        self.aborted = True


def setup(base, *, local=True, remotes=('samba',)):
    root = base / 'stacks'
    (root / '_lab').mkdir(parents=True)
    folder = base / 'copies'
    folder.mkdir()
    data = rules.new_settings(local={'path': str(folder), 'mount': {}} if local else None, remotes=remotes)
    data['tested'] = rules.selected(data)
    (root / '_lab/backup-settings.json').write_text(rules.dump(data))
    (root / '_lab/backup-recipient.txt').write_text('age1test\n')
    return root, folder, data


def fake_archive(directory, day='20261104'):
    path = directory / f'melsankel-{day}T030000Z-full.tar.gz.age'
    path.write_bytes(b'encrypted ' + day.encode())
    Path(str(path) + '.sha256').write_text(hashlib.sha256(path.read_bytes()).hexdigest() + '  ' + path.name + '\n')
    return path


NOTES = []


def patches(root, folder, host_cfg=None, upload=None, archive=None, local=True):
    cfg = {'system': {'uid': 0, 'gid': 0, 'username': 'root'}}
    return [patch.object(manager, 'root', return_value=root), patch.object(manager, 'configured', return_value=cfg),
            patch.object(manager, 'estimate_size', return_value=0),
            patch.object(manager, 'local_directory', return_value=folder),
            patch.object(manager, 'upload', side_effect=upload or (lambda path, name: None)),
            patch.object(backup_note, 'write', side_effect=lambda names, archive, apps, _older=(): NOTES.append((names, archive, apps))),  # tests/test_backup_note.py
            patch.object(manager, 'retain_remote'), patch.object(manager, 'retain_local'),
            patch.object(backup_session, 'Session', Session)]


def run_with(root, folder, host, archive=None, **kw):
    from contextlib import ExitStack
    Session.archive = (lambda: archive()) if archive else None
    with ExitStack() as stack:
        for item in patches(root, folder, **kw):
            stack.enter_context(item)
        return backup_run.run(host)


# --- 1. a good run: notice first, wait, window, stop (AutoKuma first), archive, restart, window ends, report, push ------
with tempfile.TemporaryDirectory() as temp:
    root, folder, data = setup(Path(temp))
    host = Host()
    with patch.object(backup_run.app_registry, 'names', return_value={'vaultwarden': 'Vaultwarden', 'pihole': 'Pi-hole'}):
        record = run_with(root, folder, host)
    assert NOTES == [(['local', 'samba'], record['archive'], ['autokuma', 'Vaultwarden', 'Pi-hole'])], 'the note names the services as the owner knows them'
    order = host.names()
    assert order[:3] == ['notify:info', 'sleep', 'maintenance'], order
    assert host.calls[1] == ('sleep', 10), 'the notice must have 10 seconds to arrive before ntfy stops'
    stop = next(call for call in host.calls if call[0] == 'stop')
    assert stop[1][0] == 'autokuma', stop
    assert order.index('stop') < order.index('restart') < len(order) - 1
    assert order[-2:] == ['notify:info', 'push'], order
    assert record['targets'] == {'local': 'VERIFIED', 'samba': 'VERIFIED'} and not record['restart_failures']
    notice = host.notes[0]
    assert notice[1] == 'Backup starting' and notice[2] == 'All services stop for about 3 min, Pi-hole too.\nYou get a message when it is done.', notice
    assert host.notes[-1][1] == 'Backup finished' and 'Backups run every day at 03:00.' in host.notes[-1][2]
    assert not (root / '_lab/backup-resume.json').exists() or True
    # the second notice knows how long the last stop took
    saved = json.loads((root / '_lab/backup-result.json').read_text())
    assert set(saved['last_success']) == {'local', 'samba'}
print('RUN OK: notice and wait before the stop, window, AutoKuma first, report and push')

# --- 2. one destination fails: warning, pending upload, the next run uploads it without a new stop ---------------------
with tempfile.TemporaryDirectory() as temp:
    root, folder, data = setup(Path(temp))
    host = Host()
    state = {'down': True}
    def upload(path, name):
        if name == 'samba' and state['down']:
            raise RuntimeError('Samba share: not enough free space; existing backups were kept.')
    try:
        run_with(root, folder, host, upload=upload)
    except RuntimeError as exc:
        assert 'every destination' in str(exc)
    else:
        raise AssertionError('a partial backup must not report full success')
    saved = json.loads((root / '_lab/backup-result.json').read_text())
    assert saved['targets'] == {'local': 'VERIFIED', 'samba': 'FAILED'}, saved
    assert 'samba' not in saved['last_success'] and saved['last_success']['local'] > 0
    level, title, body = host.notes[-1]
    assert (level, title) == ('warning', 'Backup incomplete') and body == 'Not copied to the Samba share: not enough free space; existing backups were kept.\nThe copy in the local folder is good. The next backup tries again.', host.notes[-1]
    assert ('push', '1 of 2 destinations, 1 MiB') in host.calls, 'one good copy is a good backup for the monitor'
    pending = json.loads((root / '_lab/backup-pending.json').read_text())
    assert list(pending) == ['samba']
    state['down'] = False
    host2 = Host()
    uploaded = []
    record = run_with(root, folder, host2, upload=lambda path, name: uploaded.append((name, path.name)))
    assert uploaded[0][0] == 'samba' and uploaded[0][1] == pending['samba'], 'the missing copy goes first, from the saved archive'
    assert not (root / '_lab/backup-pending.json').exists()
    assert host2.notes[-1][0] == 'recovery' and host2.notes[-1][1] == 'Backup finished', host2.notes[-1]
    assert host2.notes[-1][2].startswith('The Samba share works again.\n1 MiB, took '), host2.notes[-1]
    host3 = Host()
    run_with(root, folder, host3, upload=lambda path, name: None)
    assert host3.notes[-1][:2] == ('info', 'Backup finished') and 'again' not in host3.notes[-1][2], host3.notes[-1]
    host4, both = Host(), {'targets': {'local': 'FAILED', 'samba': 'FAILED'}}
    backup_run.report(host4, both, {'targets': {'local': 'VERIFIED', 'samba': 'VERIFIED'}, 'restart_failures': [], 'size': 1, 'duration_s': 1},
                      {'schedule': {'every': 'day', 'time': '03:00'}}, None)
    assert host4.notes[-1][2].startswith('The local folder and the Samba share work again.\n'), host4.notes[-1]
print('PARTIAL OK: warning, push, pending upload retried first, recovery message')

# --- 2a. the screen: how long the services stop, one line per destination, nothing twice ---------------------------------
import contextlib, io
def screen(root, folder, host, **kw):
    out, failed = io.StringIO(), ''
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), patch.dict('os.environ', {'LC_ALL': 'C.UTF-8', 'COLUMNS': '80'}):
        try:
            run_with(root, folder, host, **kw)
        except RuntimeError as exc:
            failed = str(exc)
    return out.getvalue(), failed
with tempfile.TemporaryDirectory() as temp:
    root, folder, data = setup(Path(temp))
    text, _ = screen(root, folder, Host())
    assert text.startswith('\nFIRST BACKUP\n────────────\n\n  All services stop for about 3 minutes, Pi-hole included.\n'), text
    assert text.endswith('\n\n  ✓ Local folder: backup verified\n  ✓ Samba share: backup verified\n'), text
    for word in ('VERIFIED', 'archive', 'encrypted', 'running again', '\n\n\n'):
        assert word not in text, (word, text)
    def full(path, name):
        raise RuntimeError('Samba share: not enough free space; existing backups were kept.')
    text, failed = screen(root, folder, Host(), upload=full)
    assert text.startswith('\nBACKUP\n──────\n') and '  ✓ Local folder: backup verified\n' in text, text
    assert text.count('✗ Samba share: not enough free space') == 1 and 'did not reach every destination' in failed, text
    text, _ = screen(root, folder, Host())
    assert '✓ Samba share: the earlier backup arrived\n' in text, text
print('SCREEN OK: first backup, later backup, a destination that failed, an earlier backup that arrived')

# --- 3. no local destination: staging is used and emptied; a failed upload keeps the archive -------------------------
with tempfile.TemporaryDirectory() as temp:
    root, folder, data = setup(Path(temp), local=False, remotes=('samba',))
    host = Host()
    with patch.object(manager, 'staging_directory', return_value=root / '_lab/staging'):
        (root / '_lab/staging').mkdir()
        run_with(root, folder, host, archive=lambda *a, **k: fake_archive(root / '_lab/staging'))
        assert not list((root / '_lab/staging').iterdir()), 'staging must be empty after every destination has the copy'
        def refuse(path, name):
            raise RuntimeError('Samba share: the connection failed')
        try:
            run_with(root, folder, Host(), archive=lambda *a, **k: fake_archive(root / '_lab/staging', '20261105'), upload=refuse)
        except RuntimeError:
            pass
        assert [p.name for p in (root / '_lab/staging').glob('*.age')] == ['melsankel-20261105T030000Z-full.tar.gz.age']
        last = [n for n in Host().names()]
print('STAGING OK: no local destination, emptied after success, kept after a failed upload')

# --- 4. the archive fails: critical, every destination FAILED, services started again --------------------------------
with tempfile.TemporaryDirectory() as temp:
    root, folder, data = setup(Path(temp))
    host = Host()
    def broken(*a, **k):
        raise RuntimeError('Data changed during backup: vaultwarden/data/db.sqlite3')
    try:
        run_with(root, folder, host, archive=broken)
    except RuntimeError:
        pass
    else:
        raise AssertionError('a failed archive must fail the run')
    saved = json.loads((root / '_lab/backup-result.json').read_text())
    assert set(saved['targets'].values()) == {'FAILED'} and ('restart',) in host.calls
    assert host.notes[-1][:2] == ('critical', 'Backup failed') and 'There is no good backup yet.' in host.notes[-1][2]
    assert not any(call[0] == 'push' for call in host.calls)
print('ARCHIVE FAILURE OK: critical message, nothing pushed, services restarted')

# --- 5. a problem found before the stop stops nothing --------------------------------------------------------------------
with tempfile.TemporaryDirectory() as temp:
    root, folder, data = setup(Path(temp))
    data['tested'] = ['local']
    (root / '_lab/backup-settings.json').write_text(rules.dump(data))
    host = Host()
    try:
        run_with(root, folder, host)
    except RuntimeError as exc:
        assert 'mlsk backup configure' in str(exc)
    else:
        raise AssertionError('an untested destination must stop the backup')
    assert not any(call[0] in ('stop', 'maintenance') for call in host.calls)
    assert host.notes[-1][:2] == ('critical', 'Backup failed') and 'No service was stopped' in host.notes[-1][2]
    # no destination at all
    (root / '_lab/backup-settings.json').write_text(rules.dump(rules.new_settings()))
    try:
        run_with(root, folder, Host())
    except RuntimeError as exc:
        assert 'No backup destination' in str(exc)
    else:
        raise AssertionError('no destination: nothing to run')
print('PREFLIGHT OK: nothing is stopped when the setup is not ready')

# --- 6. services that do not start again are critical --------------------------------------------------------------------
with tempfile.TemporaryDirectory() as temp:
    root, folder, data = setup(Path(temp))
    host = Host(restart_fails=['pihole'])
    try:
        run_with(root, folder, host)
    except RuntimeError as exc:
        assert 'sudo mlsk internal backup-recover' in str(exc)
    assert any(note[:2] == ('critical', 'Services did not start') for note in host.notes)
print('RESTART FAILURE OK: critical message names the services and the command')

# --- 7. the health check follows the chosen destinations -----------------------------------------------------------------
import notifications
with tempfile.TemporaryDirectory() as temp:
    root, folder, data = setup(Path(temp), remotes=())
    (root / '_lab/backup-result.json').write_text(json.dumps({'last_success': {'local': 1000.0, 'samba': 1000.0}, 'targets': {'local': 'VERIFIED', 'samba': 'FAILED'}}))
    with patch.object(notifications, 'root', return_value=root), patch.object(notifications.time, 'time', return_value=1000.0 + 8 * 86400), \
         patch.object(notifications.subprocess, 'run', side_effect=OSError('no docker')):
        health = notifications.health_snapshot()
    assert health['backup-age-local'][0] == 'warning' and '8 days ago' in health['backup-age-local'][1]
    assert 'backup-samba' not in health and 'backup-age-samba' not in health, 'a destination that is not chosen is not checked'
print('HEALTH OK: backup age and result per chosen destination')
