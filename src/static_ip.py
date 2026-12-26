#!/usr/bin/env python3
"""A stable server address (11.1).

The address of the server must not change: the DNS records of Pi-hole, the
Split DNS entry, the Tailscale route (/32) and the service settings depend on
it. The owner chooses one of two ways in the wizard:

  router     the owner reserves the address in the router (DHCP reservation);
             melSanKel changes nothing on the network.
  installer  melSanKel writes a static configuration for the address the server
             has now, or moves it to another one first (server_address.py). Only for a wired interface on NetworkManager, netplan,
             systemd-networkd or ifupdown (Debian without a desktop); on
             anything else the wizard offers `router` only.

The change is one new file (ifupdown: the one `iface ... inet dhcp` line of the
interface is replaced, the old file is kept in the journal), recorded in the
change journal before it is written. A timer that undoes it is armed before the network is touched, and is
cancelled only after the address, the route and the router answer, so a lost
SSH connection repairs itself.

    python3 static_ip.py apply ROOT     # step 5, as root
"""
from __future__ import annotations

import contextlib
import glob
import ipaddress
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

NETPLAN_DIR = Path('/etc/netplan')
NM_DIR = Path('/etc/NetworkManager/system-connections')
NETWORKD_DIR = Path('/etc/systemd/network')
INTERFACES = Path('/etc/network/interfaces')
BACKUP = Path('/run/melsankel-interfaces.orig')
MARKER = '# melSanKel fixed the address of this server'  # in a file that existed before (ifupdown)
RESOLV_CONF = Path('/etc/resolv.conf')
PROFILE = 'melsankel-static'
NEW_FILES = (NETPLAN_DIR / '90-melsankel-static.yaml', NM_DIR / f'{PROFILE}.nmconnection', NETWORKD_DIR / '10-melsankel-static.network')
ROLLBACK_UNIT = 'melsankel-ip-rollback'
ROLLBACK_SECONDS = 120


def run(args, **kw):
    kw.setdefault('capture_output', True)
    kw.setdefault('text', True)
    kw.setdefault('check', False)
    kw.setdefault('stdin', subprocess.DEVNULL)
    if 'env' not in kw:
        kw['env'] = {**os.environ, 'PATH': os.environ.get('PATH', '') + ':' + SBIN}
    return subprocess.run([str(a) for a in args], **kw)


# --- what the server uses ----------------------------------------------------------------

SBIN = '/usr/local/sbin:/usr/sbin:/sbin'


def _which(name: str):
    """Where a program is. The settings run as the owner, and on Debian /usr/sbin (ifup, ifdown, netplan) is not in
    the PATH of a normal user, but the same programs are found and run by root in step 5."""
    return shutil.which(name) or shutil.which(name, path=SBIN)


def _active(unit: str) -> bool:
    return run(['systemctl', 'is-active', '--quiet', unit]).returncode == 0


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


def _netplan_files(directory: Path = NETPLAN_DIR) -> list:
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


def _netplan_defines(interface: str, directory: Path = NETPLAN_DIR, mac: str | None = None) -> bool | None:
    """True when every Ethernet entry in the netplan files describes the interface; None when unreadable.

    An entry with another id or an unknown `match` rule could describe the same device twice, so it is not supported
    (see `_same_device`). Files that NetworkManager generated are not counted (see `_networkmanager_generated`).
    """
    files = _netplan_files(directory)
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


def detect_system(interface: str, *, active=_active, which=None, netplan_dir: Path = NETPLAN_DIR,
                  nm_ethernet=None, interfaces: Path = INTERFACES) -> str:
    """'netplan', 'networkmanager', 'networkd', 'ifupdown' or '' (not supported: the owner reserves the address in the router)."""
    which = which or _which
    if not interface or interface.startswith(('wl', 'ww', 'tailscale', 'docker', 'br-', 'veth')):
        return ''
    if interface.startswith('wl'):
        return ''
    if which('netplan') and _netplan_files(netplan_dir):
        return 'netplan' if _netplan_defines(interface, netplan_dir) else ''
    if which('nmcli') and active('NetworkManager'):
        if nm_ethernet is None:
            result = run(['nmcli', '-t', '-f', 'DEVICE,TYPE', 'device'])
            nm_ethernet = f'{interface}:ethernet' in result.stdout.split()
        return 'networkmanager' if nm_ethernet else ''
    if active('systemd-networkd') and which('networkctl'):
        return 'networkd'
    if which('ifup') and which('ifdown') and _ifupdown_stanza(interface, interfaces) is not None:
        return 'ifupdown'
    return ''


