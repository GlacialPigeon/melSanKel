"""Mute (5.2) and the history of what was sent (5.1): the rules, and their effect on `notifications.notify`."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'src')]
import notifications
import notify_history as history
import notify_mute as mute
import plugins


class Duration(unittest.TestCase):
    def test_accepted(self):
        self.assertEqual(mute.parse_duration('30m'), 1800)
        self.assertEqual(mute.parse_duration('2h'), 7200)
        self.assertEqual(mute.parse_duration('1h30m'), 5400)
        self.assertEqual(mute.parse_duration(' 24h '), 86400)

    def test_refused(self):
        for bad in ('', 'soon', '0m', '25h', '30s', '2 hours', '-1h', 'h2', '2h x', '1d'):
            with self.subTest(bad=bad), self.assertRaises(mute.MuteError):
                mute.parse_duration(bad)


class Rules(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / '_lab').mkdir()

    def test_no_file_no_mute(self):
        self.assertFalse(mute.blocks(self.root, 'info'))
        self.assertEqual(mute.describe(None), 'Messages are not muted.')

    def test_critical_still_comes_unless_all(self):
        mute.start(self.root, 3600, now=1000)
        for level in ('info', 'warning', 'recovery'):
            self.assertTrue(mute.blocks(self.root, level, now=1500))
        self.assertFalse(mute.blocks(self.root, 'critical', now=1500))
        mute.start(self.root, 3600, everything=True, now=1000)
        self.assertTrue(mute.blocks(self.root, 'critical', now=1500))

    def test_it_ends_by_itself(self):
        mute.start(self.root, 60, now=1000)
        self.assertFalse(mute.blocks(self.root, 'info', now=1061))
        self.assertIsNone(mute.active(self.root, now=1061))

    def test_stop(self):
        mute.start(self.root, 3600, now=1000)
        mute.stop(self.root)
        mute.stop(self.root)
        self.assertFalse(mute.blocks(self.root, 'info', now=1001))

    def test_a_damaged_file_never_hides_messages(self):
        (self.root / mute.FILE).write_text('{not json')
        self.assertFalse(mute.blocks(self.root, 'warning'))

    def test_the_file_is_private_and_describe_is_plain(self):
        mute.start(self.root, 5400, now=1000)
        self.assertEqual((self.root / mute.FILE).stat().st_mode & 0o777, 0o600)
        text = mute.describe(mute.active(self.root, now=1000), now=1000)
        self.assertEqual(text, 'Muted for 1 h 30 min more (critical messages still come).')
        self.assertNotIn('\u2014', text)


class History(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / '_lab').mkdir()

    def test_newest_first_with_the_fields(self):
        history.record(self.root, 'info', 'ntfy', 'SENT', 'one', now=1000)
        history.record(self.root, 'critical', 'telegram', 'FAILED', 'two', now=1001)
        rows = history.read(self.root, now=1002)
        self.assertEqual([r['title'] for r in rows], ['two', 'one'])
        self.assertEqual(rows[0], {'time': 1001, 'level': 'critical', 'channel': 'telegram', 'result': 'FAILED', 'title': 'two'})

    def test_at_most_200_shown_and_the_file_stays_small(self):
        for n in range(700):
            history.record(self.root, 'info', 'ntfy', 'SENT', f'm{n}', now=1000 + n)
        self.assertEqual(len(history.read(self.root, now=2000)), 200)
        self.assertLessEqual(len((self.root / history.FILE).read_text().splitlines()), 2 * history.KEEP)

    def test_nothing_older_than_90_days(self):
        history.record(self.root, 'info', 'ntfy', 'SENT', 'old', now=1000)
        later = 1000 + 91 * 86400
        history.record(self.root, 'info', 'ntfy', 'SENT', 'new', now=later)
        self.assertEqual([r['title'] for r in history.read(self.root, now=later)], ['new'])

    def test_secrets_are_removed_and_the_title_is_cut(self):
        history.record(self.root, 'info', 'ntfy', 'SENT', 'token=abcdef123456 ' + 'x' * 500, now=1000)
        title = history.read(self.root, now=1000)[0]['title']
        self.assertNotIn('abcdef123456', title)
        self.assertLessEqual(len(title), history.TITLE)

    def test_a_broken_line_is_skipped(self):
        history.record(self.root, 'info', 'ntfy', 'SENT', 'ok', now=1000)
        with (self.root / history.FILE).open('a') as stream:
            stream.write('{broken\n')
        self.assertEqual(len(history.read(self.root, now=1001)), 1)

    def test_recording_never_raises(self):
        history.record(Path('/nonexistent/folder'), 'info', 'ntfy', 'SENT', 'x')


class Notify(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / '_lab').mkdir()
        self.sent = []
        self.fakes = [mock.Mock(ID=name, send=lambda *a, _n=name: self.sent.append(_n)) for name in ('ntfy', 'telegram')]
        for patcher in (mock.patch.object(plugins, 'load', return_value=self.fakes), mock.patch.object(notifications, 'channel', return_value='both'),
                        mock.patch.object(notifications, 'root', return_value=self.root)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_every_send_is_in_the_history(self):
        notifications.notify('warning', 'Disk is full', 'body')
        rows = history.read(self.root)
        self.assertEqual({(r['channel'], r['result']) for r in rows}, {('ntfy', 'SENT'), ('telegram', 'SENT')})

    def test_muted_messages_are_not_sent_on_either_channel_but_are_in_the_history(self):
        mute.start(self.root, 3600)
        result = notifications.notify('warning', 'Quiet please', 'body', strict=True)
        self.assertEqual(result, {'ntfy': 'MUTED', 'telegram': 'MUTED'})
        self.assertEqual(self.sent, [])
        self.assertEqual({r['result'] for r in history.read(self.root)}, {'MUTED'})

    def test_critical_passes_a_normal_mute_but_not_mute_all(self):
        mute.start(self.root, 3600)
        self.assertEqual(notifications.notify('critical', 'Disk full', 'b'), {'ntfy': 'SENT', 'telegram': 'SENT'})
        mute.start(self.root, 3600, everything=True)
        self.assertEqual(notifications.notify('critical', 'Disk full', 'b'), {'ntfy': 'MUTED', 'telegram': 'MUTED'})

    def test_a_failed_send_is_recorded_as_failed(self):
        def boom(*a):
            raise OSError('down')
        self.fakes[0].send = boom
        with mock.patch.object(notifications, '_log_failure'):
            notifications.notify('info', 't', 'b', strict=False)
        self.assertIn(('ntfy', 'FAILED'), {(r['channel'], r['result']) for r in history.read(self.root)})


class Owner(unittest.TestCase):
    """Root (the checks, the bot) and the user (`mlsk notify`) write the same two files."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / '_lab').mkdir()

    def test_what_root_writes_belongs_to_the_owner_of_the_folder(self):
        import file_owner
        owner, given = (self.root / '_lab').stat(), []
        with mock.patch.object(file_owner.os, 'geteuid', lambda: 0), mock.patch.object(file_owner.os, 'chown', lambda path, uid, gid: given.append((uid, gid))):
            history.record(self.root, 'info', 'ntfy', 'SENT', 'One')
            mute.start(self.root, 3600)
        self.assertEqual(given, [(owner.st_uid, owner.st_gid)] * 2)

    def test_a_history_that_cannot_be_read_is_not_written_over(self):
        for number in range(5):
            history.record(self.root, 'info', 'ntfy', 'SENT', f'Message {number}')
        with mock.patch.object(Path, 'read_text', side_effect=PermissionError(13, 'Permission denied')):
            history.record(self.root, 'info', 'ntfy', 'SENT', 'From a command without sudo')
            self.assertEqual(history.read(self.root), [])
        self.assertEqual(len(history.read(self.root)), 5)


if __name__ == '__main__':
    unittest.main()
