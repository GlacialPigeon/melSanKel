#!/usr/bin/env python3
"""The screens of install.sh about this server: `check` (is it ready, does it still match the settings) and `detect` (what is it).

Nothing here changes anything. The installation asks the same questions through setup_config.py and scripts/permissions.sh.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import docker_access
import setup_config
from terminal_format import blank_line, color, columns, command_block, heading, output, symbol


def _quiet(*args) -> bool:
    try:
        return subprocess.run(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _sudo():
    """(kind, lines). A password is asked for only on a terminal."""
    if shutil.which('sudo') is None:
        return 'error', ('is not installed', 'An administrator must install it: apt-get install sudo')
    works = _quiet('sudo', '-n', '-v') or sys.stdin.isatty() and subprocess.run(['sudo', '-v']).returncode == 0
    return ('success', ('works',)) if works else ('error', ('does not work for your account', 'An administrator can add it to the sudo group'))


def _docker():
    if shutil.which('docker') is None:
        return '', ('not installed yet, step 2 installs it',)
    if _quiet('docker', 'info'):
        return 'success', ('works without sudo',)
    if docker_access.session_is_older():
        return 'warning', ('works after you connect over SSH again',)
    return 'error', ('does not answer', 'Look at: sudo systemctl status docker')


def check() -> int:
    """`bash install.sh check`: the saved settings, whether the server still matches them, sudo and Docker."""
    rows = []
    try:
        config = setup_config.load()
    except FileNotFoundError:
        output('  There are no settings yet. Start the installation with:')
        blank_line()
        command_block('bash install.sh')
        return 1
    except (OSError, RuntimeError, ValueError, KeyError) as error:
        rows.append(('error', 'Settings', (str(error),)))
    else:
        rows += [('success', 'Settings', ('valid', str(setup_config.config_path()))), ('success', 'Domain', (config['domain']['name'],))]
        try:
            setup_config.verify_host()
            rows.append(('success', 'Server', ('matches the saved settings',)))
        except (OSError, RuntimeError, ValueError, KeyError) as error:
            rows.append(('error', 'Server', (str(error),)))
    rows += [(kind, name, lines) for name, (kind, lines) in (('sudo', _sudo()), ('Docker', _docker()))]
    width = max(len(name) for _, name, _ in rows)
    blank = ' ' * (len(symbol('success')) + 1)
    colours = {'success': 'green', 'warning': 'yellow', 'error': 'red'}
    table = []
    for kind, name, (first, *more) in rows:
        table.append(((color(symbol(kind), colours[kind]) + ' ' if kind else blank) + name.ljust(width), first))
        table += [(blank + ' ' * width, line) for line in more]
    columns(table)
    return 1 if any(kind == 'error' for kind, _, _ in rows) else 0


def detect(as_json: bool = False) -> int:
    """`bash install.sh detect`: what melSanKel sees on this server. `--json` for programs."""
    found = setup_config.detect()
    if as_json:
        sys.stdout.write(json.dumps(found, indent=2, ensure_ascii=False) + '\n')
        return 0
    system, support, network, seen = found['system'], found['support'], found['network'], found['diagnostics']
    word = {'supported': 'supported', 'derivative': 'supported', 'untested': 'not tested with melSanKel', 'unsupported': 'not supported'}
    docker = 'not installed yet' if not seen['docker_installed'] else 'works without sudo' if seen['docker_accessible'] else 'installed, needs sudo'
    sections = [
        ('System', [('Name', system['hostname']), ('Model', seen['model']), ('System', f"{support.get('label') or system['os_id'] + ' ' + system['os_version']}, {word.get(support['status'], support['status'])}"),
                    ('Processor', support.get('architecture') or system['architecture']),
                    ('Time zone', system['timezone']), ('User', system['username'])]),
        ('Network', [('Address', network['host_ip']), ('Interface', network['interface']), ('Router', network['gateway'])]),
        ('Access', [('sudo', 'works' if seen['sudo_cached'] else 'installed' if seen['sudo_installed'] else 'not installed'), ('Docker', docker)])]
    heading('THIS SERVER')
    width = max(len(name) for _, rows in sections for name, _ in rows)
    for title, rows in sections:
        blank_line()
        output('  ' + title)
        columns([(name.ljust(width), str(value) or 'not found') for name, value in rows if value or name != 'Model'], indent='    ')
    return 0


def main() -> int:
    try:
        if sys.argv[1] == 'check':
            return check()
        return detect('--json' in sys.argv[2:])
    except KeyboardInterrupt:
        return 130
    except (OSError, RuntimeError, ValueError, KeyError) as error:
        from terminal_format import error as show_error
        show_error(str(error))
        return 2


if __name__ == '__main__':
    sys.exit(main())
