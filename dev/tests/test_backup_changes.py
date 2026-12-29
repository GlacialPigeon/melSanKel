"""Big services in the backup: the store with real restic, age and rclone, on this server and on another device (an rclone alias)."""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'src'), str(Path(__file__).parent)]
import backup_archive
import backup_changes as changes
import backup_inventory as inventory
import backup_manager as manager
import backup_restore
import backup_run
import backup_service as one
import backup_settings as rules
import plugins
import restore_images
from _sample_config import sample_config

TOOLS = all(shutil.which(tool) for tool in ('age', 'age-keygen', 'restic', 'rclone'))
NAMES = {'pihole': 'Pi-hole', 'paperless': 'Paperless'}


class Host:
    def __init__(self, broken=()):
        self.calls, self.broken, self.during = [], list(broken), {}

    def running(self):
        return {slug: ['app'] for slug in NAMES}

    def stop(self, slugs):
        self.calls.append(('stop', *slugs))
        self.during.get('stop', lambda _slugs: None)(slugs)

    def up(self, slugs):
        self.calls.append(('up', *slugs))

    def restart(self, running, clear=True):
        self.calls.append(('restart', *running))
        if clear:
            (manager.root() / '_lab/backup-resume.json').unlink(missing_ok=True)
        return []

    def healthy(self, _slugs):
        return not (self.broken and self.broken.pop(0))

    def platform(self):
        return 'linux/amd64'

    def maintenance(self, _start):
        pass

    def push(self, _message):
        pass

    def notify(self, level, title, body):
        self.calls.append(('notify', level, title, body))
        return {}

    def sleep(self, _seconds):
        pass


class Base(unittest.TestCase):
    REMOTES = ()  # every call of restic takes most of a second, so the other device is only where it matters

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = Path(folder.name).resolve()
        self.root, self.copies, self.share = base / 'stacks', base / 'copies', base / 'share'
        for path in (self.root / '_lab', self.copies, self.share):
            path.mkdir(parents=True)
        for slug in NAMES:
            (self.root / slug / 'media/deep').mkdir(parents=True)
            (self.root / slug / 'compose.yaml').write_text('services:\n  app:\n    image: example:1\n    volumes:\n      - ./media:/media\n')
            (self.root / slug / '.env').write_text('PASSWORD="one"\n')
        self.write('first')
        (self.root / '_lab/apps.json').write_text(json.dumps([{'slug': slug, 'name': name, 'url': ''} for slug, name in NAMES.items()]))
        self.config = sample_config()
        self.config['paths']['stacks_dir'] = str(self.root)
        file = base / 'config.toml'
        file.write_text('[paths]\n')
        self.key = self.new_key()
        (self.root / '_lab/backup-recipient.txt').write_text(manager.recipient(self.key))
        (self.root / '_lab/rclone.conf').write_text(f'[melsankel_samba]\ntype = alias\nremote = {self.share}\nhost = nas\n')
        settings = rules.new_settings(local={'path': str(self.copies), 'mount': inventory.mount_identity(self.copies)}, remotes=self.REMOTES)
        settings['tested'] = ['local', *self.REMOTES]
        (self.root / '_lab/backup-settings.json').write_text(json.dumps(settings))
        plan, samba = inventory.plan, plugins.get('backup_targets', 'samba')
        for item in (manager.context(self.root, self.config, file), patch.object(manager, '_share_with_user'), patch.object(restore_images, 'fetch_all', return_value={}),
                     patch.object(inventory, 'plan', lambda *a, **k: plan(*a, **{**k, 'inspect': False})), patch.object(samba, 'remote_path', lambda _root: 'melsankel_samba:server_1'),
                     patch.object(backup_restore, 'finish'), patch.object(manager, 'rclone_argv', lambda *a: ['rclone', '--config', str(self.root / '_lab/rclone.conf'), *map(str, a)]),
                     patch.object(changes.Store, 'share'), patch.dict(os.environ, {'COLUMNS': '80', 'NO_COLOR': '1', 'LC_ALL': 'C.UTF-8'})):
            item.__enter__()
            self.addCleanup(item.__exit__, None, None, None)

    @staticmethod
    def new_key():
        return next(line for line in subprocess.run(['age-keygen'], capture_output=True, text=True, check=True).stdout.splitlines() if line.startswith('AGE-SECRET-KEY-1'))

    def write(self, text):
        (self.root / 'paperless/media/deep/invoice.pdf').write_text(text)
        (self.root / 'pihole/media/deep/state').write_text(text)

    def read(self):
        return (self.root / 'paperless/media/deep/invoice.pdf').read_text(), (self.root / 'pihole/media/deep/state').read_text()

    def go(self, function, *arguments, typed=(), **options):
        screen, typed, result = io.StringIO(), list(typed), None
        with patch('builtins.input', lambda _p='': typed.pop(0)), contextlib.redirect_stdout(screen):
            try:
                result, error = function(*arguments, **options), ''
            except RuntimeError as problem:
                error = str(problem)
        self.assertEqual(typed, [], screen.getvalue())
        return result, error, screen.getvalue()

    def backup(self, host=None):
        if list(self.copies.glob('*.age')):
            time.sleep(1.1)  # the name of a backup has its second
        return self.go(backup_run.run, host or Host())

    def restore(self, archive, *typed, host=None):
        return self.go(backup_restore.restore, host or Host(), archive, typed=typed, ask_key=lambda: self.key, confirm_word=lambda: 'RESTORE')


