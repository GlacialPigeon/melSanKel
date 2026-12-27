#!/usr/bin/env python3
"""An application that cannot be copied is left out of the backup, and the last backup that has it stays (backup_plan.py): real archives."""
import contextlib
import io
import json
import shutil
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import test_backup_restore_apps as base  # sets the path of the modules
import app_registry
import backup_archive
import backup_inventory as inventory
import backup_manager as manager
import backup_plan
import backup_restore as restore
import backup_restore_missing as missing
import backup_run
import backup_service
import backup_session
import backup_settings as rules

BROKEN = 'its Compose file is broken'


class Host(base.Host):
    def __init__(self, healthy=True, stuck=()):
        super().__init__(healthy)
        self.notes, self.stuck, self.pushes = [], stuck, []

    def restart(self, running, clear=True):
        failed = [slug for slug in running if slug in self.stuck]
        if clear and not failed:
            (manager.root() / '_lab/backup-resume.json').unlink(missing_ok=True)
        return failed

    def maintenance(self, start):
        pass

    def push(self, message):
        self.pushes.append(message)

    def notify(self, level, title, body):
        self.notes.append((level, title, body))
        return {}

    def sleep(self, seconds):
        pass


@unittest.skipUnless(base.HAVE_AGE, 'age is required')
class Case(unittest.TestCase):
    def setUp(self):
        temp = base.tempfile.TemporaryDirectory(prefix='melsankel-left-out-')
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name).resolve()
        self.root, self.key, cfg, config = base.build(folder)
        self.copies = Path(json.loads((self.root / '_lab/backup-settings.json').read_text())['local']['path'])
        self.broken = set()
        plan, stamps = inventory.plan, iter(range(10, 60))

        def without_docker(root, apps, *arguments, **options):
            for app in apps:
                if app['slug'] in self.broken:
                    raise inventory.AppProblem(app['slug'], app['name'], inventory.reason(RuntimeError('Docker inventory failed: compose')))
            return plan(root, apps, *arguments, **{**options, 'inspect': False})
        import backup_timer
        for item in (manager.context(self.root, cfg, config), patch.object(manager, '_share_with_user'), patch.object(inventory, 'plan', without_docker),
                     patch.object(backup_session, 'new_stamp', lambda: f'20261101T03{next(stamps)}00Z'), patch.object(backup_timer, 'apply'), patch.object(backup_timer, 'write_monitor'),
                     patch.object(restore.restore_images, 'fetch_all', return_value={}), patch.dict('os.environ', {'LC_ALL': 'C.UTF-8', 'COLUMNS': '200', 'NO_COLOR': '1'})):
            item.__enter__()
            self.addCleanup(item.__exit__, None, None, None)

    def backup(self, host=None, **options):
        self.host, out, self.failed = host or Host(), io.StringIO(), ''
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                backup_run.run(self.host, **options)
            except RuntimeError as error:
                self.failed = str(error)
        self.screen, self.record = out.getvalue(), json.loads((self.root / '_lab/backup-result.json').read_text())
        return self.copies / self.record['archive'] if self.record.get('archive') else None

    def open(self, archive):
        folder = self.root.parent / f'opened-{time.monotonic_ns()}'
        return backup_archive.extract(archive, folder, self.key), folder

    def when(self, archive):
        return manager.archive_time(archive.name)


