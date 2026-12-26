"""6.5: the regular read-back of the backup copies and the reminder for a restore test."""
import contextlib
import hashlib
import io
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'src'), str(Path(__file__).parent)]
import backup_manager
import backup_settings
import backup_verify as verify
import watch
import watch_settings

DAY = 86400.0
NOW = 1_800_000_000.0


class Record(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / '_lab').mkdir()

    def test_nothing_saved_is_an_empty_record_and_a_check_is_due(self):
        self.assertEqual(verify.load(self.root), {})
        self.assertTrue(verify.due({}, NOW, 7))

    def test_run_saves_the_result_and_keeps_the_first_time(self):
        first = verify.run(self.root, NOW, check=lambda: {'local': ('ok', 'a.age')})
        again = verify.run(self.root, NOW + 8 * DAY, check=lambda: {'local': ('ok', 'b.age'), 'samba': ('warning', 'Samba share: not reachable')})
        self.assertEqual(first['first_seen'], NOW)
        self.assertEqual(again['first_seen'], NOW, 'first_seen stays')
        saved = verify.load(self.root)
        self.assertEqual(saved['results']['samba'], ['warning', 'Samba share: not reachable'])
        self.assertEqual((self.root / verify.FILE).stat().st_mode & 0o777, 0o644)

    def test_a_broken_file_is_an_empty_record(self):
        (self.root / verify.FILE).write_text('{"time": "x"}')
        self.assertEqual(verify.load(self.root), {})
        (self.root / verify.FILE).write_text('not json')
        self.assertEqual(verify.load(self.root), {})

    def test_when_a_check_is_due(self):
        good = {'time': NOW, 'results': {'local': ['ok', 'x']}}
        bad = {'time': NOW, 'results': {'local': ['critical', 'x']}}
        self.assertFalse(verify.due(good, NOW + 6 * DAY, 7))
        self.assertTrue(verify.due(good, NOW + 7 * DAY, 7))
        self.assertFalse(verify.due(bad, NOW + 0.5 * DAY, 7))
        self.assertTrue(verify.due(bad, NOW + 1 * DAY, 7), 'a copy that was not fine is looked at again after a day')
        self.assertFalse(verify.due({}, NOW, 0), 'off')

    def test_a_good_summary_speaks_of_the_copies_that_were_read(self):
        state, text, advice = verify.summary({'time': NOW, 'results': {'local': ['ok', ''], 'samba': ['ok', '']}}, NOW + 3600, 7)
        self.assertEqual((state, text, advice), ('ok', 'The copies were whole when they were last read back, 1 h ago (Local folder, Samba share).', ''))

    def test_the_short_form_for_the_bot(self):
        self.assertEqual(verify.good_short({'time': NOW, 'results': {'local': ['ok', ''], 'samba': ['ok', '']}}, NOW + 3 * 3600), 'Local folder and Samba share, whole 3 h ago')
        self.assertIsNone(verify.good_short({}, NOW))

    def test_the_summary_names_the_worst_state(self):
        record = {'time': NOW, 'results': {'local': ['warning', 'Local folder: not reachable'],
                                          'samba': ['critical', 'Samba share: the newest copy does not match its checksum']}}
        state, text, advice = verify.summary(record, NOW + DAY, 7)
        self.assertEqual(state, 'critical')
        self.assertIn('does not match its checksum', text)
        self.assertNotIn('not reachable', text)
        self.assertIn('sudo mlsk backup now', advice)
        record['results'].pop('samba')
        self.assertEqual(verify.summary(record, NOW + DAY, 7)[0], 'warning')
        record['results']['local'] = ['ok', 'a']
        self.assertEqual(verify.summary(record, NOW + DAY, 7)[0], 'ok')
        self.assertEqual(verify.summary(record, NOW + 20 * DAY, 7)[0], 'warning', 'the check itself stopped running')
        self.assertEqual(verify.summary({}, NOW, 7)[0], 'ok', 'a fresh installation is not an alarm')

    def test_the_reminder_for_a_restore_test(self):
        record = {'time': NOW, 'first_seen': NOW, 'results': {}}
        self.assertEqual(verify.restore_test_reminder(record, None, NOW + 30 * DAY, 90)[0], 'ok')
        state, text, advice = verify.restore_test_reminder(record, None, NOW + 91 * DAY, 90)
        self.assertEqual(state, 'warning')
        self.assertIn('sudo mlsk backup test', advice)
        self.assertEqual(verify.restore_test_reminder(record, NOW + 80 * DAY, NOW + 91 * DAY, 90)[0], 'ok', 'a test resets it')
        self.assertEqual(verify.restore_test_reminder(record, None, NOW + 999 * DAY, 0)[0], 'skipped')
        self.assertEqual(verify.restore_test_reminder({}, None, NOW, 90)[0], 'skipped', 'no copy seen yet')

    def test_last_restore_test_reads_the_file_of_mlsk_backup_test(self):
        self.assertIsNone(verify.last_restore_test(self.root))
        (self.root / verify.TEST_FILE).write_text(json.dumps({'time': 123.0, 'source': 'local', 'archive': 'x'}))
        self.assertEqual(verify.last_restore_test(self.root), 123.0)


