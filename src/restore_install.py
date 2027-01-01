#!/usr/bin/env python3
"""`bash install.sh restore`: a new device from a full backup, without a complete installation first.

    prepare [FILE or FOLDER]   as the person: find the backup, open and check all of it, compare the device, confirm, save the settings
    unpack FILE                as root (called by prepare): ask for the key and unpack into /var/lib/melsankel-restore
    facts | discard            as root: what the settings need from the unpacked backup | delete it
    active                     exit 0 while a confirmed restore is not finished (`bash install.sh continue` goes on with it)
    finish                     as the person: remove what only the restore needed

Everything that can fail because of the person or the backup (a wrong key, a damaged file, another network) fails in `prepare`,
before anything is installed. The address of the backup is set on this device, or reserved in the router: the person chooses. scripts/restore.sh then does the work. The key is never saved. The unpacked data is readable by
root only and is deleted at the end.
"""
from __future__ import annotations

import datetime
import ipaddress
import json
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

import access
import plugins
import rclone_config
import setup_config
from interaction import Paused, ask, choice
from terminal_format import Progress, blank_line, columns, command_block, error as show_error, heading, name_list, printed_elsewhere, status
from terminal_format import output as print

STAGE = Path('/var/lib/melsankel-restore')
CONFIG = 'melsankel/config.toml'
SHOWN = 9
DEPTH = 5  # how deep the folders are searched for backups


def marker() -> Path:
    return setup_config.config_path().parent / 'restore.json'


def state() -> dict:
    try:
        return json.loads(marker().read_text())
    except (OSError, ValueError):
        return {}


def saved_name() -> str:
    return state().get('archive', 'the backup')


def place() -> Path | None:
    """The folder of the backup file: the documents of the big services can be next to it."""
    return Path(state()['place']) if state().get('place') else None


def _root(*args, **options):
    return subprocess.run(['sudo', sys.executable, str(Path(__file__).resolve()), *map(str, args)], check=False, **options)


# --- where the backup is --------------------------------------------------------------------------------------------------------

def from_path(text: str) -> Path:
    """The archive itself, or the one the person chooses in a folder. Raises ValueError with what was checked."""
    import backup_manager
    path = Path(text).expanduser().absolute()
    if path.is_dir():
        with Progress('Looking for backups') as progress:
            found = listing(in_folder(path))
            progress.clear()
        if not found:
            raise ValueError('no complete backup is in this folder. A backup is a file melsankel-...-full.tar.gz.age with its .sha256 next to it.')
        path = path / which(found)['Path']
    if not path.is_file():
        raise ValueError('this file does not exist.')
    if not backup_manager.ARCHIVE_RE.fullmatch(path.name):
        raise ValueError('this is not a melSanKel backup. Its name is melsankel-...-full.tar.gz.age and must not be changed.')
    try:
        backup_manager.verify_checksum(path)
    except RuntimeError as error:
        raise ValueError(f'{error} The file {path.name}.sha256 must be next to it.') from None
    return path


def in_folder(folder: Path) -> list[dict]:
    """The files as `rclone lsjson -R` lists them on a share: the folders below too, without the documents of the big services."""
    entries = []
    for place, folders, files in os.walk(folder):  # a folder that cannot be read is left out
        below = Path(place).relative_to(folder)
        folders[:] = [name for name in folders if name != 'restic'] if len(below.parts) < DEPTH - 1 else []
        for name in files:
            if name.startswith('melsankel-') and (Path(place) / name).is_file():
                entries.append({'Path': str(below / name), 'Name': name, 'Size': (Path(place) / name).stat().st_size})
    return entries


def which(found: list[dict], older: str = 'For one of them, enter the path of the file.') -> dict:
    """The person chooses, the newest one is the first. A single one is only named."""
    if len({str(Path(entry['Path']).parent) for entry in found}) == 1:  # the folder says something only when there are more
        lines = [label({**entry, 'Path': entry['Name']}) for entry in found]
    else:
        lines = [label(entry) for entry in found]
    blank_line()
    if len(found) == 1:
        print('  Backup: ' + ' '.join(lines[0].split()[:2]))
        return found[0]
    print('  Which backup do you want to restore?\n')
    for number, line in enumerate(lines[:SHOWN], 1):
        print(f'  [{number}] {line}')
    if len(found) > SHOWN:
        print(f'\n  {len(found) - SHOWN} older ones are not shown. {older}')
    print('\n  The files of large services, such as Nextcloud, are not counted here. They are restored too.')
    print()
    return found[int(choice([str(n) for n in range(1, min(len(found), SHOWN) + 1)])) - 1]