class FromTheStart(Case):
    def test_the_message(self):
        whole = self.backup()
        self.assertEqual((self.failed, self.host.notes[-1][1], self.record.get('left_out')), ('', 'Backup finished', None))
        self.broken.add('blog')
        archive = self.backup()
        self.assertEqual(self.host.notes[-1], ('warning', 'Backup incomplete', f'Not in this backup: Blog, {BROKEN}.\nEverything else is saved. The backup from {self.when(whole)} still has Blog and is kept.'))
        self.assertEqual(self.failed, '')
        self.assertIn(f'! Not in this backup: Blog, {BROKEN}.\n\n', self.screen)
        self.assertEqual(self.screen.count('Not in this backup'), 1)
        self.assertIn(f'  Everything else is saved. The backup from {self.when(whole)} still has Blog and is kept.\n', self.screen)
        self.assertEqual(self.host.pushes, ['1 of 1 destinations, 1 MiB'])
        manifest, folder = self.open(archive)
        self.assertEqual((manifest['inventory']['left_out'], sorted(manifest['inventory']['apps'])), ({'blog': BROKEN}, sorted([*base.CORE, 'video', 'wiki'])))
        self.assertFalse((folder / 'blog').exists())
        note = (self.copies / 'RESTORE.txt').read_text()
        self.assertIn(f'\nNot in it:     Blog, take the backup from {self.when(whole)}\n', note)
        self.assertNotIn('Blog', note.split('Applications:')[1].split('\n')[0])
        # repaired
        self.broken.clear()
        self.backup()
        self.assertEqual(self.host.notes[-1][:2], ('recovery', 'Backup finished'))
        self.assertNotIn('Not in it', (self.copies / 'RESTORE.txt').read_text())

    def test_several_and_one_that_was_never_there(self):
        self.broken.add('wiki')
        self.backup()
        self.assertIn('Everything else is saved. There is no backup with Wiki.', self.host.notes[-1][2])
        self.broken.clear()
        first = self.backup()
        self.broken.add('blog')
        second = self.backup()
        self.broken.add('video')
        self.backup()
        self.assertEqual(self.host.notes[-1][2].splitlines()[-1], f'Everything else is saved. The backups that still have them are kept: Blog {self.when(first)}, Video {self.when(second)}.')

    def test_the_core_stops_everything(self):
        self.broken.add('vaultwarden')
        self.assertIsNone(self.backup())
        self.assertEqual(self.failed, f'vaultwarden cannot be copied: {BROKEN}.')
        self.assertEqual(self.host.notes, [('critical', 'Backup failed', f'{self.failed}\nNo service was stopped. There is no good backup yet.')])
        self.assertEqual(self.host.calls, [])

    def test_a_folder_that_is_gone(self):
        shutil.rmtree(self.root / 'blog')
        self.backup()
        self.assertEqual(self.record['left_out'], {'blog': 'its folder is missing'})

    def test_a_link_that_leads_out_of_the_application(self):
        (self.root / 'wiki/data/photos').symlink_to(self.root.parent)
        self.backup()
        self.assertEqual(list(self.record['left_out']), ['wiki'])
        self.assertEqual(self.record['left_out']['wiki'], f"{self.root / 'wiki/data/photos'} leads to data outside the backup")

    def test_its_disk_stays_known(self):
        """An empty folder where the disk was must never be taken for the data."""
        disk = self.root.parent / 'disk'
        disk.mkdir()
        (disk / 'film.mkv').write_text('film')
        path = self.root / 'video/compose.yaml'
        path.write_text(path.read_text() + f'      - {disk}:/films\n')
        self.backup()
        self.assertNotIn('left_out', self.record)
        real = inventory.mount_identity
        gone = lambda place: {**real(place), 'uuid': 'another', 'source': '/dev/another'} if Path(place) == disk else real(place)
        for _ in range(2):
            with patch.object(inventory, 'mount_identity', gone):
                self.backup()
            self.assertEqual(self.record['left_out'], {'video': 'its disk is not connected'})
            self.assertIn(str(disk), json.loads((self.root / '_lab/data-mounts.json').read_text()))

    def test_the_last_backup_with_it_outlives_the_others(self):
        data = manager.settings()
        data['retain']['local'] = 2
        manager.settings_path().write_text(rules.dump(data))
        whole = self.backup()
        self.broken.add('blog')
        made = [self.backup() for _ in range(4)]
        self.assertEqual(manager.finished_archives(), [made[3].name, made[2].name, whole.name])
        self.broken.clear()
        newest = self.backup()
        self.assertEqual(manager.finished_archives(), [newest.name, made[3].name])

    def test_a_new_recovery_key_waits(self):
        self.broken.add('blog')
        public = manager.public_path().read_text()
        self.backup(public=public.strip(), retain=False, keep=True)
        self.assertEqual(self.failed, f'Blog cannot be copied: {BROKEN}. Repair it or remove it first, a new recovery key needs a backup with everything.')
        self.assertEqual(self.host.calls, [])


