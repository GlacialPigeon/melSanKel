"""`uninstall --over-tailscale`: the removal goes on when the connection it was started from ends."""
import contextlib
import io
import os
import pty
import select
import signal
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
import rollback_host
import uninstall

TAILSCALE = {'SSH_CONNECTION': '100.101.102.103 50000 100.100.100.5 22'}
CONFIG = {'system': {'username': 'me'}, 'network': {'host_ip': '192.0.2.20'}, 'paths': {'stacks_dir': '/nowhere'}}


class OverTailscale(unittest.TestCase):
    def test_the_flag_lifts_the_block_and_lets_tailscale_go(self):
        with patch.dict(os.environ, TAILSCALE):
            self.assertTrue(rollback_host.session_kind() == 'tailscale' and rollback_host.ssh_on_tailscale())
            with patch.dict(os.environ, {rollback_host.OVER_TAILSCALE: '1'}):
                self.assertFalse(rollback_host.session_kind() != 'direct' or rollback_host.ssh_on_tailscale())

    def run_cli(self, **flags):
        out, asked = io.StringIO(), []
        with patch.dict(os.environ, TAILSCALE), patch.object(os, 'geteuid', return_value=0), patch.object(uninstall, 'load', return_value=CONFIG), \
                patch.object(uninstall, '_storage_availability', return_value=(True, '')), patch.object(uninstall, '_summary'), \
                patch.object(uninstall, 'remove', side_effect=lambda **values: asked.append(values) or {'status': 'COMPLETE', 'results': []}), \
                contextlib.redirect_stdout(out):
            code = uninstall.run_cli(**flags)
        return code, ' '.join(out.getvalue().split()), asked

    def test_without_the_flag_it_stops_and_names_the_flag(self):
        code, text, asked = self.run_cli()
        self.assertIn('your computer uses it for 192.0.2.20 too', ' '.join(text.split()))
        self.assertEqual((code, asked), (1, []))
        self.assertIn('bash install.sh uninstall --over-tailscale', text)

    def test_with_the_flag_it_starts(self):
        code, _, asked = self.run_cli(over_tailscale=True)
        self.assertEqual((code, asked), (0, [{'json_output': False, 'over_tailscale': True}]))

    def start(self, folder, work):
        """Run detach() and then `work` below a terminal of its own, like an SSH session."""
        # What other tests printed waits in the buffer when the output is a pipe. The child would write it to this terminal,
        # which one test never reads, and stand still when the terminal is full (failed on a VM only with `| grep`).
        sys.stdout.flush()
        pid, terminal = pty.fork()
        if pid == 0:
            try:
                os.environ['MLSK_ROOT'] = str(folder)
                uninstall.detach(CONFIG)
                work()
                sys.stdout.flush()
            finally:
                os._exit(7)
        return pid, terminal

    def wait(self, check, seconds=15):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if check():
                return True
            time.sleep(0.05)
        return False

    def test_the_removal_survives_the_end_of_the_connection(self):
        with tempfile.TemporaryDirectory(prefix='melsankel-detach-') as name:
            folder = Path(name)

            def work():
                (folder / 'started').touch()
                while not (folder / 'gone').exists():
                    time.sleep(0.05)
                print('still at work')
                (folder / 'finished').touch()
            pid, terminal = self.start(folder, work)
            self.assertTrue(self.wait((folder / 'started').exists))
            os.close(terminal)              # the connection ends
            os.killpg(pid, signal.SIGKILL)  # and everything that belongs to it
            os.waitpid(pid, 0)
            (folder / 'gone').touch()
            self.assertTrue(self.wait((folder / 'finished').exists), 'the removal stopped with the connection')
            self.assertTrue(self.wait(lambda: 'still at work' in (folder / 'uninstall.log').read_text()))
            self.assertEqual((folder / 'uninstall.log').stat().st_mode & 0o777, 0o600)

    def test_a_connection_that_stays_shows_the_output_and_the_result(self):
        with tempfile.TemporaryDirectory(prefix='melsankel-detach-') as name:
            pid, terminal = self.start(Path(name), lambda: print('every line'))
            shown = b''
            while select.select([terminal], [], [], 15)[0]:
                try:
                    part = os.read(terminal, 4096)
                except OSError:
                    break
                if not part:
                    break
                shown += part
            _, state = os.waitpid(pid, 0)
            os.close(terminal)
            self.assertIn(b'every line', shown)
            self.assertIn(b'ssh me@192.0.2.20', shown)
            self.assertEqual(os.waitstatus_to_exitcode(state), 7)


if __name__ == '__main__':
    unittest.main()
