"""After a restore `sudo tailscale up` is shown only when this device is not signed in."""
import json
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent / 'src'))

import backup_restore  # noqa: E402


def answering(state):
    def run(*args, **kwargs):
        return subprocess.CompletedProcess(args, 0, stdout=json.dumps({'BackendState': state}))
    return run


class Tailscale(unittest.TestCase):
    def test_running_is_signed_in(self):
        self.assertTrue(backup_restore.tailscale_signed_in(answering('Running')))

    def test_other_states_are_not(self):
        for state in ('NeedsLogin', 'Stopped', 'NoState'):
            self.assertFalse(backup_restore.tailscale_signed_in(answering(state)), state)

    def test_no_tailscale_or_broken_output_is_not(self):
        def missing(*args, **kwargs):
            raise FileNotFoundError('tailscale')

        def broken(*args, **kwargs):
            return subprocess.CompletedProcess(args, 0, stdout='not json')
        self.assertFalse(backup_restore.tailscale_signed_in(missing))
        self.assertFalse(backup_restore.tailscale_signed_in(broken))


if __name__ == '__main__':
    unittest.main()
