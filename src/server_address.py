#!/usr/bin/env python3
"""An address of the owner's choice for the server (static address only, see static_ip.py).

The settings ask for it and save it as `network.move_to`. The server moves to it before step 1, because Tailscale and
Pi-hole use the address from step 3 on. The way back is the one of static_ip.py: a timer undoes the change, unless the
router answers from the new address. Then `network.host_ip` is the new address and `move_to` is gone.

    python3 server_address.py move ROOT [SSH_CONNECTION]     # as root

Exit code 7: the server moved and the SSH session of the caller used the old address, so the caller ends.
"""
from __future__ import annotations

import contextlib
import ipaddress
import json
import pwd
import shlex
import socket
import sys
import time
from pathlib import Path

import network_tools
import static_ip

SESSION_OVER = 7
ANSWERS = {'REACHABLE', 'PERMANENT', 'NOARP'}
WAITING = {'INCOMPLETE', 'STALE', 'DELAY', 'PROBE'}


# --- which address is possible -----------------------------------------------------------------------

def _addresses(runner, *device) -> list:
    nics = json.loads(runner(['ip', '-j', '-4', 'addr', 'show', *device]).stdout or '[]')
    return [item for nic in nics for item in nic.get('addr_info', []) if item.get('local')]


def _network(interface: str, current: str, runner) -> ipaddress.IPv4Network | None:
    for item in _addresses(runner, 'dev', interface):
        if item['local'] == current and item.get('prefixlen'):
            return ipaddress.IPv4Network(f"{current}/{item['prefixlen']}", strict=False)
    return None


def network_of(interface: str, current: str) -> ipaddress.IPv4Network | None:
    return _network(interface, current, static_ip.run)


