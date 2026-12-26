#!/usr/bin/env python3
"""The host checks hold the maintenance lock for a few seconds every five minutes: other commands wait for them, not refuse."""
import io
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

SRC = Path(__file__).resolve().parents[1] / 'src'
sys.path.insert(0, str(SRC))
import backup_manager as manager
from cli import telegram


class Lock(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        (root / '_lab').mkdir()
        for item in (patch.object(manager, 'root', lambda: root), patch.object(manager.os, 'geteuid', lambda: 1000)):
            item.start()
            self.addCleanup(item.stop)

    def hold(self, seconds, **options):
        """Another command that holds the lock. Returns when it has it."""
        ready = threading.Event()

        def work():
            with manager.operation_lock(**options):
                ready.set()
                time.sleep(seconds)
        thread = threading.Thread(target=work)
        thread.start()
        self.addCleanup(thread.join)
        self.assertTrue(ready.wait(5))

    def test_waits_for_the_checks(self):
        self.hold(0.6, checks=True)
        started, shown = time.monotonic(), io.StringIO()
        with redirect_stderr(shown), manager.operation_lock():
            self.assertGreater(time.monotonic() - started, 0.3)
        self.assertIn('checks are running', ' '.join(shown.getvalue().split()))

    def test_refuses_at_once_during_a_backup(self):
        self.hold(0.6)
        started = time.monotonic()
        with self.assertRaisesRegex(RuntimeError, 'Another melSanKel maintenance operation'):
            with manager.operation_lock():
                pass
        self.assertLess(time.monotonic() - started, 0.3)

    def test_the_wait_ends(self):
        self.hold(1.0, checks=True)
        with redirect_stderr(io.StringIO()), self.assertRaisesRegex(RuntimeError, 'Another melSanKel'):
            with manager.operation_lock(wait=0.2):
                pass

    def test_a_mark_left_by_earlier_checks_does_not_count(self):
        with manager.operation_lock(checks=True):
            pass
        self.hold(0.6)
        with self.assertRaises(RuntimeError):
            with manager.operation_lock():
                pass

    def test_the_bot_is_busy_during_a_backup_but_not_during_the_checks(self):
        system = telegram.BotSystem.__new__(telegram.BotSystem)
        self.assertFalse(system.busy())
        self.hold(0.5, checks=True)
        started = time.monotonic()
        self.assertFalse(system.busy())
        self.assertLess(time.monotonic() - started, 0.3)

    def test_the_bot_is_busy_during_a_backup(self):
        self.hold(0.3)
        self.assertTrue(telegram.BotSystem.__new__(telegram.BotSystem).busy())


if __name__ == '__main__':
    unittest.main()
