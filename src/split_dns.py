#!/usr/bin/env python3
"""Step 8, Tailscale: Split DNS in the admin console, so that the devices find the services by name.

Only when the domain itself does not lead to this server (src/domain_address.py): then the devices ask Pi-hole for it.
For a network away from home that hides private addresses, `mlsk access dns` shows the same setting later.

The setting is read back (`tailscale dns status`) and the installation goes on only when it is right: without it the
computer of the owner does not find Vaultwarden in step 8. Only when Tailscale does not tell, the choice is trusted.
"""
from __future__ import annotations

import subprocess
import sys
import time

import domain_address
import interaction
from terminal_format import Progress, blank_line, columns, heading, output, status, web_address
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


def _choose(first: str, last: str = 'Pause installation') -> None:
    """Return for the first choice, raise Paused for the second."""
    blank_line()
    output(f'  [1] {first}\n  [2] {last}\n')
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


def _what_to_enter(domain: str, ip: str) -> None:
    web_address(ADMIN)
    output('  Choose Add nameserver, then Custom, and fill in:')
    columns([('Nameserver', ip), ('Restrict to domain', f'turn it on and enter {domain}')], indent='    ')


def step(domain: str, ip: str, *, sleep=time.sleep) -> None:
    if not needed(domain, ip):
        status('', 'Your devices find the services by name, no nameserver is needed', 'success')
        output('    If they do not open in some other Wi-Fi: mlsk access dns')
        return
    blank_line()
    state = read(domain, ip)
    if state != 'ok':  # an earlier installation or an interrupted one may have set it already
        output('  Now let your devices find the services by name. Open Tailscale and choose Network, DNS on the left:')
        _what_to_enter(domain, ip)
        blank_line()
        output('  The computer you use now also needs Tailscale, signed in to the same account.')
        _choose('Done, check it')
    _until_right(domain, ip, state, sleep)


def guide(domain: str, ip: str, *, sleep=time.sleep) -> None:
    """`mlsk access dns`: the same setting for a person whose services do not open in some other network."""
    heading('NAMESERVER IN TAILSCALE')
    state = read(domain, ip)
    try:
        if state != 'ok':
            output('  Some routers hide addresses of a home network. This nameserver helps there.')
            blank_line()
            output('  Open Tailscale and choose Network, DNS on the left:')
            _what_to_enter(domain, ip)
            _choose('Done, check it', 'Cancel')
        _until_right(domain, ip, state, sleep, 'Cancel')
    except interaction.Paused:
        return


def _until_right(domain: str, ip: str, state: str | None, sleep, last: str = 'Pause installation') -> None:
    """Look until the setting is there, then say so."""
    if state != 'ok':
        while True:
            with Progress('Checking Split DNS') as progress:
                state = wait_for(domain, ip, sleep=sleep)
                progress.clear()
            if state != 'wrong':
                break
            status('', f'Split DNS does not send {domain} to {ip} yet', 'error')
            _choose('Check again', last)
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
