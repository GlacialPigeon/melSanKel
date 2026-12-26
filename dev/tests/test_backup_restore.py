#!/usr/bin/env python3
"""Restore from a full backup and key rotation with real age: checks first, typed word, rollback, order of deletion (40.5-40.7, 43.2)."""
import contextlib, io, json, os, shutil, subprocess, sys, tempfile
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch
sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'src'), str(Path(__file__).parent)]
import backup_inventory as inventory
import backup_manager as manager
import backup_restore as restore
import backup_settings as rules
from _sample_config import sample_config

if not shutil.which('age') or not shutil.which('age-keygen'):
    print('BACKUP RESTORE SKIPPED: age is required.')
    raise SystemExit(0)


class Host:
    def __init__(self, healthy=True):
        self.calls, self.ok, self.notices = [], healthy, []

    def running(self):
        return {'vaultwarden': ['app'], 'ntfy': ['app'], 'autokuma': ['app']}

    def stop(self, slugs):
        self.calls.append(('stop', list(slugs)))

    def up(self, slugs):
        self.calls.append(('up', list(slugs)))

    def healthy(self, slugs):
        return self.ok

    def platform(self):
        return 'linux/amd64'

    def create(self, slug):
        self.calls.append(('create', slug))

    def maintenance(self, start):
        self.calls.append(('maintenance', start))

    def notify(self, level, title, body):
        self.notices.append((level, title))


def build(base, *, ip='192.0.2.20'):
    root = base / 'stacks'
    (root / '_lab').mkdir(parents=True)
    apps = [{'slug': name, 'name': name} for name in ('vaultwarden', 'ntfy', 'autokuma')]
    for app in apps:
        folder = root / app['slug']
        (folder / 'data').mkdir(parents=True)
        (folder / 'compose.yaml').write_text('services:\n  app:\n    image: example@sha256:test\n    volumes:\n      - ./data:/data\n')
        (folder / '.env').write_text('PASSWORD="synthetic-only"\n')
        (folder / 'data/state.db').write_bytes(b'state of ' + app['slug'].encode())
    (root / '_lab/apps.json').write_text(json.dumps(apps))
    (root / '_lab/telegram.json').write_text('{"token":"t","chat_id":1}')
    key = next(line for line in subprocess.run(['age-keygen'], capture_output=True, text=True, check=True).stdout.splitlines() if line.startswith('AGE-SECRET-KEY-1'))
    (root / '_lab/backup-recipient.txt').write_text(manager.recipient(key) + '\n')
    copies = base / 'copies'
    copies.mkdir()
    data = rules.new_settings(local={'path': str(copies), 'mount': inventory.mount_identity(copies)})
    data['tested'] = ['local']
    (root / '_lab/backup-settings.json').write_text(rules.dump(data))
    cfg = sample_config(ip=ip, uid=os.getuid(), gid=os.getgid())
    cfg['paths']['stacks_dir'] = str(root)
    config = base / 'config.toml'
    config.write_text('[paths]\nstacks_dir=' + json.dumps(str(root)) + '\n')
    return root, copies, key, cfg, config


