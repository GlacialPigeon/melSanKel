"""What melSanKel changed on this server, in a text file for the person who takes care of it: `~/melSanKel-changes.txt` (`sudo mlsk changes`).

It comes from the change journal (src/change_journal.py), and what the containers may do is asked from Docker. Every file has a reason here,
a service says itself why it has a port or can control Docker (src/plugins.py). The report holds no passwords and no keys. Of a changed file
only the added lines are shown, and only of the files in SHOWN: a network file can hold the password of the WiFi."""
from __future__ import annotations

import datetime
import difflib
import json
import os
import pwd
import re
import subprocess
import tempfile
import textwrap
import time
from pathlib import Path

import access
import backup_settings
import change_journal as journal
import plugins
import ssh_access
import telegram_bot

NAME = 'melSanKel-changes.txt'
WIDTH = 80
UNITS = Path('/etc/systemd/system')
MOST_LINES = 20
NETWORK_WHY = 'this server always keeps the same address'
WHY = {
    '/etc/hosts': 'this server finds its own services',
    '/etc/cloud/templates/hosts.debian.tmpl': 'the system writes /etc/hosts from this file at every start',
    '/etc/fstab': 'the disk you chose is there after every start',
    '/etc/apt/keyrings/docker.asc': 'proves that the packages come from Docker',
    '/etc/apt/sources.list.d/docker.sources': 'Docker gets its updates from its maker',
    '/etc/apt/keyrings/nodesource.gpg': 'proves that the packages come from NodeSource',
    '/etc/apt/sources.list.d/nodesource.sources': 'Node.js, for the program that saves your logins in Vaultwarden',
    '/usr/share/keyrings/tailscale-archive-keyring.gpg': 'proves that the packages come from Tailscale',
    '/etc/apt/sources.list.d/tailscale.list': 'Tailscale gets its updates from its maker',
    '/etc/sysctl.d/90-melsankel-routing.conf': 'devices with Tailscale reach this server at its address at home',
    '/boot/firmware/cmdline.txt': 'Docker can count the memory of the containers',
    '/etc/NetworkManager/conf.d/90-melsankel.conf': 'the network of the containers belongs to Docker',
    '/etc/docker/daemon.json': 'Docker keeps its data on the disk you chose',
    '/etc/containerd/config.toml': 'Docker keeps its data on the disk you chose',
    '/etc/systemd/system/docker.service.d/melsankel-storage.conf': 'Docker starts only when that disk is there',
    '/etc/systemd/system/containerd.service.d/melsankel-storage.conf': 'Docker starts only when that disk is there',
    str(ssh_access.CONFIG): 'SSH accepts only keys, and only from the people in mlsk ssh',
    '/usr/local/bin/mlsk': 'the command mlsk',
    '/etc/bash_completion.d/mlsk': 'the Tab key completes the commands of mlsk',
    '/etc/melsankel-config-path': 'the command mlsk finds your settings',
    '/etc/systemd/system/melsankel-watch.service': 'checks of the server',
    '/etc/systemd/system/melsankel-watch.timer': 'checks of the server',
    '/etc/systemd/system/melsankel-boot.service': 'the services start in the right order',
    '/etc/systemd/system/melsankel-backup.service': 'backup',
    '/etc/systemd/system/melsankel-backup.timer': 'backup',
    '/etc/systemd/system/melsankel-telegram.service': 'the Telegram bot answers',
}
# The address of the server is written where the network of the system is set (src/network_systems/).
NETWORK = ('/etc/netplan/', '/etc/network/', '/etc/NetworkManager/system-connections/', '/etc/systemd/network/', '/etc/resolv.conf')
SHOWN = ('/etc/hosts', '/etc/cloud/templates/hosts.debian.tmpl', '/etc/fstab', '/etc/sysctl.d/90-melsankel-routing.conf')
SOURCES = {'/etc/apt/sources.list.d/docker.sources': 'download.docker.com', '/etc/apt/sources.list.d/nodesource.sources': 'deb.nodesource.com',
           '/etc/apt/sources.list.d/tailscale.list': 'pkgs.tailscale.com'}