# --- the file that melSanKel writes -----------------------------------------------------------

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


def build_plan(system: str, interface: str, address: str, prefix: int, gateway: str, dns: list,
               previous_connection: str = '', interfaces: Path = INTERFACES) -> Plan:
    """The one file for the chosen network system. Nothing is written here."""
    ipaddress.IPv4Address(address)
    ipaddress.IPv4Address(gateway)
    if not 8 <= prefix <= 30:
        raise ValueError('The network prefix is not suitable for a static address.')
    for server in dns:
        ipaddress.IPv4Address(server)
    if system == 'netplan':
        content = (
            'network:\n  version: 2\n  ethernets:\n'
            f'    {interface}:\n      dhcp4: false\n'
            f'      addresses: [{address}/{prefix}]\n'
            f'      routes:\n        - to: default\n          via: {gateway}\n'
            f'      nameservers:\n        addresses: [{", ".join(dns)}]\n')
        return Plan(system, interface, address, prefix, gateway, dns,
                    NEW_FILES[0], content, 0o600,
                    apply=[['netplan', 'generate'], ['netplan', 'apply']], undo=[['netplan', 'apply']])
    if system == 'networkmanager':
        content = (
            f'[connection]\nid={PROFILE}\ntype=ethernet\ninterface-name={interface}\n'
            'autoconnect=true\nautoconnect-priority=100\n\n'
            f'[ipv4]\nmethod=manual\naddress1={address}/{prefix},{gateway}\ndns={";".join(dns)};\n\n'
            '[ipv6]\nmethod=auto\n')
        back = [['nmcli', 'connection', 'up', previous_connection]] if previous_connection else []
        return Plan(system, interface, address, prefix, gateway, dns,
                    NEW_FILES[1], content, 0o600,
                    apply=[['nmcli', 'connection', 'reload'], ['nmcli', 'connection', 'up', PROFILE]],
                    undo=[['nmcli', 'connection', 'reload'], *back])
    if system == 'networkd':
        content = (
            f'[Match]\nName={interface}\n\n[Network]\nAddress={address}/{prefix}\nGateway={gateway}\n'
            + ''.join(f'DNS={server}\n' for server in dns))
        return Plan(system, interface, address, prefix, gateway, dns,
                    NEW_FILES[2], content, 0o644,
                    apply=[['networkctl', 'reload'], ['networkctl', 'reconfigure', interface]],
                    undo=[['networkctl', 'reload'], ['networkctl', 'reconfigure', interface]])
    if system == 'ifupdown':
        found = _ifupdown_stanza(interface, interfaces)
        if found is None:
            raise ValueError('The network setup of this interface is not a plain DHCP stanza of ifupdown.')
        path, text, number = found
        lines = text.split('\n')
        lines[number:number + 1] = [
            f'{MARKER} (this was: iface {interface} inet dhcp)',
            f'iface {interface} inet static',
            f'    address {address}/{prefix}',
            f'    gateway {gateway}',
            f'    dns-nameservers {" ".join(dns)}']
        return Plan(system, interface, address, prefix, gateway, dns, path, '\n'.join(lines), 0o644,
                    apply=[['ifup', interface]],
                    undo=[['ifdown', '--force', interface], ['ip', 'addr', 'flush', 'dev', interface], ['ifup', interface]],
                    original=text, pre=[['ifdown', interface]], resolv=RESOLV_CONF)
    raise ValueError('This network system is not supported.')


def current_values(interface: str):
    """(address, prefix, gateway, dns servers, active NetworkManager connection) as the server has them now."""
    addr = json.loads(run(['ip', '-j', '-4', 'addr', 'show', 'dev', interface]).stdout or '[]')
    infos = [a for nic in addr for a in nic.get('addr_info', []) if a.get('scope') == 'global']
    if len(infos) != 1:
        raise RuntimeError(f'{interface} does not have exactly one IPv4 address.')
    routes = json.loads(run(['ip', '-j', '-4', 'route', 'show', 'default', 'dev', interface]).stdout or '[]')
    gateways = [r['gateway'] for r in routes if r.get('gateway')]
    if len(gateways) != 1:
        raise RuntimeError(f'{interface} does not have exactly one default gateway.')
    servers = []
    try:
        for line in Path('/etc/resolv.conf').read_text().splitlines():
            parts = line.split()
            if len(parts) == 2 and parts[0] == 'nameserver' and not parts[1].startswith('127.'):
                try:
                    ipaddress.IPv4Address(parts[1])
                    servers.append(parts[1])
                except ValueError:
                    pass
    except OSError:
        pass
    connection = run(['nmcli', '-g', 'GENERAL.CONNECTION', 'device', 'show', interface]).stdout.strip() \
        if shutil.which('nmcli') else ''
    return infos[0]['local'], int(infos[0]['prefixlen']), gateways[0], servers or [gateways[0]], connection