class Destinations(unittest.TestCase):
    """`backup_manager.check_destinations` with the copies faked: what the weekly read-back sees."""

    def check(self, **patches):
        with patch.object(backup_manager, 'changes_state', return_value=('ok', '')), patch.object(backup_manager, 'selected', return_value=patches.get('selected', ['samba'])), \
                patch.object(backup_manager, 'remote_archives', return_value=patches.get('names', ['melsankel-20261225T115327Z-full.tar.gz.age'])), \
                patch.object(backup_manager, 'remote_path', return_value='remote:melSanKel_backups'), \
                patch.object(backup_manager, 'rclone', return_value=patches.get('checksum', 'a' * 64 + '  melsankel-20261225T115327Z-full.tar.gz.age')), \
                patch.object(backup_manager, 'remote_digest', side_effect=patches.get('digest', lambda target: 'a' * 64)):
            return backup_manager.check_destinations()

    def test_a_whole_copy_is_ok(self):
        self.assertEqual(self.check()['samba'][0], 'ok')

    def test_a_copy_that_does_not_match_is_critical(self):
        state, detail = self.check(digest=lambda target: 'b' * 64)['samba']
        self.assertEqual(state, 'critical')
        self.assertIn('is damaged; there is no other copy', detail)

    def test_no_copy_and_no_access_are_warnings(self):
        self.assertEqual(self.check(names=[])['samba'][0], 'warning')

        def broken(target):
            raise RuntimeError('Remote backup verification failed.')

        self.assertEqual(self.check(digest=broken)['samba'][0], 'warning')