class WhileCopying(Case):
    """The data of the application changes or its disk fails in the middle of the copy."""
    def damage(self, slug, how):
        real = inventory.metadata

        def metadata(path):
            found = real(path)
            if path == self.root / slug / 'data/state.db':
                how(path)
            return found
        return patch.object(inventory, 'metadata', metadata)

    def test_it_is_taken_out_again(self):
        whole = self.backup()
        for slug, how in (('blog', lambda path: path.write_text('longer than it was before the copy started')), ('video', lambda path: path.write_text('')),
                          ('wiki', lambda path: path.unlink())):
            before = (self.root / slug / 'data/state.db').read_bytes()
            with self.damage(slug, how):
                archive = self.backup()
            (self.root / slug / 'data/state.db').write_bytes(before)
            self.assertEqual((self.failed, list(self.record['left_out'])), ('', [slug]), self.screen)
            self.assertIn(f'Not in this backup: {slug.capitalize()}, ', self.host.notes[-1][2])
            self.assertIn(f'The backup from {self.when(whole)} still has {slug.capitalize()} and is kept.', self.host.notes[-1][2])
            manifest, folder = self.open(archive)
            others = sorted({'blog', 'video', 'wiki'} - {slug})
            self.assertEqual(sorted(manifest['inventory']['apps']), sorted([*base.CORE, *others]))
            self.assertFalse(any(name.split('/')[0] == slug for name in manifest['files']))
            self.assertFalse((folder / slug).exists())
            for other in others:
                self.assertEqual((folder / other / 'data/state.db').read_bytes(), b'state of ' + other.encode())
            whole = self.backup()

    def test_the_disk_fails(self):
        real = backup_archive._Whole.read

        def read(self, size):
            if self.stream.name.endswith('blog/data/state.db'):
                self.stream = type('Disk', (), {'name': self.stream.name, 'read': lambda *_: (_ for _ in ()).throw(OSError(5, 'Input/output error'))})()
            return real(self, size)
        with patch.object(backup_archive._Whole, 'read', read):
            archive = self.backup()
        self.assertEqual(self.record['left_out'], {'blog': 'its data cannot be read (Input/output error)'})
        self.assertEqual(sorted(self.open(archive)[0]['inventory']['apps']), sorted([*base.CORE, 'video', 'wiki']))

    def test_the_core_throws_the_archive_away(self):
        with self.damage('vaultwarden', lambda path: path.write_text('changed')):
            self.assertIsNone(self.backup())
        self.assertIn('Data changed during backup: vaultwarden/data/state.db', self.failed)
        self.assertEqual(list(self.copies.glob('*melsankel*')), [])

    def test_a_link_from_one_application_to_another(self):
        """What leads into the application that is not there cannot be there either."""
        (self.root / 'wiki/data/shared').symlink_to(self.root / 'blog/data')
        with self.damage('blog', lambda path: path.write_text('changed')):
            archive = self.backup()
        self.assertEqual(self.record['left_out'], {'blog': 'blog/data/state.db changed while it was copied', 'wiki': 'it leads to data that is not in the backup'})
        self.assertEqual(sorted(self.open(archive)[0]['inventory']['apps']), sorted([*base.CORE, 'video']))

    def test_a_reader_takes_nothing_on_trust(self):
        header = {'version': backup_archive.VERSION, 'profile': 'full', 'host': dict.fromkeys(backup_archive.HOST_FIELDS, 'x'), 'created': 'now',
                  'inventory': {'apps': ['a', 'b'], 'roots': [{'archive': slug, 'kind': 'bind', 'source': '/' + slug} for slug in 'ab']},
                  'parts': [{'name': 'core', 'roots': ['a']}, {'name': 'app:b', 'roots': ['b']}]}
        source = self.root.parent / 'file'
        for number, (part, apps, change, said) in enumerate((('core', ['a'], False, 'Invalid backup part'), ('app:b', ['c'], False, 'Invalid backup part'), ('', [], True, 'checksum mismatch'))):
            source.write_text('one')
            writer = backup_archive.Writer(self.root.parent / f'{number}.age', manager.recipient(self.key), header)
            for name in 'ab':
                files = {name: inventory.metadata(source)}
                if change and name == 'b':
                    source.write_text('two')
                    with self.assertRaises(RuntimeError):
                        writer.add_part('app:b', files, [(name, source)], may_fail=True)
                    writer.written.append('app:b')  # a writer that says nothing about it
                    continue
                writer.add_part({'a': 'core', 'b': 'app:b'}[name], files, [(name, source)])
                if {'a': 'core', 'b': 'app:b'}[name] == part:
                    writer.tar.addfile(*backup_archive._member(backup_archive.SKIP.format(len(writer.written) - 1), {'name': part, 'apps': apps, 'reason': 'x'}))
            writer.finish()
            with self.assertRaises(RuntimeError) as caught:
                self.open(self.root.parent / f'{number}.age')
            self.assertIn(said, str(caught.exception))