def listing(entries: list[dict]) -> list[dict]:
    """The complete backups of `rclone lsjson -R`, newest first."""
    import backup_manager
    paths = {entry['Path'] for entry in entries}
    found = [entry for entry in entries if backup_manager.ARCHIVE_RE.fullmatch(entry['Name']) and entry['Path'] + '.sha256' in paths]
    return sorted(found, key=lambda entry: entry['Name'], reverse=True)


def label(entry: dict) -> str:
    from backup_estimate import size_text
    made = datetime.datetime.strptime(entry['Name'].split('-')[1], '%Y%m%dT%H%M%SZ').replace(tzinfo=datetime.timezone.utc).astimezone()
    folder = str(Path(entry['Path']).parent)
    return f"{made:%Y-%m-%d %H:%M}  {size_text(entry['Size']):>8}" + ('' if folder == '.' else f'  {folder}')


def from_target(target, home: Path, last: dict) -> Path:
    """Choose a backup on another device and download it (src/backup_targets/). The login is used once and saved nowhere. `last` holds
    what was typed in the try before, so that after a mistake only the wrong part is typed again; never the password."""
    with tempfile.TemporaryDirectory(prefix='melsankel-restore-') as folder:
        private = Path(folder)
        section, base, host, reasons = target.open_for_restore(last, private)
        config = private / 'rclone.conf'
        config.touch(mode=0o600)
        config.write_text('[share]\n' + ''.join(f'{name} = {value}\n' for name, value in section.items()))
        base = 'share:' + base

        def rclone(*args):
            result = subprocess.run(['rclone', '--config', str(config), *args], capture_output=True, text=True)
            if result.returncode:
                raise ValueError(rclone_config.reason(result.stderr, host, reasons))
            return result.stdout

        limits = ('--contimeout', '15s', '--timeout', '2m', '--retries', '2')
        with Progress('Looking for backups') as progress:
            found = listing(json.loads(rclone('lsjson', '-R', '--files-only', '--max-depth', str(DEPTH), '--exclude', 'restic/**', base, *limits) or '[]'))
            progress.clear()
        if not found:
            raise ValueError(f'no complete backup was found {target.RESTORE_PLACE}.')
        entry = which(found, 'For one of them, copy the file to this server.')
        target = home / 'melSanKel_restore'
        target.mkdir(mode=0o700, exist_ok=True)
        with Progress('Downloading the backup') as progress:
            for name in (entry['Path'], entry['Path'] + '.sha256'):
                rclone('copyto', f'{base}/{name}', str(target / Path(name).name), *limits)
            progress.done(True, 'Downloaded the backup')
    return from_path(str(target / entry['Name']))


def find(source: str | None, home: Path) -> Path:
    places, last = [target for target in plugins.load('backup_targets') if hasattr(target, 'open_for_restore')], {}
    while True:
        try:
            if source:
                return from_path(source)
            blank_line()
            print('  Where is the backup?\n')
            for number, place in enumerate(places, 1):
                print(f'  [{number}] {place.RESTORE_CHOICE}')
            print(f'  [{len(places) + 1}] In a file or folder on this server\n')
            number = int(choice([str(n) for n in range(1, len(places) + 2)]))
            if number <= len(places):
                return from_target(places[number - 1], home, last.setdefault(number, {}))
            return from_path(ask('backup file, or the folder it is in'))
        except ValueError as error:
            status('', str(error)[:1].upper() + str(error)[1:], 'error')
            if source:
                raise RuntimeError('Nothing was changed.') from None
            print()


# --- the settings ---------------------------------------------------------------------------------------------------------------