TASKS = (('melsankel-watch.timer', 'every 5 minutes', 'checks of the server'), ('melsankel-boot.service', 'after a start', 'the services, in the right order'),
         ('melsankel-telegram.service', 'always', 'the Telegram bot'))
NUMBERS = ('No', 'One', 'Two', 'Three', 'Four', 'Five', 'Six', 'Seven', 'Eight', 'Nine')


def why(path: str) -> str:
    return WHY.get(path) or (NETWORK_WHY if path.startswith(NETWORK) else 'melSanKel needs it')


# --- what there is -----------------------------------------------------------------------------------------------------------------------------

def files(events: list[dict]) -> list[dict]:
    """The files that are changed now, in the order of the changes: path, new, added lines, and whether somebody changed it again."""
    found: dict[str, dict] = {}
    for event in events:
        if event.get('kind') == 'file_before':
            found.setdefault(event['path'], {'before': event, 'after': None})
        elif event.get('kind') == 'file_after' and event['path'] in found:
            found[event['path']]['after'] = event['sha256']
    for unit in sorted(UNITS.glob('melsankel-*')) if UNITS.is_dir() else []:
        found.setdefault(str(unit), {'before': {'existed': False}, 'after': None})
    result = []
    for path, entry in found.items():
        try:
            content = Path(path).read_bytes()
        except OSError:
            continue  # it is gone
        new, again = not entry['before']['existed'], bool(entry['after']) and entry['after'] != journal._digest(content)
        if not new and entry['before'].get('sha256') == journal._digest(content):
            continue  # as it was before
        result.append({'path': path, 'new': new, 'lines': [] if again else _added(path, entry['before'], content), 'again': again})
    options = [option for event in events if event.get('kind') == 'kernel_options' and event.get('status') == 'applied' for option in event['added']]
    if options:
        path = next(event['path'] for event in events if event.get('kind') == 'kernel_options')
        result.append({'path': path, 'new': False, 'lines': [' '.join(dict.fromkeys(options))], 'again': False})
    return result


def _added(path: str, before: dict, content: bytes) -> list[str]:
    if path not in SHOWN:
        return []
    try:
        old = (journal.SNAPSHOTS / before['snapshot']).read_bytes() if before['existed'] else b''
    except (OSError, KeyError):
        return []
    lines = difflib.ndiff(*(text.decode(errors='replace').splitlines() for text in (old, content)))
    return [line[2:] for line in lines if line.startswith('+ ') and line[2:].strip()]


def programs(events: list[dict]) -> dict:
    """Names of packages: new, already here, what came with the new ones, and from where."""
    state = {event['package']: event['previously_installed'] for event in events if event.get('kind') == 'package_change' and event.get('status') == 'applied'}
    new = [name for name, before in state.items() if not before]
    if any(event.get('kind') == 'bitwarden_cli' and event.get('status') == 'applied' for event in events):
        new.append('@bitwarden/cli')
    changed = {event['path'] for event in events if event.get('kind') == 'file_after'}
    return {'new': new, 'here': [name for name, before in state.items() if before], 'with': [name for name in journal.apt_extras(events)[0] if name not in new],
            'from': [name for path, name in SOURCES.items() if path in changed] + (['npm'] if '@bitwarden/cli' in new else [])}


def containers(root, run=subprocess.run) -> list[dict]:
    """The containers of the services: which one, its ports in the network, and whether it can control Docker. Also those that stand still."""
    try:
        listed = run(['docker', 'ps', '-aq', '--filter', 'label=com.docker.compose.project'], capture_output=True, text=True, check=True).stdout.split()
        inspected = json.loads(run(['docker', 'inspect', *listed], capture_output=True, text=True, check=True).stdout) if listed else []
    except (OSError, ValueError, subprocess.SubprocessError):
        return []
    result = []
    for item in inspected:
        folder = Path((item['Config'].get('Labels') or {}).get('com.docker.compose.project.working_dir', ''))
        if folder.parent != Path(root):
            continue
        host = item['HostConfig']
        ports = {int(binding['HostPort']) for bindings in (host.get('PortBindings') or {}).values() for binding in bindings or []
                 if binding.get('HostPort', '').isdigit() and not binding.get('HostIp', '').startswith(('127.', '::1'))}
        result.append({'slug': folder.name, 'ports': ports, 'docker': any(mount.get('Source', '').endswith('/docker.sock') for mount in item.get('Mounts') or []),
                       'host_network': host.get('NetworkMode') == 'host'})
    return result


