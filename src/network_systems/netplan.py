"""netplan (Ubuntu Server): one new file that is merged into the entry of the interface."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from network_tools import Plan

ID = 'netplan'
ORDER = 10  # first: netplan hands the interface to one of the others
DIRECTORY = Path('/etc/netplan')
NEW_FILE = DIRECTORY / '90-melsankel-static.yaml'
_NETPLAN_SECTIONS = ('ethernets', 'wifis', 'bridges', 'bonds', 'vlans', 'tunnels', 'modems')


def _networkmanager_generated(data) -> bool:
    """True for a netplan file that NetworkManager wrote for its own connections (Raspberry Pi OS: `90-NM-*.yaml`).

    Such a file only passes a NetworkManager connection through netplan (`renderer: NetworkManager`, `match`
    rules). It does not configure the device, so it must not hide that NetworkManager manages the interface."""
    network = (data or {}).get('network') or {}
    top = network.get('renderer')
    found = False
    for section in _NETPLAN_SECTIONS:
        group = network.get(section)
        if not isinstance(group, dict):
            continue
        for body in group.values():
            found = True
            if ((body or {}).get('renderer') or top) != 'NetworkManager':
                return False
    return found


def _sudo_cat(path: Path) -> str | None:
    """The text of a file that only root can read, or None. `sudo -n` first (works when sudo is remembered),
    then with the password prompt when somebody is at the terminal; sudo asks once and remembers."""
    for command in (['sudo', '-n', 'cat', str(path)], ['sudo', 'cat', str(path)]):
        if command[1] != '-n':
            if not sys.stdin.isatty():
                return None
            print('  Reading the network settings needs the administrator password.')
        try:
            result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            continue
        if result.returncode == 0 and result.stdout:
            return result.stdout
    return None


def _read_netplan(path: Path) -> str:
    """Netplan files are mode 0600 and the settings run as the user (found on Ubuntu Server: the address was
    never offered). When the file cannot be read, root reads it for us; if that fails the error stays."""
    try:
        return path.read_text()
    except PermissionError:
        text = _sudo_cat(path)
        if text is None:
            raise
        return text


def netplan_files(directory: Path = DIRECTORY) -> list:
    """The netplan files that configure devices themselves; the ones NetworkManager generated are left out.

    Works without PyYAML (it is installed only in step 2, after the settings are asked): a file named `90-NM-*`
    that says `renderer: NetworkManager` is the generated kind. Netplan files are readable only by root and the
    settings run as the user, so an unreadable `90-NM-*` file is taken as generated. Any other file that cannot
    be read stays in the list, so that the caller sees it and does not guess."""
    try:
        import yaml
    except ImportError:
        yaml = None
    files = []
    for path in sorted(directory.glob('*.yaml')):
        try:
            text = _read_netplan(path)
            if yaml is None:
                generated = path.name.startswith('90-NM-') and 'renderer: NetworkManager' in text
            else:
                generated = _networkmanager_generated(yaml.safe_load(text))
            if generated:
                continue
        except Exception:  # unreadable (netplan files are mode 0600, the settings run as the user) or invalid
            if path.name.startswith('90-NM-'):  # the name netplan gives to the files it generates for NetworkManager
                continue
        files.append(path)
    return files


def _interface_mac(interface: str) -> str:
    try:
        return Path(f'/sys/class/net/{interface}/address').read_text().strip().lower()
    except OSError:
        return ''


def _same_device(interface: str, name: str, body: dict, mac: str) -> bool:
    """One netplan entry describes exactly this interface. The id must be the interface name, because our file is
    merged into it by id (another id would describe the same device twice). Subiquity (Hyper-V, many VMs) writes
    `match: {macaddress: ...}` and `set-name`: that is the same device when the address is the one of this
    interface and the name it sets is the interface name. Any other `match` rule is not guessed."""
    if name != interface:
        return False
    match = (body or {}).get('match')
    if match is not None:
        address = str((match or {}).get('macaddress', '')).lower()
        if set(match or {}) != {'macaddress'} or not mac or address != mac:
            return False
    return (body or {}).get('set-name', interface) == interface


def _netplan_defines(interface: str, directory: Path = DIRECTORY, mac: str | None = None) -> bool | None:
    """True when every Ethernet entry in the netplan files describes the interface; None when unreadable.

    An entry with another id or an unknown `match` rule could describe the same device twice, so it is not supported
    (see `_same_device`). Files that NetworkManager generated are not counted (see `_networkmanager_generated`).
    """
    files = netplan_files(directory)
    if not files:
        return True
    try:
        import yaml
    except ImportError:
        return None
    for path in files:
        try:
            data = yaml.safe_load(_read_netplan(path)) or {}
        except (OSError, yaml.YAMLError):
            return None
        if not isinstance(data, dict):
            return None
        for name, body in ((data.get('network') or {}).get('ethernets') or {}).items():
            if not _same_device(interface, name, body, _interface_mac(interface) if mac is None else mac):
                return False
    return True


def runs(interface, host):
    if not (host.which('netplan') and netplan_files(host.netplan_dir)):
        return None
    return bool(_netplan_defines(interface, host.netplan_dir))


def plan(new) -> Plan:
    content = (
        'network:\n  version: 2\n  ethernets:\n'
        f'    {new.interface}:\n      dhcp4: false\n'
        f'      addresses: [{new.address}/{new.prefix}]\n'
        f'      routes:\n        - to: default\n          via: {new.gateway}\n'
        f'      nameservers:\n        addresses: [{", ".join(new.dns)}]\n')
    return Plan(ID, new.interface, new.address, new.prefix, new.gateway, new.dns, NEW_FILE, content, 0o600,
                apply=[['netplan', 'generate'], ['netplan', 'apply']], undo=[['netplan', 'apply']])
