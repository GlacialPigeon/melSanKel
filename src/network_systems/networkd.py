"""systemd-networkd: one new .network file that is read before the others."""
from __future__ import annotations

from pathlib import Path

from network_tools import Plan

ID = 'networkd'
ORDER = 30
NEW_FILE = Path('/etc/systemd/network/10-melsankel-static.network')


def runs(_interface, host):
    return True if host.active('systemd-networkd') and host.which('networkctl') else None


def plan(new) -> Plan:
    content = (
        f'[Match]\nName={new.interface}\n\n[Network]\nAddress={new.address}/{new.prefix}\nGateway={new.gateway}\n'
        + ''.join(f'DNS={server}\n' for server in new.dns))
    commands = [['networkctl', 'reload'], ['networkctl', 'reconfigure', new.interface]]
    return Plan(ID, new.interface, new.address, new.prefix, new.gateway, new.dns, NEW_FILE, content, 0o644,
                apply=commands, undo=[list(command) for command in commands])
