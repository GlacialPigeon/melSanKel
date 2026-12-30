#!/usr/bin/env python3
"""One thing that fails never takes away what has nothing to do with it: a backup, a restore, the start after a power cut, the checks."""
import contextlib
import io
import json
import subprocess
import sys
import types
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'src'), str(Path(__file__).parent)]
import backup_manager as manager
import backup_note
import backup_restore as restore
import backup_run
import backup_settings as rules
import boot
import cli.backup as backup_command
import cli.mail as mail
import cli.people as people_command
import cli.proxy as proxy
import cli.watching as watching
import people
import test_backup_restore_apps as apps_restore
import test_backup_without_disk as without_disk
import test_boot
import test_mail_relay

BROKEN = subprocess.CalledProcessError(15, ['docker', 'compose', 'ps'], '', 'time="x" level=warning\nservices.app.image must be a string\n')


class Backup(without_disk.Case):
    def setUp(self):
        super().setUp()
        self.choose('samba', 'sftp')

    def test_an_answer_that_cannot_be_read_stops_only_that_destination(self):
        def upload(path, name):
            if name == 'samba':
                json.loads('not json')
        with patch.object(manager, 'upload', upload):
            host, _ = self.go()
        self.assertEqual(self.record['targets'], {'local': 'VERIFIED', 'samba': 'FAILED', 'sftp': 'VERIFIED'})
        self.assertEqual(host.notes[-1][:2], ('warning', 'Backup incomplete'))

    def test_the_address_of_the_share_cannot_be_looked_up(self):
        target = types.SimpleNamespace(refresh=lambda root: (_ for _ in ()).throw(OSError('no network')))
        with patch.object(manager, 'target', lambda name: target):
            self.go()
        self.assertEqual((self.failed, set(self.record['targets'].values())), ('', {'VERIFIED'}))

    def test_whatever_stops_a_backup_the_person_hears_of_it(self):
        for error, said in ((BROKEN, 'services.app.image must be a string'), (subprocess.CalledProcessError(1, ['/usr/bin/docker']), 'The command docker failed.'), (KeyError('x'), "'x'")):
            host = without_disk.Host()
            host.running = lambda error=error: (_ for _ in ()).throw(error)
            with self.assertRaises(type(error)), redirect_stdout(io.StringIO()):
                backup_run.run(host)
            self.assertEqual(host.notes, [('critical', 'Backup failed', said + '\nNo service was stopped. There is no good backup yet.')])
            self.assertEqual(json.loads((self.root / '_lab/backup-result.json').read_text())['failed'], said)

    def test_the_note_reaches_the_places_that_answer(self):
        sent, out = [], io.StringIO()

        def rclone(*arguments):
            if arguments[-1].startswith('samba'):
                raise RuntimeError('share is full')
            sent.append(arguments[-1])
        with patch.object(manager, 'rclone', rclone), redirect_stdout(out):
            backup_note.write(['samba', 'sftp'], 'melsankel-20261224T160701Z-full.tar.gz.age', [])
        self.assertEqual((sent, out.getvalue().count('share is full')), (['sftp:copies/RESTORE.txt'], 1))


class Docker(unittest.TestCase):
    """An application whose Compose file is broken: its containers are found and stopped all the same."""
    def setUp(self):
        self.calls = []
        for name, value in (('apps', lambda: []), ('compose', self.compose), ('run', self.run_), ('service_list', lambda title: contextlib.nullcontext())):
            item = patch.object(backup_command.base, name, value)
            item.start()
            self.addCleanup(item.stop)
        item = patch.object(backup_command.app_registry, 'with_project', lambda entries, root: [{'slug': 'pihole'}, {'slug': 'blog'}, {'slug': 'wiki'}])
        item.start()
        self.addCleanup(item.stop)

    def compose(self, slug, *arguments, **options):
        if slug == 'blog':
            raise BROKEN if options else RuntimeError('Stopping Blog failed.')
        self.calls.append((slug, arguments[2]))
        return types.SimpleNamespace(stdout='app\n')

    def run_(self, arguments, **_options):
        self.calls.append(tuple(arguments[1:3]))
        said = 'app\ndb\n' if any('Label' in part for part in arguments) else 'c1\nc2\n'
        self.last = arguments
        return types.SimpleNamespace(stdout=said)

    def test_running(self):
        self.assertEqual(backup_command.BackupHost().running(), {'pihole': ['app'], 'blog': ['app', 'db'], 'wiki': ['app']})

    def test_stop(self):
        backup_command.BackupHost().stop(['pihole', 'blog', 'wiki'])
        self.assertEqual([call for call in self.calls if call[1] == 'stop'], [('pihole', 'stop'), ('wiki', 'stop')])
        self.assertIn(('stop', '-t'), self.calls)
        self.assertEqual(self.calls[-1], ('wiki', 'stop'), 'the others are stopped too')