# --- the text ----------------------------------------------------------------------------------------------------------------------------------

def _wrapped(text: str, first: str, rest: str) -> list[str]:
    return textwrap.wrap(text, WIDTH, initial_indent=first, subsequent_indent=rest, break_long_words=False, break_on_hyphens=False) or [first.rstrip()]


def _point(title: str, rows, reason: str = '', risk: str = '') -> list[str]:
    """One point of the section about security: what it is, and below it why and what the risk is."""
    lines = _wrapped(title, '  ', '  ')
    for text in rows:
        lines += _wrapped(text, '    ', '      ')
    for name, text in (('Why ', reason), ('Risk', risk)):
        if text:
            lines += _wrapped(text, f'    {name}  ', ' ' * 10)
    return [*lines, '']


def _columns(rows) -> list[str]:
    """`rows`: tuples of the same length; every column as wide as its longest entry."""
    widths = [max(len(row[index]) for row in rows) for index in range(len(rows[0]) - 1)]
    return ['  '.join([*(text.ljust(width) for text, width in zip(row, widths)), row[-1]]) for row in rows]


def security(config, events, found, names) -> list[str]:
    services = {module.ID: module for module in plugins.load('services')}
    lines = []
    user = next((event['user'] for event in events if event.get('kind') == 'group_change' and event.get('status') == 'applied' and not event.get('previously_member')), None)
    if user:
        lines += _point(f'The user {user} is now in the group docker', (), 'mlsk has to control the services', 'This account can do everything on this server, as with sudo')
    said = lambda slug, name, own: getattr(services.get(slug), name, own)
    control = [(names.get(slug, slug), said(slug, 'DOCKER_ACCESS', 'your own application')) for slug in dict.fromkeys(item['slug'] for item in found if item['docker'])]
    if control:
        number = NUMBERS[len(control)] if len(control) < len(NUMBERS) else str(len(control))
        lines += _point(f"{number} service{'' if len(control) == 1 else 's'} can control Docker", _columns(control),
                        risk='Who breaks into ' + ('it' if len(control) == 1 else 'one of them') + ' can control this server')
    ports: dict[str, set] = {}
    for item in found:
        if item['ports']:
            ports.setdefault(item['slug'], set()).update(item['ports'])
    if ports:
        rows = [(', '.join(map(str, sorted(numbers))), names.get(slug, slug), said(slug, 'PORTS', 'your own application'))
                for slug, numbers in sorted(ports.items(), key=lambda entry: min(entry[1]))]
        lines += _point('Open ports in your network', _columns(rows), risk='Docker opens them past the firewall ufw')
    for slug in dict.fromkeys(item['slug'] for item in found if item['host_network'] and item['slug'] not in services):
        lines += _point(f'{names.get(slug, slug)} uses the network of this server directly', (), 'your own application is set up like this',
                        'Every port that it opens is open in your network')
    for way in access.chosen(config):
        lines += _point(way.SECURITY[0], (), *way.SECURITY[1:])
    bot = telegram_bot.settings(config.get('paths', {}).get('stacks_dir', ''))
    if bot['enabled'] and bot['actions']:
        lines += _point('The Telegram bot can stop, restart and update services' + (' and reboot the server' if bot['danger'] else ''), (),
                        'you turned it on with mlsk telegram bot', 'Who gets into your Telegram account can do this too')
    ssh = ssh_access.is_on()
    if ssh:
        made = ssh_access.staying()
        lines += _point('SSH accepts only keys, root and passwords are off', ['New accounts, they stay after the uninstall: ' + ', '.join(made)] if made else (),
                        'you turned it on with mlsk ssh setup', 'Everybody in mlsk ssh can do everything on this server')
    return [*lines, '  Not changed: ' + ('' if ssh else 'SSH, ') + 'sudo rules, firewall rules', '']


