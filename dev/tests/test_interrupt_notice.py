"""Ctrl+C at a question of the installation shows one notice, not two."""
from __future__ import annotations

import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
QUESTION = f'"{sys.executable}" "{ROOT}/src/interaction.py" "Ready?"'
OTHER = f'"{sys.executable}" -c "import time; print(\'working\', flush=True); time.sleep(20)"'


class Interrupt(unittest.TestCase):
    def interrupt(self, name, command, ready):
        source = (ROOT / 'scripts' / name).read_text()
        trap = re.search(r'^trap .* INT$', source, re.M).group(0)
        body = 'set -Eeuo pipefail\nresume_install_err() { echo RESUME >&2; }\n' + trap + \
               '\nrun_action() { if "$@"; then return 0; else code=$?; fi; exit "$code"; }\nstep() { ' + command + '; }\nrun_action step\necho CONTINUED\n'
        with tempfile.TemporaryFile('w+') as out:
            process = subprocess.Popen(['bash', '-c', body], stdin=subprocess.PIPE, stdout=out, stderr=subprocess.STDOUT,
                                       start_new_session=True, preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL),  # also in the background
                                       env={**os.environ, 'PYTHONUNBUFFERED': '1'})
            try:
                for _ in range(200):
                    out.seek(0)
                    if ready in out.read():
                        break
                    time.sleep(0.05)
                time.sleep(0.2)
                os.killpg(process.pid, signal.SIGINT)
                process.wait(timeout=10)
            finally:
                if process.poll() is None:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()
                process.stdin.close()
            out.seek(0)
            return process.returncode, out.read()

    def test_a_question_says_it_once(self):
        for name in ('continue.sh', 'restore.sh'):
            code, text = self.interrupt(name, QUESTION, 'Choice:')
            self.assertEqual(text.count('Installation paused'), 1, text)
            self.assertNotIn('interrupted', text)
            self.assertNotIn('RESUME', text)
            self.assertNotIn('CONTINUED', text)
            self.assertEqual(code, 0, text)

    def test_other_work_still_says_it_was_interrupted(self):
        for name in ('continue.sh', 'restore.sh'):
            code, text = self.interrupt(name, OTHER, 'working')
            self.assertEqual((code, text.count('interrupted'), text.count('RESUME')), (130, 1, 1), text)


if __name__ == '__main__':
    unittest.main()
