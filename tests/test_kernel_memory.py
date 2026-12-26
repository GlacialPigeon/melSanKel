#!/usr/bin/env python3
"""Raspberry Pi: the boot line gets the options that count the memory of containers, and the removal takes out only those."""
import io
import contextlib
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
os.environ['LC_ALL'] = 'C.UTF-8'
import host_checks
import kernel_memory as km

LINE = 'console=serial0,115200 root=PARTUUID=1234-02 rootwait'
WITHOUT, WITH = 'cpuset cpu io pids', 'cpuset cpu io memory pids'
PI, STARTED = 'Raspberry Pi 4 Model B Rev 1.5', 'coherent_pool=1M cgroup_disable=memory ' + LINE


class Line(unittest.TestCase):
    def test_the_options_go_to_the_end_of_the_first_line(self):
        for rest in ('', '\n', '\nsecond line\n'):
            changed = km.added(LINE + rest, km.OPTIONS)
            self.assertEqual(changed, LINE + ' cgroup_enable=memory cgroup_memory=1' + rest)
            self.assertEqual(km.removed(changed, km.OPTIONS), LINE + rest)

    def test_only_what_was_added_is_taken_out(self):
        self.assertEqual(km.removed(LINE + ' cgroup_enable=memory cgroup_memory=1 quiet\n', ['cgroup_memory=1']), LINE + ' cgroup_enable=memory quiet\n')
        self.assertEqual(km.removed('cgroup_enable=cpuset ' + LINE, km.OPTIONS), 'cgroup_enable=cpuset ' + LINE)

    def test_when_the_options_are_needed(self):
        self.assertEqual(km.missing(PI, LINE, STARTED, False), list(km.OPTIONS))
        self.assertEqual(km.missing(PI, LINE + ' cgroup_memory=1', STARTED, False), ['cgroup_enable=memory'])
        self.assertEqual(km.missing(PI, km.added(LINE, km.OPTIONS), STARTED, False), [], 'only the restart is missing')
        self.assertEqual(km.missing('Some other board', LINE, STARTED, False), [])
        self.assertEqual(km.missing(PI, LINE, LINE, True), [], 'a kernel that counts by itself')
        # After an uninstall without a restart the kernel still counts, but the next start would not
        self.assertEqual(km.missing(PI, LINE, STARTED + ' cgroup_enable=memory cgroup_memory=1', True), list(km.OPTIONS))

    def test_both_forms_of_the_kernel_are_read(self):
        self.assertTrue(km.counting(WITH, ''))
        self.assertFalse(km.counting(WITHOUT, ''))
        self.assertTrue(km.counting('', '#subsys_name hierarchy num_cgroups enabled\nmemory 3 50 1\n'))
        self.assertFalse(km.counting('', '#subsys_name hierarchy num_cgroups enabled\nmemory 0 1 0\n'))


class Server(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.file, self.restart = Path(temp.name) / 'cmdline.txt', Path(temp.name) / 'reboot-required'
        self.file.write_text(LINE + '\n')
        self.files = {'/sys/fs/cgroup/cgroup.controllers': WITHOUT, '/proc/cgroups': '', '/proc/cmdline': STARTED}
        self.events = []

        def record(path, options, state):
            self.events.append({'kind': 'kernel_options', 'path': path, 'added': options, 'status': state})
        for patcher in (patch.object(km, 'CMDLINE', self.file), patch.object(km, 'RESTART', self.restart), patch.object(host_checks, '_model', lambda: PI),
                        patch.object(host_checks, '_read', lambda path: self.files.get(path, '')), patch.object(km.change_journal, 'record_kernel_options', record)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_the_whole_way_and_back(self):
        self.assertFalse(km.waiting())
        self.assertTrue(km.enable())
        self.assertEqual(self.file.read_text(), LINE + ' cgroup_enable=memory cgroup_memory=1\n')
        self.assertEqual([e['status'] for e in self.events], ['planned', 'applied'])
        self.assertTrue(self.restart.exists() and km.waiting())
        self.assertFalse(km.enable(), 'a second run changes nothing')
        self.files['/sys/fs/cgroup/cgroup.controllers'] = WITH
        self.assertFalse(km.waiting(), 'after the restart nothing is missing')
        self.file.write_text(self.file.read_text().replace('rootwait', 'rootwait quiet'))  # a later change of the owner
        self.assertEqual(km.undo(self.events), [{'path': str(self.file), 'status': 'REVERTED'}])
        self.assertEqual(self.file.read_text(), LINE + ' quiet\n')
        self.assertEqual(sorted(path.name for path in self.file.parent.iterdir()), ['cmdline.txt', 'reboot-required'])

    def test_options_of_the_owner_are_not_ours(self):
        mine = km.added(LINE + '\n', km.OPTIONS)
        self.file.write_text(mine)
        self.assertFalse(km.enable())
        self.assertEqual((km.undo(self.events), self.file.read_text(), self.events), ([], mine, []))

    def test_another_server_is_left_alone(self):
        with patch.object(host_checks, '_model', lambda: 'Orange Pi 5'):
            self.assertFalse(km.enable())
        self.file.unlink()
        self.assertFalse(km.enable())
        self.assertFalse(km.waiting())
        self.assertEqual((self.events, self.restart.exists()), ([], False))

    def test_a_file_that_cannot_be_written_never_stops_the_installation(self):
        out = io.StringIO()
        with patch.object(km.os, 'replace', side_effect=OSError(30, 'Read-only file system')), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            self.assertEqual(km.main(['enable']), 0)
        self.assertIn('Beszel will not show the memory of your services', out.getvalue())
        self.assertEqual((self.file.read_text(), self.restart.exists()), (LINE + '\n', False))
        self.assertEqual(km.undo(self.events)[0]['status'], 'REVERTED')
        self.file.unlink()
        self.assertEqual(km.undo(self.events)[0]['status'], 'MANUAL_REVIEW')

    def test_step_two_turns_it_on(self):
        system = (ROOT / 'scripts/system.sh').read_text()
        self.assertLess(system.index('kernel_memory.py" enable'), system.index('complete system'))
        self.assertIn('kernel_memory.undo(events)', (ROOT / 'src/rollback_host.py').read_text())


if __name__ == '__main__':
    unittest.main()