def text(config: dict, events: list[dict], found: list[dict], system: str, schedule: str, names: dict, home: str, now: float, backups: str = '') -> str:
    """The whole report. `events`: of the journal; `found`: containers(); `schedule`: of the backup, empty without one;
    `backups`: the folder of the copies on this server, empty without one."""
    root = config['paths']['stacks_dir']
    lines = ['WHAT MELSANKEL CHANGED ON THIS SERVER',
             f'{datetime.datetime.fromtimestamp(now):%Y-%m-%d %H:%M}, {system}', 'All of it is taken back by: bash install.sh uninstall', '',
             'IMPORTANT FOR SECURITY', '', *security(config, events, found, names), 'PROGRAMS']
    packages = programs(events)
    lines += [line for title, group in (('New', packages['new']), ('With them', packages['with']), ('From', packages['from']), ('Already here', packages['here'])) if group
              for line in _wrapped(', '.join(group), f'  {title:<12}  ', ' ' * 16)]
    lines += ['', 'FILES']
    for entry in files(events):
        lines.append(f"  {'new' if entry['new'] else 'changed':<7}  {entry['path']}")
        lines += _wrapped(why(entry['path']), '           Why  ', ' ' * 16)
        lines += [f'           +    {line}' for line in entry['lines'][:MOST_LINES]]
        if len(entry['lines']) > MOST_LINES:
            lines.append(f"           and {len(entry['lines']) - MOST_LINES} more lines")
        if entry['again']:
            lines.append('           It was changed again later, not by melSanKel')
    lines += ['', 'FOLDERS', *_columns([(f'  {root}', 'the services and their data'), (f'  {home}/.config/melsankel', 'your settings'),
                                        ('  /var/lib/melsankel', 'what was changed, for the uninstall'),
                                        *([(f'  {backups}', 'the backups, they stay after the uninstall')] if backups else [])])]
    tasks = [(f'  {when}', what) for unit, when, what in TASKS if (UNITS / unit).is_file()]
    if schedule and (UNITS / 'melsankel-backup.timer').is_file():
        tasks.append((f'  {schedule}', 'backup'))
    if tasks:
        lines += ['', 'TASKS THAT RUN BY THEMSELVES', *_columns(tasks)]
    return re.sub(r'\n{3,}', '\n\n', '\n'.join(line.rstrip() for line in lines)) + '\n'


# --- the file ----------------------------------------------------------------------------------------------------------------------------------

def place(config: dict) -> tuple[Path, pwd.struct_passwd]:
    account = pwd.getpwnam(config['system']['username'])
    return Path(account.pw_dir) / NAME, account


def write(config: dict) -> Path:
    """Write it again. As root: the journal can be read by nobody else."""
    import app_registry
    import os_support
    root = config['paths']['stacks_dir']
    path, account = place(config)
    try:
        settings = backup_settings.load(Path(root) / '_lab/backup-settings.json')
        schedule = backup_settings.short(settings['schedule']) if backup_settings.selected(settings) else ''
        backups = (settings.get('local') or {}).get('path', '')
    except (OSError, ValueError):
        schedule = backups = ''  # no backups are set up
    content = text(config, journal._effective(journal._events()), containers(root), os_support.current()['label'], schedule, app_registry.names(Path(root)),
                   account.pw_dir, time.time(), backups)
    if path.is_dir():
        raise RuntimeError(f'{path} is a folder, so the report cannot be written.')
    fd, temp = tempfile.mkstemp(prefix='.melSanKel-changes-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            stream.write(content)
        os.chown(temp, account.pw_uid, account.pw_gid)
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)
    return path


def again(config: dict) -> None:
    """After a change that the person wants to see at once, while the file is kept. As root."""
    path, _ = place(config)
    if path.is_file() and not path.is_symlink() and os.geteuid() == 0:
        write(config)


def refresh(config: dict) -> None:
    """Once a day by the checks of the server, while the person keeps the file."""
    path, _ = place(config)
    if path.is_file() and not path.is_symlink() and time.time() - path.stat().st_mtime > 86400:
        write(config)


def remove(config: dict) -> Path | None:
    """After the uninstall nothing of it is true any more."""
    try:
        path, account = place(config)
        if path.is_symlink() or not path.is_file() or path.stat().st_uid != account.pw_uid:
            return None
        path.unlink()
        return path
    except (KeyError, TypeError, OSError):
        return None
