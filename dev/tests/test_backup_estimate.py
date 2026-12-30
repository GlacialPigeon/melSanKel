"""The estimate of the time away: measured speed, the cautious default, the warning, the texts (4.4)."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'src')]
import backup_estimate as est

MIB = 1024 ** 2
GIB = 1024 ** 3


def groups(**sizes):
    return [{'name': 'core' if name == 'core' else f'app:{name}', 'slugs': [name], 'size': size} for name, size in sizes.items()]


class Speed(unittest.TestCase):
    def test_no_earlier_backup_uses_the_default_and_says_so(self):
        result = est.estimate(groups(core=200 * MIB, blog=GIB), {})
        self.assertFalse(result['measured'])
        self.assertEqual(result['speed'], est.DEFAULT_SPEED)

    def test_an_old_record_without_groups_has_nothing_to_measure(self):
        self.assertFalse(est.estimate(groups(core=MIB), {'stopped_s': 120, 'size': 5})['measured'])

    def test_measured_speed_from_the_last_groups(self):
        previous = {'groups': [{'name': 'core', 'size': 600 * MIB, 'stopped_s': 280, 'copy_s': 120}, {'name': 'app:blog', 'size': 400 * MIB, 'stopped_s': 100, 'copy_s': 80}]}
        result = est.estimate(groups(core=100 * MIB, blog=1000 * MIB), previous)
        self.assertTrue(result['measured'])
        self.assertAlmostEqual(result['speed'] / MIB, 5, places=3)
        self.assertEqual([item['seconds'] for item in result['groups']], [160 + 20, 20 + 200])

    def test_a_small_backup_does_not_make_the_disk_look_slow(self):
        # found on a test VM: 20 MiB, 160 s away, and the next estimate said 1 MiB/s and 1 min
        previous = {'groups': [{'name': 'core', 'size': 20 * MIB, 'stopped_s': 160, 'copy_s': 1.2}]}
        result = est.estimate(groups(core=20 * MIB, video=80 * GIB), previous)
        self.assertEqual(result['speed'], est.DEFAULT_SPEED)
        self.assertEqual(result['groups'][0]['seconds'], 160)
        self.assertLess(result['groups'][1]['seconds'], 2 * 3600)
        self.assertEqual(est.rounded(result['groups'][0]['seconds']), 'about 3 min')

    def test_a_new_app_uses_the_measured_speed_and_the_fixed_overhead(self):
        previous = {'groups': [{'name': 'core', 'size': 1000 * MIB, 'stopped_s': 170, 'copy_s': 20}]}
        self.assertEqual(est.estimate(groups(core=0, blog=500 * MIB), previous)['groups'][1]['seconds'], est.APP_OVERHEAD + 10)

    def test_a_big_group_does_not_change_the_time_of_a_small_one(self):
        small = est.estimate(groups(core=10 * MIB, blog=MIB), {})['groups'][1]['seconds']
        big = est.estimate(groups(core=10 * MIB, blog=MIB, video=50 * GIB), {})['groups'][1]['seconds']
        self.assertEqual(small, big)

    def test_empty_groups_still_cost_the_overhead(self):
        self.assertEqual(est.estimate(groups(core=0), {})['groups'][0]['seconds'], est.CORE_OVERHEAD)


class Warning(unittest.TestCase):
    def test_an_application_that_does_not_run_is_only_copied(self):
        result = est.mark_idle(est.estimate(groups(core=MIB, blog=MIB, big=900 * GIB), {}), {'pihole': ['app'], 'blog': ['web']})
        lines = est.preview_lines(result, 15)
        self.assertIn('does not run, only copied', next(line for line in lines if 'big' in line))
        self.assertIn('about', next(line for line in lines if 'blog' in line))
        self.assertIn('The core services stop for about 3 minutes, Pi-hole included.', lines[0])
        self.assertFalse(any('would be stopped' in line for line in lines))

    def test_only_groups_over_the_limit(self):
        result = est.estimate(groups(core=MIB, blog=GIB, video=40 * GIB), {})
        self.assertEqual([item['slugs'] for item in est.slow(result, 15)], [['video']])
        self.assertEqual(est.slow(result, 600), [])

    def test_the_preview_names_the_slow_app_and_the_setting(self):
        result = est.estimate(groups(core=MIB, video=40 * GIB), {})
        text = '\n'.join(est.preview_lines(result, 15))
        self.assertIn('video', text)
        self.assertIn('! video would be stopped about', text)
        self.assertIn('mlsk config set backup.downtime', text)
        self.assertNotIn('\u2014', text)

    def test_no_warning_when_all_is_fast(self):
        self.assertNotIn('would be stopped', '\n'.join(est.preview_lines(est.estimate(groups(core=MIB, blog=MIB), {}), 15)))

    def test_sizes_are_information_only(self):
        text = '\n'.join(est.preview_lines(est.estimate(groups(core=300 * MIB, blog=3 * GIB), {}), 15))
        self.assertIn('blog: 3.00 GiB', text)

    def test_no_size_when_the_files_are_copied_apart(self):
        found = groups(core=MIB, cloud=MIB)
        found[1]['apart'] = True
        self.assertIn('    cloud: about 1 min', est.preview_lines(est.estimate(found, {}), 15))

    def test_the_time_in_a_sentence(self):
        self.assertEqual([est.spoken(s) for s in (5, 60, 170, 3600)], ['about 1 minute', 'about 1 minute', 'about 3 minutes', est.rounded(3600)])

    def test_without_user_applications_it_is_one_line(self):
        self.assertEqual(est.preview_lines(est.estimate(groups(core=300 * MIB), {}), 15), ['  All services stop for about 3 minutes, Pi-hole included.'])


class Texts(unittest.TestCase):
    def test_labels(self):
        self.assertEqual(est.label({'name': 'core', 'slugs': ['pihole']}), 'the core')
        self.assertEqual(est.label({'name': 'app:blog+wiki', 'slugs': ['blog', 'wiki']}), 'blog and wiki')


if __name__ == '__main__':
    unittest.main()