def compare(facts: dict, found: dict) -> list[tuple[str, str, str]]:
    """What differs from the old server in a way the data cannot follow."""
    from backup_restore import mismatches
    here = {**facts['host'], 'os_id': found['system']['os_id'], 'username': found['system']['username'], 'uid': str(found['system']['uid']),
            'lan_ip': found['network']['host_ip']}
    return mismatches(facts['host'], here)


def advice(different: list[tuple[str, str, str]], facts: dict) -> list[str]:
    old, names, hints = facts['host'], {label for label, _, _ in different}, []
    if names & {'User', 'User id'}:
        hints.append(f"Sign in as {old['username']} with user id {old['uid']}. The first user of a new system has 1000.")
    if 'System' in names:
        hints.append(f"Install {old['os_id'].capitalize()}, as on the old server.")
    return hints


def address(wanted: str, network: dict) -> dict | None:
    """How this device gets the address of the backup: what the settings need for it, or None when the person reserves it in the router."""
    import dhcp_probe
    import server_address
    import static_ip
    interface, now = network['interface'], network['host_ip']
    with Progress('Checking the address') as progress:
        here = server_address.network_of(interface, now)
        used = here is not None and ipaddress.IPv4Address(wanted) in here and (wanted == network['gateway'] or server_address.in_use(wanted, interface))
        progress.clear()
    if here is not None and ipaddress.IPv4Address(wanted) not in here:
        raise RuntimeError(f'The backup needs the address {wanted}, but this server is in the network {here}.\n'
                           'Connect it to the network of the old server and run this again.')
    if used:
        raise RuntimeError(f'Another device in your network uses {wanted}. If it is the old server, turn it off and run this again.')
    heading('SERVER ADDRESS')
    print(f'  The server needs the address from the backup, {wanted}. It has {now} now.\n')
    if here is not None and static_ip.detect_system(interface):
        print('  [1] Set it on this server (recommended)')
        print('      melSanKel does this. If the connection is lost, the change undoes itself.')
        print('  [2] Reserve it in the router')
        print('      You do this yourself. Then restart the server and run this again.\n')
        if choice(('1', '2')) == '1':
            reserve = dhcp_probe.gives(interface, wanted)
            return {'stable_ip': 'installer', 'move_to': wanted, **({} if reserve is None else {'reserve': reserve})}
        blank_line()
    static_ip.show_reservation(wanted, interface)
    blank_line()
    print('  Then restart the server and run this again:')
    blank_line()
    command_block('bash install.sh restore')
    return None


def settings(facts: dict, found: dict) -> dict:
    """The settings of the backup, with the system and the network card of this device."""
    old = facts['config']
    if old.get('meta', {}).get('format_version') != setup_config.FORMAT_VERSION:
        raise RuntimeError('This backup was made by another version of melSanKel. Restore it with the version that made it.')
    if old.get('storage') or old['paths']['stacks_dir'] != setup_config.DEFAULT_STACKS:
        raise RuntimeError('The old server kept its data on a separate disk. Install melSanKel first (bash install.sh), choose the disk there, '
                           'then run: sudo mlsk backup restore FILE')
    return {'meta': {'format_version': setup_config.FORMAT_VERSION}, 'system': found['system'], 'network': dict(found['network']),
            'domain': old['domain'], 'tls': old.get('tls') or {'mode': 'production'}, 'paths': {'stacks_dir': setup_config.DEFAULT_STACKS},
            'access': old['access'], 'extras': old.get('extras') or {'services': 'none'}, 'notifications': old['notifications'], 'images': old['images']}


