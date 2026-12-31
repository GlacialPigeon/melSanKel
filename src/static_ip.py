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
             anything else the wizard offers `router` only. Each of them is one file in
             src/network_systems/.

The change is one new file (ifupdown: the one `iface ... inet dhcp` line of the
interface is replaced, the old file is kept in the journal), recorded in the
change journal before it is written. A timer that undoes it is armed before the network is touched, and is
cancelled only after the address, the route and the router answer, so a lost
SSH connection repairs itself.

    python3 static_ip.py apply ROOT     # step 5, as root
"""
from __future__ import annotations

import contextlib
import ipaddress
import json
import os
import signal
import socket
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import network_tools
import plugins
from network_tools import Plan, run

BACKUP = Path('/run/melsankel-interfaces.orig')
SYSTEMS = plugins.load('network_systems')
NEW_FILES = tuple(system.NEW_FILE for system in SYSTEMS if hasattr(system, 'NEW_FILE'))
MARKERS = tuple(system.MARKER for system in SYSTEMS if hasattr(system, 'MARKER'))  # in a file that existed before
ROLLBACK_UNIT = 'melsankel-ip-rollback'
ROLLBACK_SECONDS = 120


# --- what the server uses ----------------------------------------------------------------

# Interfaces that never get an address from here: wireless, mobile, and the ones of other programs.
_NOT_WIRED = ('wl', 'ww', 'tailscale', 'docker', 'br-', 'veth')


def detect_system(interface: str, *, active=network_tools.active, which=network_tools.which, netplan_dir: Path = Path('/etc/netplan'),
                  nm_ethernet=None, interfaces: Path = Path('/etc/network/interfaces')) -> str:
    """The ID of the network system (src/network_systems/) that runs this interface, or '' (not supported: the owner reserves the
    address in the router). The first system that knows the interface decides, also when it says that it cannot be set."""
    if not interface or interface.startswith(_NOT_WIRED):
        return ''
    host = SimpleNamespace(active=active, which=which, netplan_dir=netplan_dir, nm_ethernet=nm_ethernet, interfaces=interfaces)
    for system in SYSTEMS:
        answer = system.runs(interface, host)
        if answer is not None:
            return system.ID if answer else ''
    return ''


def build_plan(system: str, interface: str, address: str, prefix: int, gateway: str, dns: list,
               previous_connection: str = '', interfaces: Path = Path('/etc/network/interfaces')) -> Plan:
    """The one file for the chosen network system. Nothing is written here."""
    ipaddress.IPv4Address(address)
    ipaddress.IPv4Address(gateway)
    if not 8 <= prefix <= 30:
        raise ValueError('The network prefix is not suitable for a static address.')
    for server in dns:
        ipaddress.IPv4Address(server)
    chosen = next((found for found in SYSTEMS if found.ID == system), None)
    if chosen is None:
        raise ValueError('This network system is not supported.')
    return chosen.plan(SimpleNamespace(interface=interface, address=address, prefix=prefix, gateway=gateway, dns=dns,
                                       previous_connection=previous_connection, interfaces=interfaces))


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
    connection = next((name for system in SYSTEMS if hasattr(system, 'connection') and (name := system.connection(interface))), '')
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


def _address_now(interface: str) -> str:
    import setup_config
    return setup_config._interface_ipv4(interface)


def _reserve(address: str, interface: str, ask: bool) -> None:
    """What to enter in the router, and a stop until it is done: the next step would push it off the screen."""
    from interaction import Paused, confirm
    from terminal_format import blank_line, command_block, output, status
    show_reservation(address, interface)
    if not ask:
        return
    blank_line()
    output('  Your router may restart the network when you save this. If your SSH session stops, wait a minute, connect again and run:')
    command_block('bash install.sh continue')
    confirm('Is the address reserved in your router?', 'Yes, continue')
    now = _address_now(interface)
    if now == address:
        return
    status('', f'The address of this server is now {now or "missing"}, not {address}. The reservation does not work yet.', 'error')
    output(f'  Compare the address and the MAC address in your router, restart this server and look that it has {address} again.')
    raise Paused()


def _reserve_instead(config: dict, ask: bool) -> None:
    """The router keeps the address after all: that is saved, so every later text about the address is true."""
    import phase_state
    import setup_config
    config['network']['stable_ip'] = 'router'
    phase_state.keep_finished(lambda: setup_config.save(setup_config.config_path(), config, replace=True))
    _reserve(config['network']['host_ip'], config['network']['interface'], ask)


def _finished_before(address: str) -> Path | None:
    """The file of an attempt that succeeded while the SSH session was lost, so that the step was never noted as finished.
    The journal closes its record only after the server answered on the new setup."""
    import change_journal
    for item in change_journal.plan():
        path = Path(item['path']) if item.get('kind') == 'file' and item.get('status') == 'READY_TO_REVERT' else None
        if path is None or not path.is_file():
            continue
        content = path.read_bytes()  # the journal also holds files that are not text, such as the keys of the package sources
        if address.encode() in content and (path in NEW_FILES or any(marker.encode() in content for marker in MARKERS)):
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


def _show_kept(address: str, path: Path, interface: str = '', reserve: bool | None = None, ask: bool = False) -> None:
    """The server keeps its address by itself. The router does not know that, and may give the same one to another device,
    unless the settings found out that it does not (`reserve` is False)."""
    from terminal_format import blank_line, command_block, output, status
    status('', f'The server keeps {address}, set in:', 'success')
    command_block(str(path))
    if reserve is False:
        return
    blank_line()
    if reserve:
        _reserve(address, interface, ask)
        return
    output('  Your router must not give this address to another device.')
    output('  Reserve it there, or start its DHCP range after it.')


def step(root: str, ask: bool = True) -> int:
    """`ask` is False in a restore, which goes on alone: the address was reserved for the server before."""
    sys.path.insert(0, str(Path(root) / 'src'))
    from interaction import Paused, choice
    from setup_config import load
    from terminal_format import Progress, blank_line, command_block, output as print, status
    config = load()
    network = config['network']
    address, interface = network['host_ip'], network['interface']
    if network.get('stable_ip') == 'router':
        _reserve(address, interface, ask)
        return 0
    done = _finished_before(address)
    if done is not None:
        _show_kept(address, done, interface, network.get('reserve'), ask)
        return 0
    system = detect_system(interface)
    if not system:
        status('', 'This network cannot be set up by melSanKel, so the router has to keep the address.', 'warning')
        blank_line()
        _reserve_instead(config, ask)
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
            _show_kept(address, path, interface, network.get('reserve'), ask)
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
            _reserve_instead(config, ask)
            return 0


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) > 1 and argv[0] == 'apply' and argv[2:] in ([], ['restore']):
        import interaction
        try:
            return step(argv[1], ask=len(argv) == 2)
        except (interaction.Paused, KeyboardInterrupt):
            interaction.paused()
            return 3
    print('usage: static_ip.py apply ROOT [restore]', file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main())
