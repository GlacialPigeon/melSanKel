"""The checks wait while a backup runs: nobody calls that a fault, and they run as soon as it ends. Found on the Raspberry Pi: four
backups in a row after a restart, and `mlsk status` said that the checks do not run."""
import contextlib
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT / 'dev/tests')]
import backup_manager
import checks_wait
import selftest
import server_status
import watch


class Wait(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / '_lab').mkdir()
        self.calls = []
        user = {'system': {'uid': os.getuid(), 'gid': os.getgid()}}
        for patched in (patch.object(checks_wait, 'FILE', self.root / 'waits'), patch.object(backup_manager, 'root', lambda: self.root),
                        patch.object(backup_manager, 'configured', lambda: user), patch.object(backup_manager.os, 'geteuid', lambda: 0),
                        patch.object(backup_manager.os, 'fchown', lambda *_: None), patch.object(watch, '_uptime', lambda: 40 * 60),
                        patch.object(checks_wait.subprocess, 'run', lambda args, **_: self.calls.append((args, self.free())))):
            patched.start()
            self.addCleanup(patched.stop)

    def free(self):
        """Whether the checks could take the lock now."""
        with contextlib.suppress(backup_manager.LockBusy), patch.object(checks_wait, 'run_now'):
            with backup_manager.operation_lock(checks=True, wait=0):
                return True
        return False

    def test_they_run_when_the_lock_is_free_again(self):
        with patch.object(checks_wait, 'run_now', lambda since, run=None, real=checks_wait.run_now: real(since, checks_wait.subprocess.run)):
            with backup_manager.operation_lock():
                self.assertFalse(self.free())
                checks_wait.note()
                self.assertEqual(self.calls, [])
            self.assertEqual(self.calls, [(['systemctl', 'start', '--no-block', 'melsankel-watch.service'], True)])
            self.calls.clear()
            time.sleep(0.02)
            with backup_manager.operation_lock():
                pass
            self.assertEqual(self.calls, [], 'nobody had to wait for this one')
            with contextlib.suppress(ValueError), backup_manager.operation_lock():
                checks_wait.note()
                raise ValueError('the backup failed')
            self.assertEqual(len(self.calls), 1, 'also after a failure')

    def test_waiting_is_no_fault(self):
        now = time.time()
        old = {**watch.new_state(), 'last_run': now - 30 * 60}
        self.assertFalse(server_status.checks_run(old, now))
        checks_wait.note()
        self.assertTrue(server_status.checks_run(old, now))
        self.assertFalse(server_status.checks_run(old, now + 21 * 60), 'the timer itself stopped')

    def test_the_selftest(self):
        now = time.time()
        context = type('Context', (), {'stacks': self.root, 'clock': staticmethod(lambda: now)})()
        with patch.object(watch, 'load_state', lambda _root: {**watch.new_state(), 'last_run': now - 30 * 60}):
            timer = lambda: next(item for item in selftest.host_check(context) if item.name == 'timer')
            self.assertEqual(timer().status, selftest.FAIL)
            checks_wait.note()
            self.assertEqual(timer().status, selftest.PASS)


if __name__ == '__main__':
    unittest.main()