def prepare(source: str | None) -> int:
    target = setup_config.config_path()
    if os.geteuid() == 0:
        raise RuntimeError('Run as a regular SSH user, without sudo.')
    if target.exists():
        if state():
            print('  A restore was started here and goes on now.')
            return 0
        raise RuntimeError('melSanKel is already installed here. To replace its data with a backup, run: sudo mlsk backup restore FILE')
    if not sys.stdin.isatty():
        raise RuntimeError('A restore asks for the recovery key, so it needs an interactive SSH terminal.')
    marker().unlink(missing_ok=True)
    heading('RESTORE ON A NEW SERVER')
    print('  The backup brings back your settings, accounts, certificate, applications and the backup schedule.')
    blank_line()
    print('  Have ready:')
    print('    the recovery key of the backup')
    print('    the login of your Tailscale account, if you used it')
    blank_line()
    print('  Nothing is changed before you confirm.')
    blank_line()
    found = setup_config.detect()
    setup_config._require_supported_system(found['support'])
    setup_config._require_clean_host()
    setup_config._memory_and_disk_notes()
    setup_config.ensure_tools({'ip': 'iproute2', 'age': 'age', 'rclone': 'rclone'}, target)
    if not found['network']['interface']:
        found['network'] = setup_config._network()
    if not (found['network']['interface'] and found['network']['host_ip'] and found['network']['gateway']):
        raise RuntimeError('This server has more than one connection, or none. Leave only the cable or only Wi-Fi on and run this again.')
    archive = find(source, Path.home())
    downloaded = archive.parent == Path.home() / 'melSanKel_restore'
    blank_line()
    if _root('unpack', archive).returncode:
        raise RuntimeError('The backup was not opened. Nothing was changed.')
    printed_elsewhere()
    confirmed = False
    try:
        facts = json.loads(_root('facts', stdout=subprocess.PIPE, text=True).stdout or '{}')
        if not facts:
            raise RuntimeError('The settings in the backup could not be read. Nothing was changed.')
        different = compare(facts, found)
        others = [item for item in different if item[0] != 'Address']
        if others:
            from backup_restore import refusal
            raise RuntimeError(refusal(others, advice(others, facts)))
        config = settings(facts, found)
        if different:
            change = address(facts['host']['lan_ip'], config['network'])
            if change is None:
                return 1
            config['network'].update(change)
        else:
            config['network']['stable_ip'] = setup_config._server_address_choice(None, config['network']['interface'], config['network']['host_ip'], other_address=False)
        setup_config.validate(config)
        summary(facts, config)
        from backup_restore import restore_word
        if ask('type RESTORE to continue (Enter cancels)', optional=True, check=restore_word) != 'RESTORE':
            raise RuntimeError('Nothing was changed.')
        setup_config.save(target, config)
        marker().write_text(json.dumps({'archive': archive.name, 'place': str(archive.parent), 'downloaded': str(archive.parent) if downloaded else '',
                                        'ssh': facts['host'].get('ssh', '')}) + '\n')
        marker().chmod(0o600)
        confirmed = True
        return 0
    finally:
        if not confirmed:
            _root('discard')


def summary(facts: dict, config: dict) -> None:
    network = config['network']
    known = {module.ID: module.LABEL for module in plugins.load('services')}
    heading('SUMMARY')
    columns([('Domain', config['domain']['name']), ('Address', setup_config._address_text(network)), ('Network', network['interface']),
             ('Old server', f"{facts['config']['system']['hostname']}, {facts['host']['os_id'].capitalize()} {facts['host']['os_version']}, {facts['host']['architecture']}"),
             ('Services', name_list(sorted((known.get(slug, slug) for slug in facts['apps']), key=str.casefold)))])
    blank_line()
    print('  It takes about 20 to 40 minutes.' + (' You are needed once more, for the sign-in to Tailscale.' if access.uses(config, 'tailscale') else ''))
    blank_line()


# --- as root --------------------------------------------------------------------------------------------------------------------

def discard() -> None:
    if STAGE.is_symlink():
        raise RuntimeError('Unexpected link: ' + str(STAGE))
    if STAGE.exists():
        shutil.rmtree(STAGE)


def unpack(archive: Path) -> None:
    import app_registry
    import backup_restore_missing
    from backup_restore import extract_checked
    discard()
    STAGE.mkdir(mode=0o700)
    try:
        print('  The whole backup is opened and checked first.')
        blank_line()
        manifest = extract_checked(archive, STAGE / 'content')
    except BaseException:
        discard()
        raise
    status('  ✓', 'The recovery key fits and the backup is complete', 'success')
    left = backup_restore_missing.left_lines(manifest, app_registry.names(STAGE / 'content'))
    if left:
        blank_line()
    for line in left:
        print(line)


def content() -> tuple[dict, Path]:
    """The unpacked backup, checked again: a restore can go on days later."""
    import backup_archive
    folder = STAGE / 'content'
    if not folder.is_dir():
        raise RuntimeError('The opened backup is missing. Remove this installation with bash install.sh uninstall and bash install.sh reset, then restore again.')
    backup_archive.verify(folder)
    return json.loads((folder / backup_archive.MANIFEST).read_text()), folder


