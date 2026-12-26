"""7.3: the notice of a new melSanKel release in `mlsk watch`."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[1] / 'src'), str(Path(__file__).parent)]
import release_check as check
import watch
import watch_settings

DAY = 86400.0
NOW = 1_800_000_000.0
LS = 'a1\trefs/tags/v0.1.0\nb2\trefs/tags/v0.2.0\nc3\trefs/tags/v0.10.0\nd4\trefs/tags/nightly\n'


class Host(watch.Host):
    def __init__(self, root, answer=LS):
        super().__init__(root)
        self.answer, self.asked = answer, 0

    def is_root(self):
        return True

    def release_tags(self):
        self.asked += 1
        return self.answer


class Record(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / '_lab').mkdir()

    def test_tags_are_read_from_ls_remote_and_numbers_are_compared_as_numbers(self):
        record = check.refresh(self.root, NOW, lambda: LS)
        self.assertEqual(record['latest'], 'v0.10.0')
        self.assertEqual(check.newer(record, '0.2.0'), 'v0.10.0')
        self.assertIsNone(check.newer(record, '0.10.0'))
        self.assertIsNone(check.newer({}, '0.1.0'))

    def test_an_unreachable_repository_keeps_what_was_known_and_retries_in_an_hour(self):
        check.refresh(self.root, NOW, lambda: LS)
        record = check.refresh(self.root, NOW + DAY, lambda: None)
        self.assertEqual((record['latest'], record['reached']), ('v0.10.0', False))
        self.assertFalse(check.due(record, NOW + DAY + 1800, 1))
        self.assertTrue(check.due(record, NOW + DAY + 3600, 1))

    def test_when_it_is_due(self):
        good = {'time': NOW, 'latest': 'v0.1.0', 'reached': True}
        self.assertFalse(check.due(good, NOW + 0.5 * DAY, 1))
        self.assertTrue(check.due(good, NOW + DAY, 1))
        self.assertTrue(check.due({}, NOW, 1))
        self.assertFalse(check.due({}, NOW, 0))

    def test_a_broken_file_is_no_record(self):
        (self.root / check.FILE).write_text('[]')
        self.assertEqual(check.load(self.root), {})

    def test_the_message_names_the_command_and_the_notes(self):
        text = check.message('v0.2.0', '0.1.0')
        self.assertIn('Update on the server: mlsk self-update', text)
        self.assertIn('/releases/tag/v0.2.0', text)
        self.assertIn('test release', text)
        self.assertNotIn('test release', check.message('v1.2.0', '1.0.0'))
        self.assertNotIn('\u2014', text)


class Reading(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / '_lab').mkdir()
        self.settings = watch_settings.defaults()

    def run_check(self, host, readonly=False):
        return watch.check_release(watch.Context(host, self.settings, {}, NOW, readonly=readonly))[0]

    def test_a_newer_release_is_an_information_with_a_link_and_its_own_key(self):
        reading = self.run_check(Host(self.root))
        self.assertEqual((reading.state, reading.key), ('info', 'release-v0.10.0'))
        self.assertTrue(reading.url.endswith('/releases/tag/v0.10.0'))
        self.assertEqual(watch.TEXT['release'][0], 'A new melSanKel release')

    def test_the_repository_is_asked_once_a_day_not_every_run(self):
        host = Host(self.root)
        self.run_check(host)
        self.run_check(host)
        self.assertEqual(host.asked, 1)

    def test_the_interactive_view_asks_nobody(self):
        host = Host(self.root)
        self.assertEqual(self.run_check(host, readonly=True).state, 'ok')
        self.assertEqual(host.asked, 0)

    def test_no_answer_is_no_alarm(self):
        reading = self.run_check(Host(self.root, answer=None))
        self.assertEqual(reading.state, 'ok')

    def test_the_check_can_be_switched_off(self):
        self.settings['release.check_days'] = 0
        host = Host(self.root)
        self.assertEqual(self.run_check(host).state, 'skipped')
        self.assertEqual(host.asked, 0)

    def test_the_message_is_sent_once_and_a_still_newer_release_speaks_again(self):
        first = self.run_check(Host(self.root, 'a\trefs/tags/v0.2.0\n'))
        entry, message = watch.step(first, None, NOW)
        self.assertEqual(message[2], 'info')
        again, silent = watch.step(first, entry, NOW + 100)
        self.assertIsNone(silent)
        second = watch.Reading('release-v0.3.0', 'release', 'New release', 'info', 'x')
        self.assertIsNotNone(watch.step(second, None, NOW + 200)[1], 'a new key is a new message')

    def test_the_check_is_part_of_the_run(self):
        self.assertIn(watch.check_release, watch.CHECKS)


if __name__ == '__main__':
    unittest.main()