@unittest.skipUnless(TOOLS, 'SKIPPED: age, restic or rclone is not installed')
class OneDestination(Base):
    def test_documents_that_are_not_there(self):
        record, _, _ = self.backup()
        shutil.rmtree(self.copies / 'restic')
        self.write('changed')
        host = Host()
        _, error, text = self.restore(self.copies / record['archive'], '1', '3', host=host)
        self.assertEqual((error, self.read(), host.calls), ('Nothing was changed.', ('changed', 'changed'), []), 'nothing stops before they are here')
        self.assertIn('! The documents of Paperless were not found\n\n  They are in the folder restic, in the same place as the backups. Connect that\n  disk or device first.\n\n'
                      '  [1] Try again\n  [2] Restore everything else, without them\n  [3] Cancel\n', text)
        _, error, _ = self.restore(self.copies / record['archive'], '2')
        self.assertEqual((error, self.read()), ('', ('changed', 'first')), 'what is on this server stays')

    def test_a_core_that_does_not_run_brings_everything_back(self):
        record, _, _ = self.backup()
        self.write('changed')
        _, error, _ = self.restore(self.copies / record['archive'], host=Host(broken=[True]))
        self.assertIn('the previous data is back in place', error)
        self.assertEqual(self.read(), ('changed', 'changed'))
        self.assertEqual([path.name for path in (self.root / '_lab/staging').iterdir()], [])

    def test_one_service_without_the_key_and_back(self):
        self.backup()
        self.write('second')
        self.backup()
        self.write('third')
        _, error, text = self.go(one.restore, Host(), None, typed=['2', '2', '1'], ask_key=lambda: self.fail('the key is not needed'))
        self.assertEqual((error, self.read()), ('', ('first', 'third')), text)
        self.assertIn('✓ Paperless is restored', text)
        self.assertEqual((self.go(one.undo, Host(), typed=['1'])[1], self.read()), ('', ('third', 'third')))
        archive = sorted(self.copies.glob('*full.tar.gz.age'))[0]
        _, error, _ = self.go(one.restore, Host(), archive, typed=['2', '1'], ask_key=lambda: self.key)
        self.assertEqual((error, self.read()), ('', ('first', 'third')), 'also from the file of a full backup')

    def test_the_copy_of_one_service_holds_all_of_it(self):
        with contextlib.redirect_stdout(io.StringIO()):
            archive = one.backup(Host(), 'paperless', 'Paperless')
        self.write('changed')
        self.assertEqual((self.go(one.restore, Host(), archive, typed=['1', '1'], ask_key=lambda: self.key)[1], self.read()[0]), ('', 'first'))

    def test_a_device_that_is_off_fails_alone(self):
        self.backup()
        (self.root / '_lab/rclone.conf').write_text('[melsankel_samba]\ntype = smb\nhost = 127.0.0.1\nport = 9\nuser = x\n')
        run = changes.Run(['local', 'samba'], '20270101T000000Z')
        with contextlib.redirect_stdout(io.StringIO()):
            run.ahead(['pihole', 'paperless'])
            run.finish(['pihole', 'paperless'])
        self.assertEqual(list(run.errors), ['samba'])
        self.assertIn('does not accept connections', run.errors['samba'])
        self.assertEqual(changes.store('local').copies('paperless')[0]['stamp'], '20270101T000000Z')
        results, errors, last = {'local': 'VERIFIED', 'samba': 'VERIFIED'}, {}, {'samba': 2, 'local': 2}
        with patch.object(manager, 'remote_archives', return_value=[]), contextlib.redirect_stdout(io.StringIO()):
            backup_run.finish_changes(run, ['local', 'samba'], results, errors, last, {'last_success': {'samba': 1}}, True)
        self.assertEqual((results, last), ({'local': 'VERIFIED', 'samba': 'FAILED'}, {'samba': 1, 'local': 2}))

    def test_old_copies_go_and_those_of_an_archive_stay(self):
        place = changes.store('local')
        changes.ensure_password(self.root / '_lab')
        place.prepare()
        stamps = ['20270101T010000Z', '20270101T020000Z', '20270101T030000Z']
        for stamp in stamps:
            place.copy('paperless', stamp, unfinished=True)
            place.copy('paperless', stamp)
        self.assertEqual(len(json.loads(place.call('snapshots', '--json'))), 6)
        place.clean([f'melsankel-{stamps[0]}-full.tar.gz.age'])
        self.assertEqual([item['stamp'] for item in place.copies('paperless')], [stamps[2], stamps[0]], 'the newest of the day and the one of the archive')
        self.assertEqual(len(json.loads(place.call('snapshots', '--json'))), 2)
        place.forget('paperless')
        self.assertEqual(place.copies('paperless'), [])

    def test_a_damaged_store_is_found(self):
        self.backup()
        self.assertEqual(changes.store('local').check()[0], 'ok')
        pack = max((path for path in (self.copies / 'restic/data').rglob('*') if path.is_file()), key=lambda path: path.stat().st_size)
        pack.chmod(0o600)
        pack.write_bytes(bytes(byte ^ 255 for byte in pack.read_bytes()))
        mocked = patch.object(changes, 'READ_BACK', '100%')
        mocked.start()
        self.addCleanup(mocked.stop)
        self.assertEqual(changes.store('local').check(), ('critical', 'Local folder: a part of the saved files is damaged'))
        self.assertEqual(manager.check_destinations()['local'][0], 'critical')

    def test_a_removed_destination_loses_its_store_too(self):
        self.backup()
        manager.delete_changes('local')
        self.assertFalse((self.copies / 'restic').exists())