class Local(unittest.TestCase):
    """The local folder with real files: the newest copy counts, not the newest one that is whole."""
    NEW, OLD, OLDEST = (f'melsankel-202612{day}T115327Z-full.tar.gz.age' for day in ('25', '24', '23'))

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        for name in (self.NEW, self.OLD, self.OLDEST):
            (self.folder / name).write_text(name)
            (self.folder / (name + '.sha256')).write_text(hashlib.sha256(name.encode()).hexdigest() + '  ' + name + '\n')

    def check(self):
        with patch.object(backup_manager, 'changes_state', return_value=('ok', '')), patch.object(backup_manager, 'selected', return_value=['local']), patch.object(backup_manager, 'local_directory', return_value=self.folder), \
                patch.dict(os.environ, {'TZ': 'Europe/Ljubljana'}):
            time.tzset()
            return backup_manager.check_destinations()['local']

    def test_a_damaged_newest_copy_is_never_passed_over(self):
        self.assertEqual(self.check(), ('ok', self.NEW))
        (self.folder / self.NEW).write_text('damaged')
        self.assertEqual(self.check(), ('critical', 'Local folder: 2026-12-25 12:53 is damaged; the one before it is whole, 2026-12-24 12:53'))
        (self.folder / self.OLD).write_text('damaged')
        self.assertEqual(self.check(), ('critical', 'Local folder: 2026-12-25 12:53 is damaged; the one before it is damaged too, 2026-12-24 12:53'))
        for name in (self.OLD, self.OLDEST):
            (self.folder / name).unlink()
        self.assertEqual(self.check(), ('critical', 'Local folder: 2026-12-25 12:53 is damaged; there is no other copy'))

    def test_a_copy_without_a_checksum_is_not_finished(self):
        (self.folder / (self.NEW + '.sha256')).unlink()
        self.assertEqual(self.check(), ('ok', self.OLD))
        for path in self.folder.iterdir():
            path.unlink()
        self.assertEqual(self.check(), ('warning', 'Local folder: no valid copy found'))

    def restore_test(self, source='local'):
        def restore(archive, destination, key, allow_staging=False):
            self.assertEqual(key, 'KEY')
            (destination / '_lab').mkdir(parents=True)
            (destination / '_lab/apps.json').write_text('[]')
            return destination
        out = io.StringIO()
        (self.folder / '_lab').mkdir(exist_ok=True)
        with patch.object(backup_manager, 'selected', return_value=['local', 'samba']), patch.object(backup_manager, 'local_directory', return_value=self.folder), \
                patch.object(backup_manager, 'downloaded_latest', lambda name: contextlib.nullcontext(self.folder / self.OLD)), \
                patch.object(backup_manager, 'enter_key', return_value='KEY'), patch.object(backup_manager, 'restore', restore), \
                patch.object(backup_manager, 'staging_directory', return_value=self.folder), patch.object(backup_manager, 'root', return_value=self.folder), \
                patch.dict(os.environ, {'TZ': 'Europe/Ljubljana', 'LC_ALL': 'C.UTF-8', 'COLUMNS': '80'}), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            time.tzset()
            backup_manager.restore_test(source=source)
        return out.getvalue()

    def test_the_backup_test_says_what_it_does_and_which_backup_it_was(self):
        self.assertEqual(self.restore_test(), '\nBACKUP TEST\n───────────\n\n  The newest backup is opened with your key in a separate folder and checked.\n'
                         '  Your data does not change.\n\n  ✓ The backup of 2026-12-25 12:53 opens with your key and is complete\n')
        self.assertIn('The newest backup, the one on Samba share, is opened', ' '.join(self.restore_test('samba').split()))
        self.assertEqual(json.loads((self.folder / '_lab/backup-test.json').read_text())['source'], 'samba')
        (self.folder / self.NEW).write_text('damaged')
        text = self.restore_test()
        self.assertIn('  ! The newest backup, 2026-12-25 12:53, is damaged. This tests the newest one\n    that is whole.\n', text)
        self.assertIn('  ✓ The backup of 2026-12-24 12:53 opens', text)

    def test_the_screen_has_a_row_for_every_destination(self):
        import cli.backup as command
        answers = {'local': ('ok', self.NEW), 'samba': ('ok', self.NEW)}

        def screen():
            out = io.StringIO()
            with patch.object(backup_manager, 'check_destinations', lambda: answers), patch.object(command.base, 'ROOT', self.folder), \
                    patch.dict(os.environ, {'TZ': 'Europe/Ljubljana', 'LC_ALL': 'C.UTF-8', 'COLUMNS': '80'}), contextlib.redirect_stdout(out):
                time.tzset()
                good = command.backup_verify_now()
            return good, out.getvalue()
        (self.folder / '_lab').mkdir()
        self.assertEqual(screen(), (True, '\nBACKUP CHECK\n────────────\n\n  ✓ Local folder  2026-12-25 12:53, read back and whole\n  ✓ Samba share   2026-12-25 12:53, read back and whole\n'))
        answers['local'] = ('critical', 'Local folder: 2026-12-25 18:03 is damaged; the one before it is whole, 2026-12-25 12:53')
        good, text = screen()
        self.assertFalse(good)
        self.assertIn('\n  ✗ Local folder  2026-12-25 18:03 is damaged\n                  the one before it is whole, 2026-12-25 12:53\n  ✓ Samba share ', text)


class Host(watch.Host):
    def __init__(self, root):
        super().__init__(root)
        self.started = []
        self.start_answer = (True, '')

    def is_root(self):
        return True

    def start_backup_verify(self):
        self.started.append(True)
        return self.start_answer


