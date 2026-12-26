#!/usr/bin/env python3
"""Step 8, Tailscale: Split DNS in the admin console, so that the devices find the services by name.

Only when the domain itself does not lead to this server (src/domain_address.py): then the devices ask Pi-hole for it.

The setting is read back (`tailscale dns status`) and the installation goes on only when it is right: without it the
computer of the owner does not find Vaultwarden in step 8. Only when Tailscale does not tell, the choice is trusted.
"""
from __future__ import annotations

import subprocess
import sys
import time

import domain_address
import interaction
from terminal_format import Progress, blank_line, columns, output, status, web_address
from watch import split_dns_state

ADMIN = 'https://login.tailscale.com/admin/dns'
WAIT, PAUSE = 20, 2  # seconds: a setting that was just saved needs a moment to reach this device


def read(domain: str, ip: str) -> str | None:
    """'ok', 'wrong' or None when this version of Tailscale does not tell."""
    try:
        done = subprocess.run(['tailscale', 'dns', 'status'], capture_output=True, text=True, timeout=15)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return split_dns_state(done.stdout, domain, ip) if done.returncode == 0 else None


def wait_for(domain: str, ip: str, *, sleep=time.sleep, attempts: int = WAIT // PAUSE) -> str | None:
    state = read(domain, ip)
    for _ in range(attempts):
        if state != 'wrong':
            break
        sleep(PAUSE)
        state = read(domain, ip)
    return state


def _choose(first: str) -> None:
    """Return for the first choice, pause for the second."""
    blank_line()
    output(f'  [1] {first}\n  [2] Pause installation\n')
    try:
        value = interaction.choice(('1', '2'))
    except EOFError:
        raise interaction.Paused() from None
    if value == '2':
        raise interaction.Paused()
    blank_line()


def needed(domain: str, ip: str, asker=domain_address.ask) -> bool:
    """False when the public DNS leads to this server: with the route, a device finds it from everywhere."""
    return ip not in (domain_address.public(domain, asker) or ())


def step(domain: str, ip: str, *, sleep=time.sleep) -> None:
    if not needed(domain, ip):
        return
    blank_line()
    state = read(domain, ip)
    if state != 'ok':  # an earlier installation or an interrupted one may have set it already
        output('  Now let your devices find the services by name. Open Tailscale and choose Network, DNS on the left:')
        web_address(ADMIN)
        output('  Choose Add nameserver, then Custom, and fill in:')
        columns([('Nameserver', ip), ('Restrict to domain', f'turn it on and enter {domain}')], indent='    ')
        blank_line()
        output('  The computer you use now also needs Tailscale, signed in to the same account.')
        _choose('Done, check it')
        while True:
            with Progress('Checking Split DNS') as progress:
                state = wait_for(domain, ip, sleep=sleep)
                progress.clear()
            if state != 'wrong':
                break
            status('', f'Split DNS does not send {domain} to {ip} yet', 'error')
            _choose('Check again')
    if state == 'ok':
        status('', f'Split DNS sends {domain} to {ip}', 'success')
    else:
        status('', 'Split DNS could not be checked, because Tailscale does not show it on this server', 'warning')


if __name__ == '__main__':
    try:
        step(sys.argv[1], sys.argv[2])
    except (interaction.Paused, KeyboardInterrupt):
        interaction.paused()
        sys.exit(3)
