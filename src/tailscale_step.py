#!/usr/bin/env python3
"""Step 3: sign this server in to Tailscale, and check the two settings the owner makes in the admin console.

    sudo python3 tailscale_step.py login
    sudo python3 tailscale_step.py settings HOSTNAME ADDRESS

The settings are read back from `tailscale status --json`: the approved route is in Self.PrimaryRoutes, and Self.KeyExpiry
is empty when the key does not expire. The installation goes on only when both are right: without the route no device
reaches the services away from home, and an expired key ends the connection of the server.
"""
from __future__ import annotations

import json
import subprocess
import sys
import time

import interaction
from terminal_format import Progress, blank_line, columns, error, output, status, web_address

ADMIN = 'https://login.tailscale.com/admin/machines'
WAIT, PAUSE = 20, 2  # seconds: a setting that was just saved needs a moment to reach this device
# What `tailscale up` says besides the address: the step has its own words for it.
_KNOWN = ('To authenticate, visit:', 'Success.', 'Some peers are advertising routes but --accept-routes is false')


def login(popen=subprocess.Popen) -> int:
    """`tailscale up`, with only the address and what is not expected on the screen."""
    process = popen(['tailscale', 'up', '--accept-dns=false'], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    said = ''
    try:
        for line in process.stdout:
            line = line.strip()
            if line.startswith('https://'):
                if not said.endswith(':'):  # an address with words of its own, such as an approval by an admin, keeps them
                    output('  Open this address in your browser and sign in:')
                web_address(line)
                said = ''
            elif line and line not in _KNOWN:
                output('  ' + line)
                said = line
        code = process.wait()
    except KeyboardInterrupt:
        process.terminate()
        process.wait()
        raise interaction.Paused() from None
    if code:
        error('Tailscale did not accept the sign-in.')
        return code
    status('', 'Signed in to Tailscale', 'success')
    blank_line()
    return 0


def _status(run) -> dict | None:
    """What Tailscale says about this device, or None when it does not answer or is not signed in."""
    try:
        done = run(['tailscale', 'status', '--json'], capture_output=True, text=True, timeout=15)
        data = json.loads(done.stdout) if done.returncode == 0 else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    if not isinstance(data, dict) or data.get('BackendState') != 'Running':
        return None
    return data.get('Self') or {}


def read(address: str, run=subprocess.run) -> tuple[bool, bool] | None:
    """(the route is approved, the key does not expire), or None when Tailscale does not answer."""
    me = _status(run)
    if me is None:
        return None
    return address + '/32' in (me.get('PrimaryRoutes') or []), not me.get('KeyExpiry')


def listed_as(host: str, run=subprocess.run) -> str:
    """The name of this device in the admin console: `HOST-1` while an older device called HOST is still listed there."""
    return ((_status(run) or {}).get('DNSName') or '').split('.')[0] or host


def wait_for(address: str, *, reader=read, sleep=time.sleep, attempts: int = WAIT // PAUSE):
    state = reader(address)
    for _ in range(attempts):
        if state == (True, True):
            break
        sleep(PAUSE)
        state = reader(address)
    return state


def show(address: str, state) -> None:
    """One line for every setting, as it really is."""
    if state is None:
        status('', 'Tailscale does not answer, so the settings could not be checked', 'error')
        return
    route, key = state
    status('', f'Route {address}/32 is ' + ('on' if route else 'still off'), 'success' if route else 'error')
    status('', 'Key expiry is ' + ('off' if key else 'still on'), 'success' if key else 'error')


def _choose(first: str) -> None:
    """Return for the first choice, pause for the second."""
    blank_line()
    output(f'  [1] {first}\n  [2] {interaction.leave()}\n')
    try:
        value = interaction.choice(('1', '2'))
    except EOFError:
        raise interaction.Paused() from None
    if value == '2':
        raise interaction.Paused()
    blank_line()


def settings(host: str, address: str, *, reader=read, namer=listed_as, sleep=time.sleep) -> None:
    state = reader(address)
    if state != (True, True):  # an earlier run may have been interrupted after both were made
        output('  Two settings are left. Open the admin console:')
        web_address(ADMIN)
        output(f'  Find {namer(host)}, click the three dots and choose:')
        columns([('Edit route settings', f'turn on {address}/32, so your devices can reach the services'),
                 ('Disable key expiry', 'otherwise the server disconnects after 180 days')], indent='    ')
        _choose('Done, check it')
        while True:
            with Progress('Checking the settings') as progress:
                state = wait_for(address, reader=reader, sleep=sleep)
                progress.clear()
            if state == (True, True):
                break
            show(address, state)
            _choose('Check again')
    show(address, state)


if __name__ == '__main__':
    try:
        if sys.argv[1:] == ['login']:
            sys.exit(login())
        if len(sys.argv) == 4 and sys.argv[1] == 'settings':
            settings(sys.argv[2], sys.argv[3])
            sys.exit(0)
        output('usage: tailscale_step.py login | settings HOSTNAME ADDRESS', file=sys.stderr)
        sys.exit(2)
    except (interaction.Paused, KeyboardInterrupt):
        interaction.paused()
        sys.exit(3)
