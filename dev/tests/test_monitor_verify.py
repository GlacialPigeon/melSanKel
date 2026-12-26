#!/usr/bin/env python3
"""Step 7 checks that Uptime Kuma has the monitor of a service. AutoKuma creates it at its next sync, and a slow Kuma
answers late (found on a VM: `wud` failed at once), so the check asks again for a while."""
import contextlib, io, json, subprocess, sys, tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
from cli import base as cli_base
from cli import kuma as cli_kuma
from cli import services as cli_services
import time

SECRET = 'PRIVATE_PASSWORD'


def run(replies):
    """Run monitor('wud', True) with one reply per attempt. Returns (error, attempts, pauses)."""
    with tempfile.TemporaryDirectory() as name:
        root = Path(name)
        (root / 'autokuma/monitors').mkdir(parents=True)
        (root / 'autokuma/monitors/wud.json').write_text(json.dumps({'name': 'WUD', 'url': 'https://wud', 'active': False}))
        (root / 'autokuma/.env').write_text(f'AUTOKUMA__KUMA__USERNAME=ubuntu\nAUTOKUMA__KUMA__PASSWORD={SECRET}\n')
        clock = {'now': 0.0}
        attempts = []

        def compose(*args, **kw):
            attempts.append(kw['input'])
            reply = replies[min(len(attempts) - 1, len(replies) - 1)]
            if reply == 'timeout':
                raise subprocess.TimeoutExpired('docker', 40)
            return SimpleNamespace(returncode=0 if reply == 'VERIFIED' else 1, stdout=reply, stderr='')

        def sleep(seconds):
            clock['now'] += seconds

        error = None
        with patch.object(cli_base, 'ROOT', root), patch.object(cli_base, 'app'), patch.object(cli_services, 'is_running', return_value=True), \
             patch.object(cli_base, 'compose', side_effect=compose), patch.object(time, 'sleep', side_effect=sleep) as slept, \
             patch.object(time, 'monotonic', side_effect=lambda: clock['now']), contextlib.redirect_stdout(io.StringIO()):
            try:
                cli_kuma.monitor('wud', True)
            except RuntimeError as failure:
                error = str(failure)
        assert SECRET not in (error or '')
        return error, len(attempts), slept.call_count


# the monitor is there at once: one attempt, no pause
assert run(['VERIFIED']) == (None, 1, 0)
# AutoKuma has not synced yet (FAILED), the Kuma is slow (timeout), then it works
assert run(['FAILED', 'timeout', 'FAILED', 'VERIFIED']) == (None, 4, 3)
# never: stops after the time given, with the way forward and no secret
error, attempts, pauses = run(['FAILED'])
assert error.startswith('Uptime Kuma monitoring could not be verified: wud') and 'mlsk logs autokuma' in error
assert (attempts, pauses) == (15, 14), (attempts, pauses)   # every 10 s for 150 s
# the script logs in even when Kuma does not announce the login
source = Path(cli_kuma.__file__).read_text()
assert "socket.once('connect', () => setTimeout(sendLogin, 5000))" in source and "socket.once('loginRequired', sendLogin)" in source
print('MONITOR VERIFY OK: first try, retries until AutoKuma syncs, timeouts counted, give up with a way forward, login without announcement')