class WatchCheck(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / '_lab').mkdir()
        self.host = Host(self.root)
        self.settings = watch_settings.defaults()

    def configure(self, local=True):
        data = backup_settings.new_settings(local={'path': '/b', 'mount': {}}) if local else backup_settings.new_settings()
        (self.root / '_lab/backup-settings.json').write_text(backup_settings.dump(data))
        (self.root / '_lab/backup-result.json').write_text(json.dumps({'last_success': {'local': NOW}}))

    def check(self, now=NOW, readonly=False):
        ctx = watch.Context(self.host, self.settings, {}, now, readonly=readonly)
        return {r.key: r for r in watch.check_backup_copies(ctx)}

    def test_without_backups_both_rows_are_skipped(self):
        rows = self.check()
        self.assertEqual({r.state for r in rows.values()}, {'skipped'})
        self.assertEqual(self.host.started, [])

    def test_a_restored_or_new_device_without_a_backup_is_not_told_that_a_copy_is_damaged(self):
        self.configure()
        (self.root / '_lab/backup-result.json').unlink()
        rows = self.check()
        self.assertEqual({r.state for r in rows.values()}, {'skipped'})
        self.assertEqual(self.host.started, [])

    def test_the_first_run_starts_the_read_back_and_is_not_an_alarm(self):
        self.configure()
        rows = self.check()
        self.assertEqual(self.host.started, [True])
        self.assertEqual(rows['backup-copy'].state, 'ok')

    def test_a_check_that_is_not_due_is_not_started_again(self):
        self.configure()
        verify.save(self.root, {'time': NOW - DAY, 'first_seen': NOW - DAY, 'results': {'local': ['ok', 'x']}})
        rows = self.check()
        self.assertEqual(self.host.started, [])
        self.assertEqual(rows['backup-copy'].state, 'ok')

    def test_a_due_check_is_started_but_the_interactive_view_never_starts_one(self):
        self.configure()
        verify.save(self.root, {'time': NOW - 8 * DAY, 'first_seen': NOW - 80 * DAY, 'results': {'local': ['ok', 'x']}})
        self.check(readonly=True)
        self.assertEqual(self.host.started, [])
        self.check()
        self.assertEqual(self.host.started, [True])

    def test_a_damaged_copy_is_critical_and_says_which(self):
        self.configure()
        verify.save(self.root, {'time': NOW - DAY, 'first_seen': NOW - DAY,
                                'results': {'samba': ['critical', 'Samba share: the newest copy does not match its checksum']}})
        row = self.check()['backup-copy']
        self.assertEqual(row.state, 'critical')
        self.assertIn('Samba share', row.detail)

    def test_a_unit_that_cannot_start_is_a_warning_with_the_command_to_run_by_hand(self):
        self.configure()
        self.host.start_answer = (False, 'systemd-run failed')
        row = self.check()['backup-copy']
        self.assertEqual(row.state, 'warning')
        self.assertIn('sudo mlsk backup verify', row.advice)
        self.assertEqual(row.text, row.detail + '\n' + row.advice)

    def test_the_restore_test_reminder_appears_after_the_set_days_and_can_be_switched_off(self):
        self.configure()
        verify.save(self.root, {'time': NOW - DAY, 'first_seen': NOW - 100 * DAY, 'results': {'local': ['ok', 'x']}})
        self.assertEqual(self.check()['backup-test'].state, 'warning')
        self.settings['backup.test_days'] = 0
        self.assertEqual(self.check()['backup-test'].state, 'skipped')
        self.settings['backup.test_days'] = 90
        (self.root / verify.TEST_FILE).write_text(json.dumps({'time': NOW - 3 * DAY}))
        self.assertEqual(self.check()['backup-test'].state, 'ok')

    def test_the_regular_check_can_be_switched_off(self):
        self.configure()
        self.settings['backup.verify_days'] = 0
        self.assertEqual(self.check()['backup-copy'].state, 'skipped')
        self.assertEqual(self.host.started, [])

    def test_the_check_is_part_of_the_run_and_the_texts_exist(self):
        self.assertIn(watch.check_backup_copies, watch.CHECKS)
        for group in ('backup-copy', 'backup-test'):
            self.assertEqual(len(watch.TEXT[group]), 3)

    def test_the_real_host_starts_a_unit_of_its_own(self):
        seen = []
        real = watch.Host(self.root)
        real.run = lambda args, timeout=20: seen.append(list(args)) or (0, '')
        self.assertEqual(real.start_backup_verify(), (True, ''))
        self.assertEqual(seen[0][0], 'systemd-run')
        self.assertIn('--no-block', seen[0])
        self.assertEqual(seen[0][-3:], ['/usr/local/bin/mlsk', 'internal', 'backup-verify'])
        real.run = lambda args, timeout=20: (1, 'Unit melsankel-backup-verify.service already exists.')
        self.assertEqual(real.start_backup_verify()[0], True, 'it is still running from last time')
        real.run = lambda args, timeout=20: (127, '')
        self.assertEqual(real.start_backup_verify(), (False, ''))


class FirstRun(unittest.TestCase):
    def test_the_first_planned_backup(self):
        import datetime
        import backup_settings
        friday = datetime.datetime(2026, 12, 25, 23, 54)
        def first(schedule, start=friday):
            return datetime.datetime.fromtimestamp(backup_settings.first_run(schedule, start.timestamp()))
        self.assertEqual(first({'every': 'day', 'time': '03:00'}), datetime.datetime(2026, 12, 26, 3, 0))
        self.assertEqual(first({'every': 'day', 'time': '23:55'}), datetime.datetime(2026, 12, 25, 23, 55))
        self.assertEqual(first({'every': 'week', 'day': 'fri', 'time': '03:00'}), datetime.datetime(2027, 1, 1, 3, 0))
        self.assertEqual(first({'every': 'week', 'day': 'mon', 'time': '03:00'}), datetime.datetime(2026, 12, 28, 3, 0))
        self.assertEqual(first({'every': 'custom', 'calendar': 'x', 'interval_s': 2 * 86400}), datetime.datetime(2026, 12, 27, 23, 54))


if __name__ == '__main__':
    unittest.main()
