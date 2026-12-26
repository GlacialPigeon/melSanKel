"""NetworkManager (Raspberry Pi OS, Debian and Ubuntu with a desktop): one new connection profile with a higher priority."""
from __future__ import annotations

from pathlib import Path

import network_tools
from network_tools import Plan

ID = 'networkmanager'
ORDER = 20
PROFILE = 'melsankel-static'
NEW_FILE = Path('/etc/NetworkManager/system-connections') / f'{PROFILE}.nmconnection'


def runs(interface, host):
    if not (host.which('nmcli') and host.active('NetworkManager')):
        return None
    ethernet = host.nm_ethernet
    if ethernet is None:
        result = network_tools.run(['nmcli', '-t', '-f', 'DEVICE,TYPE', 'device'])
        ethernet = f'{interface}:ethernet' in result.stdout.split()
    return bool(ethernet)


def connection(interface) -> str:
    """The profile that is active now: the way back starts it again."""
    if not network_tools.which('nmcli'):
        return ''
    return network_tools.run(['nmcli', '-g', 'GENERAL.CONNECTION', 'device', 'show', interface]).stdout.strip()


def plan(new) -> Plan:
    content = (
        f'[connection]\nid={PROFILE}\ntype=ethernet\ninterface-name={new.interface}\n'
        'autoconnect=true\nautoconnect-priority=100\n\n'
        f'[ipv4]\nmethod=manual\naddress1={new.address}/{new.prefix},{new.gateway}\ndns={";".join(new.dns)};\n\n'
        '[ipv6]\nmethod=auto\n')
    back = [['nmcli', 'connection', 'up', new.previous_connection]] if new.previous_connection else []
    return Plan(ID, new.interface, new.address, new.prefix, new.gateway, new.dns, NEW_FILE, content, 0o600,
                apply=[['nmcli', 'connection', 'reload'], ['nmcli', 'connection', 'up', PROFILE]],
                undo=[['nmcli', 'connection', 'reload'], *back])
