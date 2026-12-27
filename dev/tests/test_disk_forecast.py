#!/usr/bin/env python3
"""A3: the server says in time that a disk will be full (src/disk_forecast.py and the check in src/watch.py). Offline."""
import datetime
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT / 'dev/tests')]
import disk_forecast as forecast
import watch
import watch_settings

GIB = 1024 ** 3
START = datetime.datetime(2026, 12, 1, 9, 0).timestamp()


class Days(unittest.TestCase):
    def after(self, *free):
        tracker = {}
        for day, gib in enumerate(free):
            for minute in (0, 5):  # the checks run every five minutes, only the first look of a day counts
                forecast.note(tracker, START + day * 86400 + minute * 60, int((gib - minute) * GIB))
        return tracker

    def look(self, *free):
        return forecast.look(self.after(*free), int(free[-1] * GIB))

    def test_needs_three_full_days(self):
        self.assertIsNone(self.look(100))
        self.assertIsNone(self.look(100, 96, 92))
        found = self.look(100, 96, 92, 88)
        self.assertAlmostEqual(found.per_day / GIB, 4)
        self.assertAlmostEqual(found.days, 22)

    def test_one_big_copy_is_no_growth(self):
        self.assertIsNone(self.look(100, 100, 20, 20, 20).days)
        self.assertAlmostEqual(self.look(100, 99, 19, 18, 17).per_day / GIB, 1)

    def test_a_disk_that_does_not_grow_has_no_day(self):
        self.assertIsNone(self.look(50, 50, 50, 50).days)
        self.assertIsNone(self.look(50, 55, 60, 65).days)

    def test_only_the_last_week_counts(self):
        tracker = self.after(200, 190, 180, 170, 160, 159, 158, 157, 156, 155, 154, 153)
        self.assertEqual(len(tracker['days']), forecast.DAYS + 1)
        self.assertAlmostEqual(forecast.look(tracker, 153 * GIB).per_day / GIB, 1)

    def test_days_without_a_look_are_spread(self):
        tracker = {}
        for day, gib in ((0, 100), (1, 98), (5, 90), (6, 88), (7, 86)):
            forecast.note(tracker, START + day * 86400, gib * GIB)
        self.assertAlmostEqual(forecast.look(tracker, 86 * GIB).per_day / GIB, 2)

    def test_a_wrong_clock_starts_again(self):
        tracker = self.after(100, 96, 92, 88)
        forecast.note(tracker, START - 86400 * 30, 80 * GIB)
        self.assertEqual(len(tracker['days']), 1)
        self.assertIsNone(forecast.look(tracker, 80 * GIB))

    def test_words(self):
        self.assertEqual([forecast.in_words(value) for value in (0.2, 1, 6.8)], ['about 1 day', 'about 1 day', 'about 7 days'])
        self.assertEqual([forecast.size(value * GIB) for value in (4.04, 1.5, 0.3)], ['4 GiB', '1.5 GiB', '307 MiB'])


class Host(watch.Host):
    def __init__(self, root):
        self.root, self.usage = root, {'dev': 1, 'used_pct': 60.0, 'free': 40 * GIB, 'inode_pct': 5.0}

    def fs(self, path):
        return self.usage


class Check(unittest.TestCase):
    def run_days(self, days):
        """[(day, title, text)] of what is said while the disk goes on like this: (used %, free GiB) for every day."""
        with tempfile.TemporaryDirectory() as folder:
            host, state, said = Host(Path(folder)), watch.new_state(), []
            for day, (used, free) in enumerate(days):
                host.usage = {**host.usage, 'used_pct': used, 'free': int(free * GIB)}
                for minute in (0, 5):
                    now = START + day * 86400 + minute * 60
                    readings = watch.check_disk_and_inodes(watch.Context(host, watch_settings.defaults(), state, now))
                    said += [(day, message['title'], message['body']) for message in watch.apply(readings, state, now)]
            self.readings = {reading.key: reading for reading in readings}
            return said

    def test_it_is_said_once_with_the_day(self):
        said = self.run_days([(59, 44.3), (63, 40.3), (67, 36.3), (69, 32.3), (71, 28.3), (72, 27.3)])
        self.assertEqual([day for day, *_ in said], [3])
        self.assertEqual(said[0][1], 'The disk will be full soon')
        said = self.run_days([(59, 40.3), (63, 36.3), (67, 32.3), (71, 28.3)])
        self.assertEqual(said[0][2], 'The system disk is 71% full, 28.3 GiB free. It grew by about 4 GiB a day and would be full in about 7 days.\n'
                                     'See what can be deleted: mlsk clean --dry-run')
        self.assertEqual(self.readings['disk-soon-system'].figure, 'about 4 GiB a day, full in about 7 days')

    def test_a_disk_that_fills_slowly_is_silent(self):
        self.assertEqual(self.run_days([(50, 100), (51, 99), (52, 98), (53, 97)]), [])
        self.assertEqual(self.readings['disk-soon-system'].figure, 'about 1 GiB a day')

    def test_the_full_disk_has_one_message(self):
        said = self.run_days([(72, 28), (76, 24), (79, 20.5), (81, 19), (83, 17)])
        titles = [title for _, title, _ in said]
        self.assertEqual(titles, ['The disk is filling up'])
        self.assertIn('would be full in about', said[0][2])

    def test_it_ends_silently(self):
        said = self.run_days([(59, 40), (63, 36), (67, 32), (71, 28), (40, 60), (40, 60), (40, 60), (40, 60)])
        self.assertEqual([title for _, title, _ in said], ['The disk will be full soon'])
        self.assertEqual(self.readings['disk-soon-system'].state, 'ok')


if __name__ == '__main__':
    unittest.main()