class NotStarting(Case):
    def test_the_backup_is_good_and_the_next_one_runs(self):
        archive = self.backup(Host(stuck=['blog']))
        self.assertIn('Blog', self.failed)
        self.assertEqual([note[1] for note in self.host.notes], ['Backup starting', 'Services did not start', 'Backup finished'])
        self.assertIn('blog', self.open(archive)[0]['inventory']['apps'])
        # It still does not start the next night: that is no reason to go without a backup.
        host = Host(stuck=['blog'])
        host.running = lambda: {slug: ['app'] for slug in (*base.CORE, 'video', 'wiki')}
        self.backup(host)
        self.assertEqual((self.failed, self.record['targets']), ('', {'local': 'VERIFIED'}))

    def test_a_core_service_that_is_still_down_is_told(self):
        (self.root / '_lab/backup-resume.json').write_text(json.dumps({'vaultwarden': ['app']}))
        self.backup(Host(stuck=['vaultwarden']))
        self.assertEqual(self.host.notes[0][:2], ('critical', 'Backup failed'))
        self.assertIn('Services from an interrupted backup are not running', self.host.notes[0][2])


class Back(Case):
    def restore(self, archive, host):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            restore.restore(host, archive, ask_key=lambda: self.key, confirm_word=lambda: 'RESTORE')
        return out.getvalue()

    def test_everything_from_a_backup_without_it(self):
        self.broken.add('blog')
        archive = self.backup()
        (self.root / 'blog/data/state.db').write_bytes(b'newer')
        host = Host()
        text = self.restore(archive, host)
        self.assertIn(f'  Not in this backup: Blog, {BROKEN}.\n  To bring it back, restore only it from an older backup: sudo mlsk backup restore FILE\n', text)
        self.assertEqual((self.root / 'blog/data/state.db').read_bytes(), b'newer', 'it stays as it is')
        self.assertIn(('up', ['blog']), host.calls, 'and runs again')
        self.assertEqual(missing.left_lines({'inventory': {}}), [])

    def test_it_comes_back_alone_from_the_older_backup(self):
        whole = self.backup()
        self.broken.add('blog')
        newer = self.backup()
        shutil.rmtree(self.root / 'blog')
        self.broken.clear()
        slug = next(number for number, (found, _) in enumerate(backup_service.services(), 1) if found == 'blog')

        def go(archive, *typed):
            typed = [str(slug), *typed]
            with patch('builtins.input', lambda _p='': typed.pop(0)), contextlib.redirect_stdout(io.StringIO()):
                backup_service.restore(Host(), archive, ask_key=lambda: self.key)
        with self.assertRaises(RuntimeError) as caught:
            go(newer)
        self.assertEqual(str(caught.exception), f'This backup does not hold Blog. The backup from {self.when(whole)} does')
        go(whole, '1', '1')
        self.assertEqual((self.root / 'blog/data/state.db').read_bytes(), b'state of blog')
        self.assertTrue((self.root / 'blog/compose.yaml').is_file())


class Plan(Case):
    def test_what_can_be_left_out(self):
        apps = json.loads((self.root / '_lab/apps.json').read_text())
        self.assertEqual(backup_plan.optional([*apps, {'slug': 'nextcloud'}]), {'blog', 'video', 'wiki', 'nextcloud'})
        self.assertFalse(any(app_registry.is_user_app(entry) for entry in apps if entry['slug'] in base.CORE))


if __name__ == '__main__':
    unittest.main()
