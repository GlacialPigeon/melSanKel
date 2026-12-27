"""The sequential backup (D21, 4.11, 4.12): one group stopped at a time, a stuck app stops the sequence, Ctrl+C starts all again."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'src'), str(Path(__file__).resolve().parent)]
import backup_manager as manager
import backup_run
import backup_sequence
import backup_session
import backup_settings as rules

APPS = {'autokuma': ['app'], 'pihole': ['app'], 'ntfy': ['app'], 'blog': ['web', 'db'], 'video': ['app'], 'wiki': ['app']}
GROUPS = [
    {'name': 'core', 'core': True, 'slugs': ['autokuma', 'pihole', 'ntfy'], 'roots': ['pihole'], 'size': 100 * 1024 ** 2},
    {'name': 'app:blog', 'core': False, 'slugs': ['blog'], 'roots': ['blog'], 'size': 10 * 1024 ** 2},
    {'name': 'app:video', 'core': False, 'slugs': ['video'], 'roots': ['video'], 'size': 80 * 1024 ** 3},
    {'name': 'app:wiki', 'core': False, 'slugs': ['wiki'], 'roots': ['wiki'], 'size': 5 * 1024 ** 2},
]


class Clock:
    """The time each group is stopped is what the host says: a big app keeps only itself away."""
    value = 0.0


class FakeHost:
    def __init__(self, stuck=(), interrupt_in=None, resume=None):
        self.resume = resume
        self.stopped, self.log, self.notes = set(), [], []
        self.stuck, self.interrupt_in = set(stuck), interrupt_in
        self.max_stopped = 0

    def running(self):
        return dict(APPS)

    def stop(self, slugs):
        for slug in slugs:
            self.stopped.add(slug)
            self.log.append(('stop', slug))
        self.max_stopped = max(self.max_stopped, len(self.stopped))

    def restart(self, running, clear=True):
        failures = []
        for slug in running:
            if slug in self.stuck and slug in self.stopped:
                failures.append(slug)
                continue
            self.stopped.discard(slug)
            self.log.append(('start', slug))
        if clear and not failures and self.resume:
            self.resume.unlink(missing_ok=True)  # as the real host does
        return failures

    def maintenance(self, start):
        self.log.append(('maintenance', start))

    def push(self, message):
        self.log.append(('push', message))

    def notify(self, level, title, body):
        self.notes.append((level, title, body))
        return {}

    def sleep(self, seconds):
        pass


class FakeSession:
    def __init__(self, host, groups=GROUPS, fail_in=None, interrupt_in=None, directory=None):
        self.host, self.groups, self.fail_in, self.interrupt_in = host, [dict(g) for g in groups], fail_in, interrupt_in
        self.written, self.aborted, self.finished, self.directory = [], False, None, directory
        self.during, self.left = {}, {}

    def skip_group(self, name, reason):
        group = next(g for g in self.groups if g['name'] == name)
        if group.get('core'):
            return False
        self.left.update(dict.fromkeys(group['slugs'], reason))
        return True

    def write_group(self, name):
        group = next(g for g in self.groups if g['name'] == name)
        # While a group is copied, exactly the services of this group are stopped and no others.
        self.during[name] = set(self.host.stopped)
        if name == self.fail_in:
            raise RuntimeError('Data changed during backup: ' + name)
        if name == self.interrupt_in:
            raise KeyboardInterrupt()
        self.written.append(name)
        return {'name': name, 'size': group['size']}

    def finish(self, groups=()):
        self.finished = list(groups)
        path = self.directory / 'melsankel-20261104T030000Z-full.tar.gz.age'
        path.write_bytes(b'encrypted')
        Path(str(path) + '.sha256').write_text(__import__('hashlib').sha256(b'encrypted').hexdigest() + '  ' + path.name + '\n')
        return path

    def abort(self):
        self.aborted = True


class Copy(unittest.TestCase):
    def test_one_group_at_a_time_in_order(self):
        host, down = FakeHost(), {}
        session = FakeSession(host)
        done = backup_sequence.copy_groups(host, session, dict(APPS), down, first={'autokuma'})
        self.assertEqual([d['name'] for d in done], ['core', 'app:blog', 'app:video', 'app:wiki'])
        self.assertEqual(session.written, ['core', 'app:blog', 'app:video', 'app:wiki'])
        self.assertEqual(session.during['core'], {'autokuma', 'pihole', 'ntfy'})
        self.assertEqual(session.during['app:blog'], {'blog'})
        self.assertEqual(session.during['app:video'], {'video'})
        self.assertEqual(session.during['app:wiki'], {'wiki'})
        self.assertEqual(host.max_stopped, 3)
        self.assertFalse(host.stopped)
        self.assertEqual(down, {})
        self.assertEqual(host.log[0], ('stop', 'autokuma'), 'AutoKuma stops first so it does not report the stop of the rest')

    def test_the_next_group_waits_until_the_previous_one_runs(self):
        host = FakeHost()
        backup_sequence.copy_groups(host, FakeSession(host), dict(APPS), {})
        starts = [i for i, call in enumerate(host.log) if call == ('start', 'blog')]
        stops = [i for i, call in enumerate(host.log) if call == ('stop', 'video')]
        self.assertTrue(starts and stops and starts[0] < stops[0])

    def test_a_core_that_does_not_return_stops_the_sequence(self):
        host, down = FakeHost(stuck=['pihole']), {}
        session = FakeSession(host)
        with self.assertRaises(backup_sequence.SequenceStopped) as caught:
            backup_sequence.copy_groups(host, session, dict(APPS), down)
        self.assertEqual((caught.exception.group, caught.exception.slugs), ('core', ['pihole']))
        self.assertIn('backup-recover', str(caught.exception))
        self.assertEqual(session.written, ['core'], 'no app is touched')
        self.assertEqual(down, {}, 'the failure was reported, the caller does not try again')

    def test_an_app_that_does_not_return_is_copied_and_the_rest_goes_on(self):
        host, down, lost = FakeHost(stuck=['blog']), {}, []
        session = FakeSession(host)
        done = backup_sequence.copy_groups(host, session, dict(APPS), down, lost=lost)
        self.assertEqual([group['name'] for group in done], ['core', 'app:blog', 'app:video', 'app:wiki'])
        self.assertEqual((lost, down, session.left), (['blog'], {}, {}))

    def test_after_two_of_them_the_others_are_not_stopped_any_more(self):
        host, lost = FakeHost(stuck=['blog', 'video']), []
        session = FakeSession(host)
        done = backup_sequence.copy_groups(host, session, dict(APPS), {}, lost=lost)
        self.assertEqual([group['name'] for group in done], ['core', 'app:blog', 'app:video'])
        self.assertEqual((lost, session.left), (['blog', 'video'], {'wiki': 'other applications did not start again after their copy'}))
        self.assertNotIn(('stop', 'wiki'), host.log)

    def test_an_app_that_cannot_be_copied_runs_again_and_the_rest_goes_on(self):
        host, down = FakeHost(), {}
        session = FakeSession(host, fail_in='app:blog')
        done = backup_sequence.copy_groups(host, session, dict(APPS), down)
        self.assertEqual([group['name'] for group in done], ['core', 'app:video', 'app:wiki'])
        self.assertEqual((session.left, down, set(host.stopped)), ({'blog': 'app:blog changed while it was copied'}, {}, set()))

    def test_an_error_while_copying_the_core_leaves_it_listed_as_down(self):
        host, down = FakeHost(), {}
        with self.assertRaises(RuntimeError):
            backup_sequence.copy_groups(host, FakeSession(host, fail_in='core'), dict(APPS), down)
        self.assertEqual(set(down), {'autokuma', 'pihole', 'ntfy'})

    def test_interrupt_leaves_the_group_listed_as_down(self):
        host, down = FakeHost(), {}
        with self.assertRaises(KeyboardInterrupt):
            backup_sequence.copy_groups(host, FakeSession(host, interrupt_in='app:video'), dict(APPS), down)
        self.assertEqual(set(down), {'video'})

    def test_a_group_without_running_services_is_still_copied(self):
        host = FakeHost()
        running = {k: v for k, v in APPS.items() if k != 'wiki'}
        session = FakeSession(host)
        backup_sequence.copy_groups(host, session, running, {})
        self.assertIn('app:wiki', session.written)
        self.assertNotIn(('stop', 'wiki'), host.log)


def setup(base):
    root = base / 'stacks'
    (root / '_lab').mkdir(parents=True)
    folder = base / 'copies'
    folder.mkdir()
    data = rules.new_settings(local={'path': str(folder), 'mount': {}})
    data['tested'] = rules.selected(data)
    (root / '_lab/backup-settings.json').write_text(rules.dump(data))
    (root / '_lab/backup-recipient.txt').write_text('age1test\n')
    return root, folder


def run(host, session_factory, root, folder):
    cfg = {'system': {'uid': 0, 'gid': 0, 'username': 'root'}}
    with ExitStack() as stack:
        for item in (patch.object(manager, 'root', return_value=root), patch.object(manager, 'configured', return_value=cfg),
                     patch.object(manager, 'estimate_size', return_value=0), patch.object(manager, 'local_directory', return_value=folder),
                     patch.object(manager, 'upload'), patch.object(manager, 'retain_remote'), patch.object(manager, 'retain_local'),
                     patch.object(backup_session, 'Session', session_factory)):
            stack.enter_context(item)
        return backup_run.run(host)


class WholeRun(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root, self.folder = setup(Path(self.temp.name))
        self.addCleanup(self.temp.cleanup)
        self.staging = self.folder  # a local destination is where the archive is made

    def go(self, host, **kw):
        host.resume = self.root / '_lab/backup-resume.json'
        sessions = []

        def factory(*a, **k):
            session = FakeSession(host, directory=self.staging, **kw)
            sessions.append(session)
            return session
        return run(host, factory, self.root, self.folder), sessions[0]

    def test_a_good_run_records_the_time_away_of_every_group(self):
        host = FakeHost()
        record, session = self.go(host)
        self.assertEqual([g['name'] for g in record['groups']], ['core', 'app:blog', 'app:video', 'app:wiki'])
        self.assertTrue(all('stopped_s' in g and 'copy_s' in g and 'size' in g for g in record['groups']))
        self.assertEqual(record['stopped_s'], record['groups'][0]['stopped_s'])
        saved = json.loads((self.root / '_lab/backup-result.json').read_text())
        self.assertEqual(saved['groups'], record['groups'])
        self.assertEqual([g['name'] for g in session.finished], ['core', 'app:blog', 'app:video', 'app:wiki'])
        self.assertFalse((self.root / '_lab/backup-resume.json').exists(), 'every service runs, nothing is left to recover')
        self.assertFalse(host.stopped)

    def test_the_notice_lists_every_app_with_its_time_before_anything_stops(self):
        host = FakeHost()
        self.go(host)
        level, title, body = host.notes[0]
        self.assertEqual((level, title), ('info', 'Backup starting'))
        for word in ('The core services stop for ', 'Pi-hole too', 'blog', 'video', 'wiki'):
            self.assertIn(word, body)
        self.assertIn('Then your applications stop one at a time', body)
        self.assertNotIn('\u2014', body)

    def test_the_big_app_has_the_long_estimate_and_the_others_do_not(self):
        host = FakeHost()
        self.go(host)
        body = host.notes[0][2]
        self.assertRegex(body, r'video about 1 h')
        self.assertRegex(body, r'blog about 1 min')

    def test_a_second_run_uses_the_measured_speed(self):
        host = FakeHost()
        self.go(host)
        host2 = FakeHost()
        self.go(host2)
        self.assertIn('video about 1 h', host.notes[0][2])
        self.assertIn('video about 1 min', host2.notes[0][2])

    def test_a_core_that_does_not_return_is_critical_and_the_archive_is_thrown_away(self):
        host = FakeHost(stuck=['pihole'])
        with self.assertRaises(RuntimeError) as caught:
            self.go(host)
        self.assertIn('pihole', str(caught.exception))
        titles = [(level, title) for level, title, _ in host.notes]
        self.assertIn(('critical', 'Services did not start'), titles)
        self.assertIn(('critical', 'Backup failed'), titles)
        saved = json.loads((self.root / '_lab/backup-result.json').read_text())
        self.assertEqual((saved['restart_failures'], set(saved['targets'].values()), saved['archive']), (['pihole'], {'FAILED'}, ''))
        self.assertNotIn(('stop', 'blog'), host.log)
        self.assertTrue((self.root / '_lab/backup-resume.json').exists(), 'the recovery command still knows what to start')
        self.assertFalse(any(call[0] == 'push' for call in host.log))

    def test_an_app_that_does_not_return_is_critical_and_the_backup_is_good(self):
        host = FakeHost(stuck=['video'])
        with self.assertRaises(RuntimeError) as caught:
            self.go(host)
        self.assertIn('video', str(caught.exception))
        self.assertEqual([(level, title) for level, title, _ in host.notes], [('info', 'Backup starting'), ('critical', 'Services did not start'), ('info', 'Backup finished')])
        saved = json.loads((self.root / '_lab/backup-result.json').read_text())
        self.assertEqual((saved['restart_failures'], set(saved['targets'].values())), (['video'], {'VERIFIED'}))
        self.assertEqual(list(json.loads((self.root / '_lab/backup-resume.json').read_text())), ['video'], 'only that one is left to start')

    def test_the_failed_run_throws_the_unfinished_archive_away(self):
        host = FakeHost(stuck=['pihole'])
        holder = []

        def factory(*a, **k):
            holder.append(FakeSession(host, directory=self.staging))
            return holder[0]
        with self.assertRaises(RuntimeError):
            run(host, factory, self.root, self.folder)
        self.assertTrue(holder[0].aborted)
        self.assertIsNone(holder[0].finished)

    def test_ctrl_c_during_an_app_starts_everything_again(self):
        host = FakeHost()
        with self.assertRaises(KeyboardInterrupt):
            self.go(host, interrupt_in='app:video')
        self.assertFalse(host.stopped, 'the app that was stopped runs again')
        self.assertIn(('start', 'video'), host.log)
        self.assertEqual(host.log[-1], ('maintenance', False))
        self.assertFalse((self.root / '_lab/backup-resume.json').exists())

    def test_an_error_while_copying_the_core_starts_it_again_and_reports(self):
        host = FakeHost()
        with self.assertRaises(RuntimeError) as caught:
            self.go(host, fail_in='core')
        self.assertIn('Data changed', str(caught.exception))
        self.assertFalse(host.stopped)
        self.assertNotIn(('stop', 'video'), host.log)
        self.assertEqual(host.notes[-1][:2], ('critical', 'Backup failed'))

    def test_how_long_each_part_was_away_for_the_bot(self):
        host = FakeHost()
        record, _ = self.go(host)
        self.assertEqual([what for what, _ in backup_run.downtimes(record)][::2], ['The core services', 'video'])
        self.assertEqual(len(backup_run.downtimes(record)), 4)
        self.assertRegex(backup_run.downtimes(record)[0][1], r'^\d+ (s|min)')


if __name__ == '__main__':
    unittest.main()
