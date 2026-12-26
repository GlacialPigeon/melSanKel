"""ifupdown (Debian without a desktop): the one `iface ... inet dhcp` line of the interface is replaced in the existing file."""
from __future__ import annotations

import glob
import os
import re
from pathlib import Path

from network_tools import Plan

ID = 'ifupdown'
ORDER = 40
INTERFACES = Path('/etc/network/interfaces')
RESOLV_CONF = Path('/etc/resolv.conf')
MARKER = '# melSanKel fixed the address of this server'  # in a file that existed before
_IFUPDOWN_KEYWORDS = ('auto', 'iface', 'mapping', 'source', 'source-directory', 'no-auto-down', 'no-scripts')


def _ifupdown_files(main: Path) -> list:
    """The main file and the files it includes with `source` / `source-directory` (relative paths are
    relative to the folder of the main file, as in ifupdown)."""
    files, seen = [], set()

    def add(path: Path):
        if path in seen or not path.is_file():
            return
        seen.add(path)
        files.append(path)
        try:
            lines = path.read_text().splitlines()
        except (OSError, UnicodeDecodeError):
            return
        for line in lines:
            words = line.split()
            if len(words) >= 2 and words[0] in ('source', 'source-directory'):
                for pattern in words[1:]:
                    base = Path(pattern) if os.path.isabs(pattern) else main.parent / pattern
                    if words[0] == 'source-directory':
                        found = [base / name for name in sorted(os.listdir(base))
                                 if re.fullmatch(r'[A-Za-z0-9_-]+', name)] if base.is_dir() else []
                    else:
                        found = [Path(name) for name in sorted(glob.glob(str(base)))]
                    for name in found:
                        add(name)

    add(main)
    return files


def _ifupdown_stanza(interface: str, main: Path = INTERFACES):
    """(file, text, line number) of the only `iface <interface> inet dhcp` stanza, or None.

    None when the interface has no such stanza, has more than one IPv4 stanza, the stanza has any option of
    its own (a hardware address, pre-up commands, ... are not guessed), or the file is written by cloud-init
    (it would write it again at the next boot)."""
    found = []
    for path in _ifupdown_files(main):
        try:
            text = path.read_text()
        except (OSError, UnicodeDecodeError):
            return None
        lines = text.splitlines()
        for number, line in enumerate(lines):
            words = line.split()
            if len(words) >= 4 and words[0] == 'iface' and words[1] == interface and words[2] == 'inet':
                options = []
                for following in lines[number + 1:]:
                    first = (following.split() or [''])[0]
                    if first in _IFUPDOWN_KEYWORDS or first.startswith('allow-'):
                        break
                    if first and not first.startswith('#'):
                        options.append(following)
                found.append((path, text, number, words[3], bool(options)))
    if len(found) != 1:
        return None
    path, text, number, method, options = found[0]
    if method != 'dhcp' or options or 'cloud-init' in text:
        return None
    return path, text, number


def runs(interface, host):
    found = host.which('ifup') and host.which('ifdown') and _ifupdown_stanza(interface, host.interfaces) is not None
    return True if found else None


def plan(new) -> Plan:
    found = _ifupdown_stanza(new.interface, new.interfaces)
    if found is None:
        raise ValueError('The network setup of this interface is not a plain DHCP stanza of ifupdown.')
    path, text, number = found
    lines = text.split('\n')
    lines[number:number + 1] = [
        f'{MARKER} (this was: iface {new.interface} inet dhcp)',
        f'iface {new.interface} inet static',
        f'    address {new.address}/{new.prefix}',
        f'    gateway {new.gateway}',
        f'    dns-nameservers {" ".join(new.dns)}']
    return Plan(ID, new.interface, new.address, new.prefix, new.gateway, new.dns, path, '\n'.join(lines), 0o644,
                apply=[['ifup', new.interface]],
                undo=[['ifdown', '--force', new.interface], ['ip', 'addr', 'flush', 'dev', new.interface], ['ifup', new.interface]],
                original=text, pre=[['ifdown', new.interface]], resolv=RESOLV_CONF)