def facts() -> dict:
    manifest, folder = content()
    return {'host': manifest['host'], 'apps': manifest['inventory'].get('apps', []), 'config': tomllib.loads((folder / CONFIG).read_text())}


def complete(backed_up: bool, ssh_was_safe: bool = False) -> None:
    """The last screen: what applies now, and what is left to do."""
    import changes_report
    import docker_access
    import raspberry_pi
    import ssh_access
    config = setup_config.load()
    connect = docker_access.reconnect(config['system']['username'], config['network']['host_ip'])
    older = docker_access.session_is_older()
    heading('RESTORE COMPLETE')
    columns([('Passwords', 'those of the backup, sign in everywhere as before'), ('Recovery key', 'the one of the backup applies again'),
             *([('Split DNS', 'stays as it is in Tailscale')] if access.uses(config, 'tailscale') else []),
             *([('Changes', f'what was changed on this server: cat ~/{changes_report.NAME}')] if (Path.home() / changes_report.NAME).is_file() else [])])
    steps = []
    memory = raspberry_pi.waiting()
    if memory or raspberry_pi.RESTART.exists():
        # One restart does all of it: the updates, the memory of the containers on a Raspberry Pi and the access to Docker.
        if memory:
            why = 'Restart the server. Beszel can then show the memory of your services' + (', and your SSH session gets access to Docker:' if older else ':')
        else:
            why = 'Restart the server, the updates of the system need it' + ('. Your SSH session then gets access to Docker:' if older else ':')
        steps += [(why, ['sudo reboot']), ('Connect again when the server is back:', connect[-1:])]
    elif older:
        steps.append(('Connect again, this SSH session has no access to Docker yet:', connect))
    if not backed_up:
        steps.append(('Make a first backup:', ['sudo mlsk backup now']))
    if ssh_was_safe and not ssh_access.is_on():  # the keys belong to a server, so they are not in the backup
        steps.append(('SSH was safe on the old server. Here a password is enough again:', ['mlsk ssh setup']))
    if not steps:
        return
    heading('STILL TO DO')
    for number, (text, commands) in enumerate(steps, 1):
        if number > 1:
            blank_line()
        print(f'  {number}. {text}')
        blank_line()
        command_block(*commands, indent='       ')


def finish() -> None:
    folder = state().get('downloaded')
    if folder and Path(folder) == Path.home() / 'melSanKel_restore' and not Path(folder).is_symlink():
        shutil.rmtree(folder, ignore_errors=True)
    _root('discard')
    marker().unlink(missing_ok=True)


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    action = argv[0] if argv else ''
    try:
        if action == 'active' and len(argv) == 1:
            return 0 if state() and setup_config.config_path().exists() else 1
        if action == 'prepare' and len(argv) <= 2:
            return prepare(argv[1] if len(argv) == 2 else None)
        if action == 'finish' and len(argv) == 1:
            finish()
            return 0
        if action == 'ssh' and len(argv) == 1:  # asked before `finish`, for `complete`
            sys.stdout.write(state().get('ssh', '') + '\n')
            return 0
        if action == 'complete' and len(argv) == 3 and argv[1] in ('backup', 'no-backup') and argv[2] in ('safe', ''):
            complete(argv[1] == 'backup', argv[2] == 'safe')
            return 0
        if action in ('unpack', 'facts', 'discard') and os.geteuid() == 0:
            if action == 'unpack' and len(argv) == 2:
                unpack(Path(argv[1]))
            elif action == 'facts':
                sys.stdout.write(json.dumps(facts()) + '\n')
            else:
                discard()
            return 0
        print('  Use: bash install.sh restore [FILE or FOLDER]', file=sys.stderr)
        return 2
    except (KeyboardInterrupt, EOFError, Paused):
        print('\n  Interrupted. Nothing was changed.' if action == 'prepare' else '', file=sys.stderr)
        return 130
    except (OSError, RuntimeError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        show_error(str(error))
        if getattr(error, 'commands', None):
            command_block(*error.commands, file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
