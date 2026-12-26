"""What every network system needs (src/network_systems/) and static_ip.py: running a program, finding it, the plan of a change."""
from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

SBIN = '/usr/local/sbin:/usr/sbin:/sbin'


def run(args, **kw):
    kw.setdefault('capture_output', True)
    kw.setdefault('text', True)
    kw.setdefault('check', False)
    kw.setdefault('stdin', subprocess.DEVNULL)
    if 'env' not in kw:
        kw['env'] = {**os.environ, 'PATH': os.environ.get('PATH', '') + ':' + SBIN}
    return subprocess.run([str(a) for a in args], **kw)


def which(name: str):
    """Where a program is. The settings run as the owner, and on Debian /usr/sbin (ifup, ifdown, netplan) is not in
    the PATH of a normal user, but the same programs are found and run by root in step 5."""
    return shutil.which(name) or shutil.which(name, path=SBIN)


def active(unit: str) -> bool:
    return run(['systemctl', 'is-active', '--quiet', unit]).returncode == 0


@dataclass
class Plan:
    system: str
    interface: str
    address: str
    prefix: int
    gateway: str
    dns: list
    path: Path
    content: str
    mode: int
    apply: list = field(default_factory=list)   # commands that make the file take effect
    undo: list = field(default_factory=list)    # commands that make the removal of the file take effect
    original: str | None = None                  # ifupdown: the text of the existing file that is changed (None: new file)
    pre: list = field(default_factory=list)      # commands that must run before the file is changed
    resolv: Path | None = None                   # ifupdown: resolv.conf, which the DHCP client empties when it stops