with tempfile.TemporaryDirectory(prefix='melsankel-restore-') as temp:
    base = Path(temp)
    root, copies, key, cfg, config = build(base)
    with ExitStack() as stack:
        stack.enter_context(manager.context(root, cfg, config))
        stack.enter_context(patch.object(manager, '_share_with_user'))
        # The restore sets the timers up again; here that must not write the units or the journal of the computer.
        import backup_timer
        stack.enter_context(patch.object(backup_timer, 'apply'))
        stack.enter_context(patch.object(backup_timer, 'write_monitor'))
        stack.enter_context(patch.object(restore.restore_images, 'fetch_all', return_value={}))  # tests/test_restore_images.py
        archive = manager.archive(inspect=False)
        # --- 1. after the backup the data changes; the restore brings the backup's data back --------------------------------
        (root / 'vaultwarden/data/state.db').write_bytes(b'damaged')
        (root / 'ntfy/data/extra.bin').write_bytes(b'new file that was not in the backup')
        (root / '_lab/telegram.json').write_text('{"token":"other","chat_id":2}')
        host = Host()
        restore.restore(host, archive, ask_key=lambda: key, confirm_word=lambda: 'RESTORE')
        assert (root / 'vaultwarden/data/state.db').read_bytes() == b'state of vaultwarden'
        assert not (root / 'ntfy/data/extra.bin').exists(), 'what was not in the backup is gone'
        assert json.loads((root / '_lab/telegram.json').read_text())['token'] == 't', 'tokens of the backup apply again'
        assert [call[0] for call in host.calls] == ['stop', 'up', 'maintenance'] and host.calls[0][1][0] == 'autokuma'
        assert not list((root / '_lab').glob('restore-previous-*')), 'the old data goes after a healthy restore'
        assert not (root / '_lab/staging').exists() or not list((root / '_lab/staging').iterdir())
        assert (root / '_lab/backup-key-verified').exists()
        assert host.notices == [('info', 'Restore starting'), ('info', 'Restore finished')], host.notices
        # the copied Uptime Kuma still has the window of the backup: it ends once the services run again
        assert host.calls[-1] == ('maintenance', False) and host.calls[-2][0] == 'up', host.calls

        # --- 2. unhealthy services: the previous data comes back by itself ------------------------------------------------------
        (root / 'vaultwarden/data/state.db').write_bytes(b'current')
        host = Host(healthy=False)
        try:
            restore.restore(host, archive, ask_key=lambda: key, confirm_word=lambda: 'RESTORE')
        except RuntimeError as exc:
            assert 'previous data is back in place' in str(exc), exc
        else:
            raise AssertionError('an unhealthy restore must fail')
        assert (root / 'vaultwarden/data/state.db').read_bytes() == b'current'
        assert [call[0] for call in host.calls] == ['stop', 'up', 'stop', 'up'], host.calls
        assert host.notices == [('info', 'Restore starting'), ('critical', 'Restore failed')], host.notices
        assert not list((root / '_lab').glob('restore-previous-*'))

        # --- 3. nothing happens without the word, with a wrong key or with another device ------------------------------------------
        host = Host()
        try:
            restore.restore(host, archive, ask_key=lambda: key, confirm_word=lambda: 'yes')
        except RuntimeError as exc:
            assert 'Nothing was changed' in str(exc)
        assert host.calls == [] and (root / 'vaultwarden/data/state.db').read_bytes() == b'current'
        assert host.notices == [], 'nothing was announced when nothing happened'
        other = next(line for line in subprocess.run(['age-keygen'], capture_output=True, text=True).stdout.splitlines() if line.startswith('AGE-SECRET-KEY-1'))
        asked = []
        def wrong():
            asked.append(1)
            return other
        try:
            restore.restore(host, archive, ask_key=wrong, confirm_word=lambda: 'RESTORE')
        except RuntimeError as exc:
            assert 'was not opened' in str(exc) and 'Nothing was changed' in str(exc)
        assert len(asked) == 3 and host.calls == []
        # typed by a person, a wrong key does not end the restore: after three the question is whether to go on (rule 12)
        from contextlib import redirect_stdout
        keys, answers = [other] * 5 + [key], ['1']
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as opened, patch.object(restore, 'ask', side_effect=lambda *a, **k: keys.pop(0)), \
                patch.object(restore, 'choice', side_effect=lambda: answers.pop(0)), redirect_stdout(out):
            assert restore.extract_checked(archive, Path(opened) / 'content')['host']
        assert not keys and not answers and out.getvalue().count('This key does not open the backup') == 5 and '[1] Try again' in out.getvalue()
        with tempfile.TemporaryDirectory() as opened, patch.object(restore, 'ask', side_effect=lambda *a, **k: other), \
                patch.object(restore, 'choice', side_effect=lambda: '2'), redirect_stdout(io.StringIO()):
            try:
                restore.extract_checked(archive, Path(opened) / 'content')
            except RuntimeError as exc:
                assert str(exc) == 'The backup was not opened. Nothing was changed.'
            else:
                raise AssertionError('[2] ends it')
        different = dict(cfg, network={**cfg['network'], 'host_ip': '192.0.2.40'})
        with patch.object(manager, 'configured', return_value=different):
            try:
                restore.restore(host, archive, ask_key=lambda: key, confirm_word=lambda: 'RESTORE')
            except RuntimeError as exc:
                assert 'does not match the backup' in str(exc)
        assert host.calls == [], 'the comparison happens before a service is stopped'
        try:
            restore.restore(host, copies / 'missing.age', ask_key=lambda: key)
        except RuntimeError as exc:
            assert 'There is no file' in str(exc)
        broken = copies / 'broken-copy.age'
        shutil.copy(archive, broken)
        shutil.copy(str(archive) + '.sha256', str(broken) + '.sha256')
        try:
            restore.restore(host, broken, ask_key=lambda: key)
        except RuntimeError:
            pass
        else:
            raise AssertionError('a checksum file for another name must be refused')

        # --- 4. key rotation: new key, new backup everywhere, then the old copies go ------------------------------------------------
        old_name = archive.name
        new_key = next(line for line in subprocess.run(['age-keygen'], capture_output=True, text=True).stdout.splitlines() if line.startswith('AGE-SECRET-KEY-1'))
        new_public = manager.recipient(new_key)
        def stub_run(host, **kw):
            assert kw['public'] == new_public and kw['retain'] is False and kw['keep'] is True
            import time
            time.sleep(1.1)  # the file name carries the second
            path = manager.archive(inspect=False, recipient_key=kw['public'])
            return {'archive': path.name}
        with patch.object(manager, 'reachable', return_value=True), patch.object(manager, 'validate_manifest', create=True):
            os.utime(archive, (1, 1))
            host = Host()
            out = io.StringIO()
            with contextlib.redirect_stdout(out), patch.dict('os.environ', {'COLUMNS': '100', 'LC_ALL': 'C.UTF-8'}):
                restore.rotate_key(host, create_key=lambda: (new_key, new_public), confirm_word=lambda: 'ROTATE', run=stub_run)
            assert '''
  1. You get a new key and save it
  2. A new full backup is made with it, all services stop for a few minutes
  3. When it is checked everywhere, all old backups are deleted

  A destination that you removed earlier keeps its copies. They need the old key.
''' in out.getvalue(), out.getvalue()
            assert out.getvalue().endswith('The recovery key was changed and the old backups were deleted\n  Only the new key opens your backups now.\n'), out.getvalue()
        left = [p.name for p in copies.glob('melsankel-*.age')]
        assert old_name not in left and len(left) == 1, left
        assert manager.public_path().read_text().strip() == new_public
        assert subprocess.run(['age', '-d', '-i', '-', str(copies / left[0])], input=(new_key + '\n').encode(), capture_output=True).returncode == 0
        assert subprocess.run(['age', '-d', '-i', '-', str(copies / left[0])], input=(key + '\n').encode(), capture_output=True).returncode != 0, 'the old key does not open the new backup'

        # a failed new backup keeps the old copies and the old key
        before = manager.public_path().read_text()
        def failing(host, **kw):
            raise RuntimeError('the upload failed')
        with patch.object(manager, 'reachable', return_value=True):
            try:
                restore.rotate_key(Host(), create_key=lambda: (key, manager.recipient(key)), confirm_word=lambda: 'ROTATE', run=failing)
            except RuntimeError:
                pass
        assert manager.public_path().read_text() == before and [p.name for p in copies.glob('melsankel-*.age')] == left
        # wrong word, unreachable destination: nothing happens
        with patch.object(manager, 'reachable', return_value=True):
            try:
                restore.rotate_key(Host(), create_key=lambda: (key, ''), confirm_word=lambda: 'rotate', run=failing)
            except RuntimeError as exc:
                assert 'Nothing was changed' in str(exc)
            # another word: said, and asked again in the same place; Enter cancels
            made, typed = [], ['rotate', '']
            out = io.StringIO()
            with patch('builtins.input', lambda prompt: out.write(prompt) and typed.pop(0)), contextlib.redirect_stdout(out):
                try:
                    restore.rotate_key(Host(), create_key=lambda: made.append(1), run=failing)
                except RuntimeError as exc:
                    assert str(exc) == 'Nothing was changed.'
                else:
                    raise AssertionError('Enter cancels')
            assert not made and not typed and out.getvalue().count('  Type ROTATE to continue (Enter cancels): ') == 2 and 'the answer was not ROTATE.' in out.getvalue(), out.getvalue()
        with patch.object(manager, 'reachable', return_value=False):
            try:
                restore.rotate_key(Host(), create_key=lambda: (key, ''), confirm_word=lambda: 'ROTATE', run=failing)
            except RuntimeError as exc:
                assert 'cannot be reached' in str(exc) and 'remove that destination' in str(exc)
            else:
                raise AssertionError('an unreachable destination must stop the rotation')

# --- 5. the comparison reads like the owner needs it (40.6) -----------------------------------------------------------------
here = {'os_id': 'debian', 'domain': 'a.duckdns.org', 'username': 'greg', 'uid': '1000', 'lan_ip': '192.168.1.40', 'architecture': 'x86_64'}
archived = dict(here, lan_ip='192.168.1.18', architecture='aarch64', os_version='13')
lines = restore.mismatches(archived, here)
assert lines == [('Address', '192.168.1.18', '192.168.1.40')], 'the architecture may differ, the IP may not'
assert 'reserve the address in your router' in restore.advice(lines)[0]
assert restore.refusal([('Address', '1', '2'), ('User id', '1000', '1001')], ['Do this.']) == ('This server does not match the backup, nothing was changed:\n'
        '  Address  1 in the backup, 2 here\n  User id  1000 in the backup, 1001 here\nDo this.')
assert 'before the installation' in restore.advice(lines)[0] and 'step 5' not in restore.advice(lines)[0], 'step 5 keeps the address the server has, it cannot be entered there'
assert restore.mismatches(here, here) == []
print('BACKUP RESTORE OK: checks before the stop, typed word, three key attempts, rollback, same-IP rule, key rotation order')