def _knock(address: str) -> None:
    """One empty packet, so that the kernel asks the network who has this address. Needs no root and no ping."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
        with contextlib.suppress(OSError):
            sender.sendto(b'', (address, 9))


def in_use(address: str, interface: str, runner=static_ip.run, sleep=time.sleep, knock=_knock) -> bool:
    """True when this server (also over Wi-Fi) or another device answers for the address.

    The kernel may remember a device that is gone (STALE), so its own check is waited for: it ends as REACHABLE or
    FAILED in under 10 seconds. A device that is off, or that hides, cannot be found."""
    if any(item['local'] == address for item in _addresses(runner)):
        return True
    for _ in range(12):
        knock(address)
        sleep(1)
        entries = json.loads(runner(['ip', '-j', 'neigh', 'show', 'to', address, 'dev', interface]).stdout or '[]')
        states = {state for entry in entries for state in entry.get('state') or []}
        if states & ANSWERS:
            return True
        if not states & WAITING:
            return False
    return False


def problem(value: str, current: str, interface: str, gateway: str, runner=static_ip.run, used=None) -> str:
    """Why the server cannot have this address, or '' when it can."""
    try:
        address = ipaddress.IPv4Address(value)
    except ValueError:
        return f'{value} is not an IPv4 address. Enter an address such as {current}.'
    if value == current:
        return ''
    if value == gateway:
        return f'{value} is the address of your router. Enter another address.'
    network = _network(interface, current, runner)
    if network is None:
        return f'The network of {interface} could not be read. Press Enter to keep {current}.'
    if address not in network:
        return f'{value} is not in the network of this server ({network}). Enter another address.'
    if address in (network.network_address, network.broadcast_address):
        return f'{value} is reserved in every network. Enter another address.'
    if (used or in_use)(value, interface):
        return f'{value} is already used by another device. Enter another address.'
    return ''


def _checked(value: str, current: str, interface: str, gateway: str) -> str:
    from terminal_format import Progress
    with Progress('Checking the address') as progress:
        try:
            return problem(value, current, interface, gateway)
        finally:
            progress.clear()


def ask_address(network: dict) -> tuple[str, bool | None]:
    """The question after `Set it on this server`: the new address, or '' to keep the current one, and whether the owner
    has to reserve it in the router (None: not known)."""
    import answers
    import dhcp_probe
    from interaction import _read, choice
    from terminal_format import blank_line, output as print, status
    current, interface, gateway = network['host_ip'], network['interface'], network['gateway']
    prepared = answers.lookup('static_ip')
    if prepared is not None:
        reason = _checked(prepared, current, interface, gateway)
        if reason:
            raise answers.AnswerError('static_ip: ' + reason)
        print(f'  Server address: {prepared} (from the prepared answers)')
        answers.record('static_ip', prepared)
        return ('', None) if prepared == current else (prepared, dhcp_probe.gives(interface, prepared))
    dhcp = dhcp_probe.present(interface)
    if dhcp is not False:
        blank_line()
        print('  Choose an address that your router does not give to other devices.')
    print(f'  Press Enter to keep {current}.')
    blank_line()
    while True:
        value = _read('  Server address: ').strip()
        if not value or value == current:
            return '', False if dhcp is False else None
        reason = _checked(value, current, interface, gateway)
        if reason:
            status('', reason, 'error')
            continue
        reserve = dhcp_probe.gives(interface, value)
        if reserve:
            blank_line()
            print(f'  Your router can give {value} to another device.\n')
            print('  [1] Use it, I will reserve it in the router')
            print('  [2] Enter another address\n')
            if choice(('1', '2')) == '2':
                blank_line()
                continue
        elif dhcp and reserve is False:
            status('', f'{value} is free, and your router does not give it to other devices.', 'success')
        answers.record('static_ip', value)
        return value, reserve


# --- the move ------------------------------------------------------------------------------------------

def _save(config: dict, **network) -> None:
    import phase_state
    import setup_config
    for key in ('move_to', *network):  # a value of None only takes the setting away
        config['network'].pop(key, None)
    config['network'].update({key: value for key, value in network.items() if value is not None})
    phase_state.keep_finished(lambda: setup_config.save(setup_config.config_path(), config, replace=True))


def _wait_for_the_timer(sleep=time.sleep) -> None:
    """An attempt of a lost session may still run: it ends when its safety timer is gone."""
    for _ in range(static_ip.ROLLBACK_SECONDS + 15):
        if not network_tools.active(static_ip.ROLLBACK_UNIT + '.timer'):
            return
        sleep(1)


def _announce(config: dict, new: str, old: str, root: str, over_ssh: bool) -> None:
    from terminal_format import blank_line, command_block, output as print
    blank_line()
    if over_ssh:
        user = config['system']['username']
        home = pwd.getpwnam(user).pw_dir
        inside = root.startswith(home.rstrip('/') + '/')
        folder = '~/' + shlex.quote(root[len(home.rstrip('/')) + 1:]) if inside else shlex.quote(root)
        print(f'  The server now moves to {new}, and this SSH session stops.')
        print('  Connect again and continue:')
        blank_line()
        command_block(f'ssh {user}@{new}', f'cd {folder} && bash install.sh continue')
        blank_line()
    else:
        print(f'  The server now moves to {new}.')
        blank_line()
    print(f'  If the router cannot be reached from the new address, the server goes back to {old}.')
    blank_line()


def _change(config: dict, new: str, old: str) -> None:
    network = config['network']
    interface = network['interface']
    if static_ip._finished_before(old) is not None:
        raise RuntimeError(f'melSanKel has already set {old} on this server. For another address, run bash install.sh uninstall first.')
    system = static_ip.detect_system(interface)
    if not system:
        raise RuntimeError('This network cannot be set up by melSanKel.')
    _address, prefix, gateway, dns, connection = static_ip.current_values(interface)
    plan = static_ip.build_plan(system, interface, new, prefix, gateway, dns, connection)
    # The new address is saved in the same breath: after a lost session `continue` finds a server that matches its settings.
    with static_ip._without_the_terminal():
        static_ip.apply_plan(plan, journal=static_ip.Journal())
        _save(config, host_ip=new)


def move(root: str, ssh: str = '') -> int:
    import restore_install
    import setup_config
    from interaction import Paused, _read, choice
    from terminal_format import Progress, blank_line, output as print, status
    if not setup_config.load()['network'].get('move_to'):
        return 0
    _wait_for_the_timer()
    config = setup_config.load()
    network = config['network']
    new, interface = network.get('move_to'), network['interface']
    if not new:  # the attempt of the lost session finished meanwhile
        return 0
    old = setup_config._interface_ipv4(interface)
    if not old:
        raise RuntimeError(f'{interface} does not have exactly one IPv4 address.')
    if old == new:  # the address is set already, only the settings do not say so yet
        _save(config, host_ip=new)
        return 0
    reached = ssh.split()[2] if len(ssh.split()) == 4 else ''
    ask = True
    while True:
        reason = _checked(new, old, interface, network['gateway'])
        undone = False
        if not reason:
            if ask:
                _announce(config, new, old, root, reached == old)
                try:
                    _read('  Press Enter to change the address. ')
                except EOFError:
                    raise Paused() from None
            try:
                with Progress('Setting the address') as progress:
                    try:
                        _change(config, new, old)
                    finally:
                        progress.clear()
            except (RuntimeError, OSError, ValueError) as error:
                reason, undone = str(error), getattr(error, 'reverted', False)
            else:
                # Nobody may be there to read this any more.
                with contextlib.suppress(OSError):
                    status('', f'The server has the address {new}', 'success')
                return SESSION_OVER if reached == old else 0
        status('', f'The server did not move to {new}: {reason}', 'error', file=sys.stderr)
        if undone:
            print('  The previous network settings are back.')
        # A restore needs exactly the address of the backup.
        options = ('Try again', 'Pause the restore') if restore_install.state() else ('Try again', 'Enter another address', f'Keep {old}', 'Pause installation')
        print('\n' + '\n'.join(f'  [{number}] {text}' for number, text in enumerate(options, 1)) + '\n')
        try:
            selected = choice(tuple(str(number) for number in range(1, len(options) + 1)))
        except EOFError:
            raise Paused() from None
        if selected == str(len(options)):
            raise Paused()
        if selected == '2':
            try:
                other, reserve = ask_address({**network, 'host_ip': old})
            except EOFError:
                raise Paused() from None
            if other:
                new, ask = other, True
                _save(config, host_ip=old, move_to=new, reserve=reserve)
                continue
        if selected in ('2', '3'):
            _save(config, host_ip=old, reserve=None)
            return 0
        ask = False
        blank_line()


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) not in (2, 3) or argv[0] != 'move':
        print('usage: server_address.py move ROOT [SSH_CONNECTION]', file=sys.stderr)
        return 2
    import interaction
    from terminal_format import error as show_error
    try:
        return move(str(Path(argv[1])), *argv[2:])
    except (interaction.Paused, KeyboardInterrupt):
        interaction.paused()
        return 3
    except (OSError, RuntimeError, ValueError) as error:
        show_error(str(error))
        return 1


if __name__ == '__main__':
    sys.exit(main())