@unittest.skipUnless(apps_restore.HAVE_AGE, 'age is required')
class Restore(apps_restore.Restore):
    """The way back when a restore fails."""
    def start(self, **options):
        with redirect_stdout(io.StringIO()):
            return super().start(**options)

    def go(self, host):
        archive, self.lines = self.start(), []
        for slug in ('blog', 'vaultwarden'):
            (self.root / slug / 'data/state.db').write_bytes(b'current')
        host.notices = []
        host.notify = lambda level, title, body: host.notices.append((level, title, body))
        with patch.object(restore, 'status', lambda _sign, text, _kind: self.lines.append(text)), self.assertRaises(RuntimeError) as caught:
            self.restore(archive, host)
        for slug in ('blog', 'vaultwarden'):
            self.assertEqual((self.root / slug / 'data/state.db').read_bytes(), b'current')
        return str(caught.exception)

    def test_a_service_that_does_not_stop(self):
        class Host(apps_restore.Host):
            def stop(self, slugs):
                super().stop(slugs)
                if 'wiki' in slugs:
                    raise RuntimeError('Stopping Wiki failed.')
        host = Host()
        self.assertIn('the previous data is back in place: Stopping Wiki failed.', self.go(host))
        self.assertEqual(host.calls[-1], ('up', sorted([*apps_restore.CORE, 'blog', 'video', 'wiki'])), 'what was stopped already runs again')

    def test_a_restored_service_that_does_not_even_stop(self):
        class Host(apps_restore.Host):
            def stop(self, slugs):
                super().stop(slugs)
                if len([call for call in self.calls if call[0] == 'stop']) > 1:
                    raise RuntimeError('compose.yaml is broken')
        self.assertIn('the previous data is back in place', self.go(Host(healthy=False)))

    def test_one_service_that_does_not_start_again(self):
        class Host(apps_restore.Host):
            def up(self, slugs):
                super().up(slugs)
                if 'video' in slugs:
                    raise RuntimeError('its disk is not connected')
        host = Host(healthy=False)
        self.go(host)
        alone = [call[1] for call in host.calls if call[0] == 'up' and len(call[1]) == 1]
        self.assertEqual(alone, [[slug] for slug in sorted([*apps_restore.CORE, 'blog', 'video', 'wiki'])])
        self.assertEqual(host.notices[-1], ('critical', 'Restore failed', 'The data from before is back. Not running: Video.\nThe reason is in the terminal where the restore was started.'))
        self.assertIn('Video did not start: its disk is not connected', self.lines)

    def test_data_that_cannot_be_put_back_is_never_deleted(self):
        move = restore.shutil.move

        def stuck(source, target):
            if 'restore-previous-' in source and source.endswith('/blog'):
                raise OSError('input/output error')
            return move(source, target)
        archive, host = self.start(), apps_restore.Host(healthy=False)
        (self.root / 'blog/data/state.db').write_bytes(b'current')
        (self.root / 'wiki/data/state.db').write_bytes(b'current')
        with patch.object(restore.shutil, 'move', stuck), self.assertRaises(RuntimeError) as caught:
            self.restore(archive, host)
        kept = next((self.root / '_lab').glob('restore-previous-*'))
        self.assertIn(f'not all previous data is back, the rest is in {kept}: ', str(caught.exception))
        self.assertEqual((kept / 'blog/data/state.db').read_bytes(), b'current')
        self.assertEqual((self.root / 'wiki/data/state.db').read_bytes(), b'current', 'the others are back')
        self.assertEqual(host.calls[-1][0], 'up', 'and run')


# Only the tests above: those of the class it builds on run in their own file.
for name in [name for name in dir(apps_restore.Restore) if name.startswith('test_')]:
    if name not in vars(Restore):
        setattr(Restore, name, None)


class NewKey(unittest.TestCase):
    def test_a_destination_that_goes_away_in_the_middle(self):
        seen, archive = [], 'melsankel-20261224T160701Z-full.tar.gz.age'

        def delete(name, keep=None):
            if name == 'samba':
                raise RuntimeError('the connection failed')
            seen.append(name)
        temp = without_disk.tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder, out = Path(temp.name), io.StringIO()
        (folder / archive).write_text('x')
        with contextlib.ExitStack() as stack:
            for target, name, value in (
                    (manager, 'settings', lambda: rules.new_settings(remotes=('samba', 'sftp'))), (manager, 'reachable', lambda name: True), (manager, 'staging_directory', lambda: folder),
                    (manager, 'restore', lambda *a, **k: None), (manager, 'root', lambda: folder), (manager, 'delete_remote_copies', delete), (manager, 'public_path', lambda: folder / 'public'),
                    (manager, 'verified_marker', lambda: folder / 'verified'), (restore.history, 'add', lambda *a, **k: None), (restore.backup_changes, 'add_password', lambda names: None),
                    (restore.backup_changes, 'store', lambda name: types.SimpleNamespace(exists=lambda: False)), (restore.backup_changes, 'remove_old_passwords', seen.append)):
                stack.enter_context(patch.object(target, name, value))
            stack.enter_context(redirect_stdout(out))
            restore.rotate_key(None, create_key=lambda: ('key', 'age1new'), confirm_word=lambda: 'ROTATE', run=lambda host, **kw: {'archive': archive})
        self.assertEqual(seen, ['sftp', ['sftp']])
        self.assertEqual((folder / 'public').read_text(), 'age1new\n', 'the key that the person has saved is the one that counts')
        self.assertIn('The recovery key was changed. The old backups in the Samba share could not all be deleted. The old key still opens them.', ' '.join(out.getvalue().split()))
        self.assertFalse((folder / archive).exists())