# --- applying it safely -------------------------------------------------------------------------

def _reachable(plan: Plan, runner=run, sleep=time.sleep) -> bool:
    """The address and route are as planned and the router answers."""
    addr = json.loads(runner(['ip', '-j', '-4', 'addr', 'show', 'dev', plan.interface]).stdout or '[]')
    if not any(a.get('local') == plan.address for nic in addr for a in nic.get('addr_info', [])):
        return False
    routes = json.loads(runner(['ip', '-j', '-4', 'route', 'show', 'default', 'dev', plan.interface]).stdout or '[]')
    if not any(r.get('gateway') == plan.gateway for r in routes):
        return False
    try:
        return runner(['ping', '-c', '2', '-W', '2', plan.gateway]).returncode == 0
    except FileNotFoundError:  # a minimal Ubuntu Server has no ping
        return _router_answers_arp(plan, runner, sleep)


def _knock(address: str) -> None:
    """One empty packet to the router, so that the kernel has to ask for its hardware address."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
        try:
            sender.sendto(b'', (address, 9))
        except OSError:
            pass


def _router_answers_arp(plan: Plan, runner=run, sleep=time.sleep) -> bool:
    """The router answers with its hardware address. The entry known so far is dropped first: it proves nothing
    about the new setup."""
    runner(['ip', 'neigh', 'flush', 'to', plan.gateway, 'dev', plan.interface])
    _knock(plan.gateway)
    sleep(1)
    found = json.loads(runner(['ip', '-j', 'neigh', 'show', 'to', plan.gateway, 'dev', plan.interface]).stdout or '[]')
    return any(entry.get('lladdr') and not {'FAILED', 'INCOMPLETE'} & set(entry.get('state') or []) for entry in found)


def arm_rollback(plan: Plan, runner=run) -> bool:
    """A timer that removes the file and re-applies the old network setup if nobody cancels it."""
    undo = '; '.join(' '.join(_quote(part) for part in command) for command in plan.undo)
    script = (f'cp -p {_quote(str(BACKUP))} {_quote(str(plan.path))}; {undo}' if plan.original is not None
              else f'rm -f {_quote(str(plan.path))}; {undo}')
    result = runner(['systemd-run', f'--unit={ROLLBACK_UNIT}', f'--on-active={ROLLBACK_SECONDS}',
                     '/bin/sh', '-c', script])
    return result.returncode == 0


def cancel_rollback(runner=run) -> None:
    runner(['systemctl', 'stop', ROLLBACK_UNIT + '.timer'])


def _quote(value: str) -> str:
    import shlex
    return shlex.quote(value)


def _write(plan: Plan) -> None:
    """A new file is created (never over an existing one); an existing file is replaced in one step, with its mode."""
    if plan.original is None:
        fd = os.open(plan.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0), plan.mode)
        with os.fdopen(fd, 'w') as stream:
            stream.write(plan.content)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(plan.path, plan.mode)
        return
    _replace(plan.path, plan.content)


def _replace(path: Path, content: str) -> None:
    info = path.stat()
    temporary = path.with_name(path.name + '.melsankel-new')
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, 'O_NOFOLLOW', 0), 0o600)
    with os.fdopen(fd, 'w') as stream:
        stream.write(content)
        stream.flush()
        os.fsync(stream.fileno())
    os.chmod(temporary, info.st_mode & 0o7777)
    try:
        os.chown(temporary, info.st_uid, info.st_gid)
    except PermissionError:
        pass
    os.replace(temporary, path)


def apply_plan(plan: Plan, *, journal, runner=run, sleep=time.sleep) -> str:
    """Write, apply, check. Returns 'applied'; on any failure the old setup is restored and an error is raised.

    `journal` has `before(path)`, `after(path)` and `rollback(path)` (the change journal).
    """
    if plan.original is None and plan.path.exists():
        raise RuntimeError(f'{plan.path} already exists, and melSanKel did not create it. Nothing was changed.')
    if plan.original is not None and (not plan.path.is_file() or plan.path.read_text() != plan.original):
        raise RuntimeError(f'{plan.path} changed since it was read. Nothing was changed.')
    journal.before(str(plan.path))
    try:
        if plan.original is not None:
            fd = os.open(BACKUP, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, 'w') as stream:
                stream.write(plan.original)
                stream.flush()
                os.fsync(stream.fileno())
        if not arm_rollback(plan, runner):
            raise RuntimeError('The safety timer could not be set (systemd-run failed). Nothing was changed.')
    except BaseException:
        _forget(plan, journal)
        raise
    resolv_text = None
    try:
        if plan.resolv is not None and plan.resolv.is_file() and not plan.resolv.is_symlink():
            text = plan.resolv.read_text()
            journal.before(str(plan.resolv))
            resolv_text = text
        for command in plan.pre:
            result = runner(command)
            if result.returncode != 0:
                raise RuntimeError(f'`{" ".join(command)}` failed: {(result.stderr or result.stdout).strip()[-300:]}')
        _write(plan)
        for command in plan.apply:
            result = runner(command)
            if result.returncode != 0:
                raise RuntimeError(f'`{" ".join(command)}` failed: {(result.stderr or result.stdout).strip()[-300:]}')
        if resolv_text is not None:
            _keep_dns(plan)
        for _ in range(10):
            sleep(2)
            if _reachable(plan, runner, sleep):
                break
        else:
            raise RuntimeError('The server did not answer.')
    except BaseException as error:
        _revert(plan, journal, runner, resolv_text)
        error.reverted = True  # the step says so
        raise
    cancel_rollback(runner)
    _drop_backup(plan)
    journal.after(str(plan.path))
    if resolv_text is not None:
        journal.after(str(plan.resolv))
    return 'applied'


def _keep_dns(plan: Plan) -> None:
    """The DHCP client writes /etc/resolv.conf and empties it when it stops (dhcpcd: only the header is left), and
    `dns-nameservers` of a static stanza only counts with the package resolvconf. Without a nameserver the server cannot
    resolve any name, so the servers of the plan are added, after the lines that are there."""
    text = plan.resolv.read_text()
    if any(line.split()[:1] == ['nameserver'] for line in text.splitlines()):
        return
    _replace(plan.resolv, text.rstrip('\n') + '\n' + ''.join(f'nameserver {server}\n' for server in plan.dns))


def _drop_backup(plan: Plan) -> None:
    if plan.original is not None:
        try:
            BACKUP.unlink()
        except FileNotFoundError:
            pass


def _forget(plan: Plan, journal) -> None:
    """Nothing was changed: the journal record is closed (a new file: rolled back; an existing file: sealed as it was)."""
    _drop_backup(plan)
    if plan.original is None:
        journal.rollback(str(plan.path))
    else:
        journal.after(str(plan.path))


def _revert(plan: Plan, journal, runner=run, resolv_text=None) -> None:
    if plan.original is None:
        try:
            plan.path.unlink()
        except FileNotFoundError:
            pass
    else:
        _replace(plan.path, plan.original)
    for command in plan.undo:
        runner(command)
    cancel_rollback(runner)
    _drop_backup(plan)
    if resolv_text is not None:
        _replace(plan.resolv, resolv_text)
        journal.after(str(plan.resolv))
    if plan.original is None:
        journal.rollback(str(plan.path))
    else:
        journal.after(str(plan.path))


class Journal:
    """The change journal, called in this process (the installer runs this module as root)."""

    def before(self, path):
        import change_journal
        change_journal.before_file(path)

    def after(self, path):
        import change_journal
        change_journal.after_file(path)

    def rollback(self, path):
        import change_journal
        change_journal.rollback_file(path)


# --- the installation step ---------------------------------------------------------------------------

def show_reservation(address: str, interface: str) -> None:
    """What the owner enters in the router."""
    from terminal_format import blank_line, columns, output
    try:
        mac = Path(f'/sys/class/net/{interface}/address').read_text().strip()
    except OSError:
        mac = ''
    output('  Reserve this address in your router, so it never changes:')
    columns([('Address', address), *([('MAC address', mac)] if mac else [])], indent='    ')
    blank_line()
    output('  Routers call this DHCP reservation, address reservation or static lease.')


def _reserve_instead(config: dict) -> None:
    """The router keeps the address after all: that is saved, so every later text about the address is true."""
    import phase_state
    import setup_config
    config['network']['stable_ip'] = 'router'
    phase_state.keep_finished(lambda: setup_config.save(setup_config.config_path(), config, replace=True))
    show_reservation(config['network']['host_ip'], config['network']['interface'])


def _finished_before(address: str) -> Path | None:
    """The file of an attempt that succeeded while the SSH session was lost, so that the step was never noted as finished.
    The journal closes its record only after the server answered on the new setup."""
    import change_journal
    for item in change_journal.plan():
        path = Path(item['path']) if item.get('kind') == 'file' and item.get('status') == 'READY_TO_REVERT' else None
        if path is None or not path.is_file():
            continue
        content = path.read_bytes()  # the journal also holds files that are not text, such as the keys of the package sources
        if address.encode() in content and (path in NEW_FILES or MARKER.encode() in content):
            return path
    return None


@contextlib.contextmanager
def _without_the_terminal():
    """The change goes on when the SSH session is lost in the middle of it: half a network setup helps nobody."""
    before = signal.signal(signal.SIGHUP, signal.SIG_IGN)
    try:
        yield
    finally:
        signal.signal(signal.SIGHUP, before)


def _make_permanent(address: str, interface: str, system: str) -> Path:
    """Fix the address the server has now; returns the file that does it."""
    found_address, prefix, gateway, dns, connection = current_values(interface)
    if found_address != address:
        raise RuntimeError(f'The address of the server is now {found_address}, but {address} is saved.')
    plan = build_plan(system, interface, address, prefix, gateway, dns, connection)
    with _without_the_terminal():
        apply_plan(plan, journal=Journal())
    return plan.path


def _show_kept(address: str, path: Path, interface: str = '', reserve: bool | None = None) -> None:
    """The server keeps its address by itself. The router does not know that, and may give the same one to another device,
    unless the settings found out that it does not (`reserve` is False)."""
    from terminal_format import blank_line, command_block, output, status
    status('', f'The server keeps {address}, set in:', 'success')
    command_block(str(path))
    if reserve is False:
        return
    blank_line()
    if reserve:
        show_reservation(address, interface)
        return
    output('  Your router must not give this address to another device.')
    output('  Reserve it there, or start its DHCP range after it.')


def step(root: str) -> int:
    sys.path.insert(0, str(Path(root) / 'src'))
    from interaction import Paused, choice
    from setup_config import load
    from terminal_format import Progress, blank_line, command_block, output as print, status
    config = load()
    network = config['network']
    address, interface = network['host_ip'], network['interface']
    if network.get('stable_ip') == 'router':
        show_reservation(address, interface)
        return 0
    done = _finished_before(address)
    if done is not None:
        _show_kept(address, done, interface, network.get('reserve'))
        return 0
    system = detect_system(interface)
    if not system:
        status('', 'This network cannot be set up by melSanKel, so the router has to keep the address.', 'warning')
        blank_line()
        _reserve_instead(config)
        return 0
    # The owner chose this in the settings, so nothing is asked unless it fails.
    blank_line()
    print('  melSanKel now makes the current address of the server permanent. If your SSH session stops, '
          'connect again and run:')
    command_block('bash install.sh continue')
    blank_line()
    while True:
        try:
            with Progress('Setting the address') as progress:
                try:
                    path = _make_permanent(address, interface, system)
                finally:
                    progress.clear()
        except (RuntimeError, OSError, ValueError) as error:
            reason = str(error)
            reason = reason[:1].lower() + reason[1:] if reason.startswith('The ') else reason
            status('', f'The address could not be made permanent: {reason}', 'error', file=sys.stderr)
            if getattr(error, 'reverted', False):
                print('  The previous network settings are back.')
        else:
            _show_kept(address, path, interface, network.get('reserve'))
            return 0
        print('\n  [1] Try again\n  [2] Reserve it in my router instead\n  [3] Pause installation\n')
        try:
            selected = choice(('1', '2', '3'))
        except EOFError:
            raise Paused() from None
        if selected == '3':
            raise Paused()
        blank_line()
        if selected == '2':
            _reserve_instead(config)
            return 0


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) == 2 and argv[0] == 'apply':
        import interaction
        try:
            return step(argv[1])
        except (interaction.Paused, KeyboardInterrupt):
            interaction.paused()
            return 3
    print('usage: static_ip.py apply ROOT', file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main())