class Lines(unittest.TestCase):
    """The two copies of one service are two lines that cannot be taken for each other."""

    def test_running_stopped_and_failed(self):
        for running, broken, wanted in ((True, False, '✓ Copied the documents of Paperless while it was running'), (False, False, ''), (True, True, '')):
            place = MagicMock()
            place.prepare.side_effect = RuntimeError('The share does not answer') if broken else None
            out = io.StringIO()
            with patch.object(changes, 'store', lambda _name: place), contextlib.redirect_stdout(out), patch.dict('os.environ', {'LC_ALL': 'C.UTF-8'}):
                changes.Run(['samba'], '20261229T070000Z').ahead(['paperless'], running)
            self.assertEqual(out.getvalue().strip(), wanted)


@unittest.skipUnless(TOOLS, 'SKIPPED: age, restic or rclone is not installed')
class TwoDestinations(Base):
    REMOTES = ('samba',)

    def test_only_the_archive_without_the_documents_and_a_store_on_both(self):
        host = Host()
        host.during['stop'] = lambda slugs: (self.root / 'paperless/media/deep/invoice.pdf').write_text('last change') if 'paperless' in slugs else None
        record, error, text = self.backup(host)
        self.assertEqual((error, record['targets']), ('', {'local': 'VERIFIED', 'samba': 'VERIFIED'}))
        self.assertEqual([call for call in host.calls if call[0] != 'notify'][:4], [('stop', 'pihole'), ('restart', 'pihole'), ('stop', 'paperless'), ('restart', 'paperless')], 'the core is not away for it')
        while_running, last = text.index('Copied the documents of Paperless while it was running'), text.index('Copied the last changes in Paperless')
        self.assertLess(while_running, last)
        out = self.root.parent / 'opened'
        manifest = backup_archive.extract(self.copies / record['archive'], out, self.key)
        self.assertEqual(manifest['inventory']['changes'], ['paperless'])
        self.assertTrue((out / 'pihole/media/deep/state').is_file() and (out / 'paperless/.env').is_file() and (out / '_lab/restic-password').is_file())
        self.assertFalse((out / 'paperless/media').exists())
        for name in ('local', 'samba'):
            found = changes.store(name).copies('paperless')
            self.assertEqual([item['stamp'] for item in found], [changes.stamp_of(record['archive'])])
            changes.store(name).fetch(found[0]['id'], out / name)
            self.assertEqual((out / name / 'media/deep/invoice.pdf').read_text(), 'last change', 'copied again while it stood still')
        self.assertTrue((self.copies / 'restic/config').is_file() and (self.share / 'server_1/restic/config').is_file())
        self.assertNotIn(b'last change', b''.join(path.read_bytes() for path in (self.share / 'server_1/restic').rglob('*') if path.is_file()))
        self.assertEqual({name: state for name, (state, _) in manager.check_destinations().items()}, {'local': 'ok', 'samba': 'ok'})

    def test_everything_goes_back_from_whatever_place_answers(self):
        record, _, _ = self.backup()
        archive = self.copies / record['archive']
        for take_away in (lambda: None, lambda: shutil.rmtree(self.copies / 'restic')):
            take_away()
            self.write('changed')
            _, error, text = self.restore(archive)
            self.assertEqual((error, self.read()), ('', ('first', 'first')), text)
            self.assertIn('Brought the documents of Paperless', text)
        # the person carries the folder of the backups to another place
        carried = self.root.parent / 'disk'
        shutil.copytree(self.share / 'server_1', carried)
        shutil.copy(str(archive), carried)
        shutil.copy(str(archive) + '.sha256', carried)
        shutil.rmtree(self.share / 'server_1/restic')
        self.write('changed')
        self.assertEqual((self.restore(carried / archive.name)[1], self.read()), ('', ('first', 'first')))

    def test_a_new_recovery_key_changes_the_password_too(self):
        first, _, _ = self.backup()
        old = (self.root / '_lab/restic-password').read_text()
        time.sleep(1.1)
        new = self.new_key()
        _, error, _ = self.go(backup_restore.rotate_key, Host(), create_key=lambda: (new, manager.recipient(new)), confirm_word=lambda: 'ROTATE')
        self.assertEqual(error, '')
        now = (self.root / '_lab/restic-password').read_text()
        self.assertNotEqual(old, now)
        for name in ('local', 'samba'):
            place = changes.store(name)
            self.assertEqual(len(place.copies('paperless')), 1, 'the copies of the old backups are gone')
            self.assertEqual(len(json.loads(place.call('key', 'list', '--json'))), 1)
            (self.root / 'old').write_text(old)
            self.assertNotEqual(place._run('snapshots', password=self.root / 'old').returncode, 0, 'who has an old backup cannot read the new documents')
        self.key = new
        self.write('changed')
        archive = next(self.copies.glob('*full.tar.gz.age'))
        self.assertEqual((self.restore(archive)[1], self.read()), ('', ('first', 'first')))


if __name__ == '__main__':
    unittest.main()
