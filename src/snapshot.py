#!/usr/bin/env python3
"""Developer tool (12.5): a snapshot of the server before the first installation, and the difference afterwards.

    bash install.sh snapshot            save the state of this server (before installing)
    bash install.sh snapshot diff       compare the server now with that snapshot (`--all`: and what is left out of it)

After `uninstall` and `reset` the difference should be empty, apart from the named exceptions (the clone of the
repository and the snapshot itself, the backups). Whatever else is listed was left behind by the installation.

The snapshot is a local file in the clone (`.snapshots/`), readable by the installing user only. It holds names, sizes
and times, account names, package names, link names, firewall rules, listening ports and unit names; the only Tailscale values kept
are the two settings melSanKel changes. No file contents, no secrets.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import pwd
import re
import subprocess
import sys
from pathlib import Path

import packages
from terminal_format import blank_line, columns, command_block, error, heading, output, status

VERSION = 2
FOLDER = '.snapshots'
DEFAULT_NAME = 'before'
# The folders whose content is listed (12.5). The home folder of the user is added: ~/.config.
TREES = ('/etc', '/var/lib', '/usr/local', '/root')
# Single files outside of them that the installation changes: the boot line of a Raspberry Pi (src/raspberry_pi.py).
FILES = ('/boot/firmware/cmdline.txt',)
# Changes on every machine all the time and says nothing about the installation. Shown in the report, never hidden.
NOISE = ('/var/lib/apt/lists', '/var/lib/systemd', '/var/lib/dpkg/lock', '/var/lib/dhcp', '/var/lib/NetworkManager',
         '/var/lib/logrotate', '/var/lib/man-db', '/var/lib/private', '/var/lib/cloud', '/etc/machine-id', '/etc/ssh/ssh_host',
         '/etc/resolv.conf', '/etc/mtab', '/etc/.pwd.lock', '/etc/ld.so.cache', '/etc/alternatives',
         '/root/.bash_history', '/root/.viminfo', '/root/.lesshst', '/root/.cache',
         # The previous version of the account files, kept by every groupadd, gpasswd and useradd.
         '/etc/group-', '/etc/gshadow-', '/etc/passwd-', '/etc/shadow-', '/etc/subuid-', '/etc/subgid-',
         # dpkg rewrites its list with every package; the packages themselves are compared by name and version.
         '/var/lib/dpkg/status', '/var/lib/dpkg/status-old',
         # apt-listchanges of Debian fills its list once and then turns its own timer off.
         '/var/lib/apt/listchanges', '/var/lib/apt/listchanges-old', '/etc/systemd/system/timers.target.wants/apt-listchanges.timer',
         # Time stamps of the daily apt jobs and the state file of snapd, both rewritten by Ubuntu itself.
         '/var/lib/apt/daily_lock', '/var/lib/apt/periodic', '/var/lib/snapd/state.json',
         # An empty folder that the removal of any package with an AppArmor profile cleans up.
         '/etc/apparmor.d/disable')
# The same for units: every login is a scope of its own.
NOISE_UNITS = re.compile(r'session-[0-9a-z]+\.scope|apt-listchanges\.timer')


def run(args) -> str:
    try:
        done = subprocess.run(args, capture_output=True, text=True, timeout=60, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return ''
    return done.stdout if done.returncode == 0 else ''


def walk(trees, files=()):
    """{path: [size, mtime]} for files, folders and links; nothing is followed."""
    found = {}
    for path in files:
        try:
            info = os.lstat(path)
        except OSError:
            continue
        found[path] = [info.st_size, int(info.st_mtime)]
    for tree in trees:
        if not os.path.isdir(tree):
            continue
        for root, directories, files in os.walk(tree, followlinks=False):
            for name in (*directories, *files):
                path = os.path.join(root, name)
                try:
                    info = os.lstat(path)
                except OSError:
                    continue
                found[path] = [info.st_size if not os.path.isdir(path) or os.path.islink(path) else 0, int(info.st_mtime)]
    return found


def normalized_rules(text: str) -> list[str]:
    """Firewall rules without counters and comments (they change with every packet)."""
    lines = []
    for line in text.splitlines():
        line = re.sub(r'\[\d+:\d+\]', '[0:0]', line.strip())
        if line and not line.startswith('#'):
            lines.append(line)
    return lines


def listening(text: str) -> list[str]:
    """`ss -tlnp` as `address process` without process ids."""
    found = []
    for line in text.splitlines()[1:]:
        fields = line.split()
        if len(fields) >= 4:
            process = re.sub(r'pid=\d+,?|fd=\d+', '', ' '.join(fields[5:])).strip()
            found.append(f'{fields[3]} {process}'.strip())
    return sorted(found)


def tailscale_settings(text: str):
    try:
        prefs = json.loads(text)
    except ValueError:
        return None
    return {'AdvertiseRoutes': prefs.get('AdvertiseRoutes') or [], 'CorpDNS': prefs.get('CorpDNS')}


def collect(user: str, home: str, *, command=run, tree=walk) -> dict:
    installed = packages.versions(command(packages.LIST))
    groups = command(['id', '-nG', user]).split()
    return {
        'version': VERSION,
        'taken': datetime.datetime.now(datetime.timezone.utc).isoformat(),
        'user': user,
        'packages': {'installed': installed, 'manual': sorted(command(packages.MANUAL).split())},
        'links': sorted(line.split(':')[1].strip().split('@')[0] for line in command(['ip', '-o', 'link']).splitlines() if ':' in line),
        'firewall': {'iptables': normalized_rules(command(['iptables-save'])), 'nft': normalized_rules(command(['nft', 'list', 'ruleset']))},
        'listening': listening(command(['ss', '-tlnp'])),
        'units': dict(sorted((fields[0], fields[1]) for fields in (line.split() for line in command(
            ['systemctl', 'list-unit-files', '--no-legend', '--no-pager']).splitlines()) if len(fields) >= 2)),
        'files': tree((*TREES, os.path.join(home, '.config')), FILES),
        'accounts': sorted(line.split(':')[0] for line in command(['getent', 'passwd']).splitlines() if ':' in line),
        'groups': groups,
        'group_docker': command(['getent', 'group', 'docker']).strip(),
        'tailscale': tailscale_settings(command(['tailscale', 'debug', 'prefs'])),
    }


def exceptions(clone: str, home: str, local_backups: str = '') -> list[str]:
    """What is allowed to differ: the clone, the snapshots, the local backups."""
    listed = [os.path.join(home, 'melSanKel_backups')]
    if local_backups:
        listed.append(local_backups)
    if clone:
        listed.append(clone)
    return listed


def _under(path: str, prefixes) -> bool:
    return any(path == prefix or path.startswith(prefix.rstrip('/') + '/') or (prefix.endswith('_host') and path.startswith(prefix))
               for prefix in prefixes)


def compare(before: dict, after: dict, allowed=()) -> dict:
    """What is different. Every key is a list; an empty report means nothing was left behind."""
    report = {}
    if 'accounts' in before:  # not in a snapshot from before 1 January 2027
        report['Accounts added'] = sorted(set(after['accounts']) - set(before['accounts']))
        report['Accounts removed'] = sorted(set(before['accounts']) - set(after['accounts']))
    a, b = before['packages']['installed'], after['packages']['installed']
    report['Packages added'] = sorted(f'{name} {b[name]}' for name in b.keys() - a.keys())
    report['Packages removed'] = sorted(f'{name} {a[name]}' for name in a.keys() - b.keys())
    report['Packages with another version'] = sorted(f'{name} {a[name]} -> {b[name]}' for name in a.keys() & b.keys() if a[name] != b[name])
    manual_before, manual_after = set(before['packages']['manual']), set(after['packages']['manual'])
    report['Packages newly marked manual (apt-mark)'] = sorted((manual_after - manual_before) & set(a))
    report['Packages no longer marked manual'] = sorted((manual_before - manual_after) & set(b))
    report['Network links added'] = sorted(set(after['links']) - set(before['links']))
    report['Network links removed'] = sorted(set(before['links']) - set(after['links']))
    for kind in ('iptables', 'nft'):
        old, new = before['firewall'][kind], after['firewall'][kind]
        report[f'Firewall rules added ({kind})'] = [line for line in new if line not in old]
        report[f'Firewall rules removed ({kind})'] = [line for line in old if line not in new]
    report['Listening ports added'] = sorted(set(after['listening']) - set(before['listening']))
    report['Listening ports removed'] = sorted(set(before['listening']) - set(after['listening']))
    units_before, units_after = ({name: state for name, state in side['units'].items() if not NOISE_UNITS.fullmatch(name)} for side in (before, after))
    report['Unit files added'] = sorted(units_after.keys() - units_before.keys())
    report['Unit files removed'] = sorted(units_before.keys() - units_after.keys())
    report['Unit files with another state'] = sorted(f'{n} {units_before[n]} -> {units_after[n]}' for n in units_before.keys() & units_after.keys()
                                                   if units_before[n] != units_after[n])
    skip = (*allowed, *NOISE)
    old_files, new_files = before['files'], after['files']
    report['Files added'] = sorted(p for p in new_files.keys() - old_files.keys() if not _under(p, skip))
    report['Files removed'] = sorted(p for p in old_files.keys() - new_files.keys() if not _under(p, skip))
    report['Files with another size'] = sorted(f'{p} {old_files[p][0]} -> {new_files[p][0]}' for p in old_files.keys() & new_files.keys()
                                               if old_files[p][0] != new_files[p][0] and not _under(p, skip))
    report['Groups of the user'] = ([f'{" ".join(before["groups"])} -> {" ".join(after["groups"])}']
                                    if sorted(before['groups']) != sorted(after['groups']) else [])
    report['The docker group'] = ([f'{before["group_docker"] or "none"} -> {after["group_docker"] or "none"}']
                                  if before['group_docker'].split(':')[:1] != after['group_docker'].split(':')[:1]
                                  or bool(before['group_docker']) != bool(after['group_docker']) else [])
    report['Tailscale settings'] = ([f'{before["tailscale"]} -> {after["tailscale"]}'] if before['tailscale'] != after['tailscale'] else [])
    return {name: lines for name, lines in report.items() if lines}


# What a person calls the parts of a report, for the line with everything that is as before.
PARTS = (('accounts', 'Accounts'), ('packages', 'Packages'), ('files', 'Files'), ('network', 'Network links'), ('firewall', 'Firewall'),
         ('ports', 'Listening ports'), ('services', 'Unit files'))
SIZES = 'Files with another size'
SHOWN = 200


def show(report: dict, allowed=(), everything: bool = False, accounts: bool = True) -> None:
    """What is different comes first. What is never counted is only named in one line, or it looks as if it was left behind (finding 117).

    `accounts`: False for an older snapshot, which says nothing about them."""
    if report:
        heading('WHAT IS DIFFERENT SINCE THE SNAPSHOT')
        for name, lines in report.items():
            blank_line()
            output(f'  {name} ({len(lines)}):')
            if name == SIZES:
                columns([(path, f'{old} -> {new}') for path, old, _, new in (line.rsplit(' ', 3) for line in lines[:SHOWN])], indent='    ')
            else:
                for line in lines[:SHOWN]:
                    output('    ' + line)
            if len(lines) > SHOWN:
                output(f'    ... and {len(lines) - SHOWN} more')
        same = [part for part, start in PARTS if not any(name.startswith(start) for name in report) and (accounts or part != 'accounts')]
        if same:
            blank_line()
            output('  The same as before: ' + ', '.join(same))
    else:
        blank_line()
        status('', 'Nothing of melSanKel is left on this server', 'success')
    if not everything:
        blank_line()
        output('  Left out: your backups, this folder and what the system changes on its own.')
        output('  See the whole list: bash install.sh snapshot diff --all')
        return
    heading('LEFT OUT')
    output('  Yours, it stays:')
    blank_line()
    for path in allowed:
        output('    ' + path)
    blank_line()
    output('  The system changes this on its own:')
    blank_line()
    for path in (*NOISE, 'login sessions', 'apt-listchanges.timer'):
        output('    ' + path)


def path_for(clone: str, name: str) -> Path:
    if not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,30}', name):
        raise ValueError('A snapshot name has lowercase letters, digits, - and _ only.')
    return Path(clone) / FOLDER / f'{name}.json'


def save(data: dict, target: Path, owner: tuple[int, int] | None = None) -> None:
    target.parent.mkdir(mode=0o700, exist_ok=True)
    target.write_text(json.dumps(data, sort_keys=True))
    target.chmod(0o600)
    if owner is not None and os.geteuid() == 0:
        os.chown(target.parent, *owner)
        os.chown(target, *owner)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog='bash install.sh snapshot', description=__doc__.split('\n\n')[0])
    parser.add_argument('action', nargs='?', choices=('diff',), help='diff: compare the server now with the snapshot')
    parser.add_argument('--name', default=DEFAULT_NAME, help='name of the snapshot (default: before)')
    parser.add_argument('--replace', action='store_true', help='overwrite an existing snapshot')
    parser.add_argument('--all', action='store_true', help='diff: also list what is left out of the comparison')
    args = parser.parse_args(argv)
    if os.geteuid() != 0 or not os.environ.get('SUDO_USER'):
        error('Run: bash install.sh snapshot')
        return 1
    account = pwd.getpwnam(os.environ['SUDO_USER'])
    clone = os.environ.get('MLSK_ROOT') or str(Path(__file__).resolve().parent.parent)
    try:
        target = path_for(clone, args.name)
    except ValueError as exc:
        error(str(exc))
        return 2
    if args.action != 'diff':
        if target.exists() and not args.replace:
            error(f'A snapshot named {args.name} exists already: {target}\nUse --replace to take it again.')
            return 1
        data = collect(account.pw_name, account.pw_dir)
        save(data, target, (account.pw_uid, account.pw_gid))
        status('', f'Snapshot saved: {len(data["packages"]["installed"])} packages, {len(data["files"])} files, {len(data["listening"])} listening ports', 'success')
        blank_line()
        output('  After the installation, uninstall and reset, compare with:')
        blank_line()
        command_block('bash install.sh snapshot diff')
        return 0
    if not target.is_file() or target.is_symlink():
        error(f'There is no snapshot named {args.name}. Take one before the installation: bash install.sh snapshot')
        return 1
    before = json.loads(target.read_text())
    if before.get('version') != VERSION or before.get('user') != account.pw_name:
        error('This snapshot was made by another version or for another user.')
        return 1
    after = collect(account.pw_name, account.pw_dir)
    allowed = exceptions(clone, account.pw_dir)
    report = compare(before, after, allowed)
    show(report, allowed, args.all, 'accounts' in before)
    return 1 if report else 0


if __name__ == '__main__':
    sys.exit(main())