class AfterAPowerCut(unittest.TestCase):
    def test_docker_does_not_answer_in_time(self):
        class Host(test_boot.FakeHost):
            def running(self, slug):
                if slug == 'ntfy':
                    raise subprocess.TimeoutExpired('docker', 60)
                return super().running(slug)

            def start(self, slug):
                if slug == 'wud':
                    raise OSError('no such file')
                return super().start(slug)
        started, _, failed, _ = boot.start_all(Host('/nowhere', ['pihole', 'ntfy', 'wud', 'homepage']))
        self.assertEqual((started, failed), (['pihole', 'ntfy', 'homepage'], {'wud': 'no such file'}))


class Checks(unittest.TestCase):
    def test_every_part_of_the_run_is_on_its_own(self):
        done, logged = [], []

        def broken():
            raise subprocess.CalledProcessError(1, ['nginx'])
        with contextlib.ExitStack() as stack:
            for target, name, value in (
                    (watching.base, 'require_root', lambda: None), (watching.backup_manager, 'operation_lock', lambda **k: contextlib.nullcontext()),
                    (watching, 'WatchHost', lambda: types.SimpleNamespace(ensure_monitor=broken)), (watching.proxy, 'renew_certificate', broken),
                    (watching.vault, 'vault_signups_expire', lambda: done.append('signups')), (watching.vault, 'vault_admin_expire', lambda: done.append('admin')),
                    (watching.watch, 'run', lambda host: done.append('checks')), (watching.history_versions, 'look_quietly', lambda root: None),
                    (watching.base, 'load_setup', lambda: {}), (watching.changes_report, 'refresh', lambda config: broken()),
                    (watching.base, '_operations_log', logged.append)):
                stack.enter_context(patch.object(target, name, value))
            import log_rotation
            stack.enter_context(patch.object(log_rotation, 'rotate_all'))
            watching.watch_run()
        self.assertEqual((done, len(logged)), (['signups', 'admin', 'checks'], 3))

    def test_nginx_does_not_take_the_new_certificate(self):
        logged = []

        def renew():
            raise subprocess.CalledProcessError(1, ['nginx'])
        with patch.object(proxy.certificates, 'way', lambda: types.SimpleNamespace(renew=renew)), patch.object(proxy.base, '_operations_log', logged.append):
            proxy.renew_certificate()
        self.assertEqual(len(logged), 1)


class Mail(test_mail_relay.Command):
    def test_every_service_goes_back(self):
        people.save(self.root, test_mail_relay.LISTED)
        before = {slug: self.env(slug) for slug in ('mailpit', 'vaultwarden')}

        def compose(slug, *_arguments):
            self.starts.append(slug)
            if slug == 'vaultwarden' or len(self.starts) > 2 and slug == 'mailpit':
                raise RuntimeError(slug + ' is not healthy')
        with patch.object(mail.base, 'compose', compose), self.assertRaises(RuntimeError) as caught:
            self.go('on', [*self.ON[:4], 'office@example.net', '1', '1'], ['SECRET'])
        self.assertEqual({slug: self.env(slug) for slug in before}, before)
        self.assertEqual((self.starts, str(caught.exception)), (['mailpit', 'vaultwarden'] * 2, 'vaultwarden is not healthy'))

    def test_the_other_services_hear_of_a_new_list(self):
        people.save(self.root, test_mail_relay.LISTED)
        self.go('on', [*self.ON, '1', '1'], ['SECRET'])
        before = self.env('mailpit')
        people.save(self.root, {'people': test_mail_relay.LISTED['people'][:1]})
        out, told = io.StringIO(), []
        with patch.object(mail.base, 'compose', side_effect=RuntimeError('not healthy')), redirect_stdout(out), patch.object(people_command, '_refresh_services', lambda: told.append(1)):
            people_command._refresh_mail()
        self.assertIn('Mailpit does not have the new list yet: not healthy', out.getvalue())
        self.assertEqual(self.env('mailpit'), before, 'so the next change tries again')


for name in [name for name in dir(test_mail_relay.Command) if name.startswith('test_')]:
    if name not in vars(Mail):
        setattr(Mail, name, None)


if __name__ == '__main__':
    unittest.main()
