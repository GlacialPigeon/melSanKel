"""RESTORE.txt next to the backups: what the new device must have in common with this one, and the commands.

Written again with every backup, on every destination. Nobody can look these values up in an encrypted archive while the
new system is being installed. It holds no key, password or token.
"""
from __future__ import annotations

import subprocess
import textwrap
from pathlib import Path

import access
import backup_manager as manager
import release
from terminal_format import status

NAME = 'RESTORE.txt'


def _apps(names: list[str]) -> str:
    # A name is never split: its spaces are no place for a line break.
    text = textwrap.fill('Applications:  ' + ', '.join(name.replace(' ', '\0') for name in names), 100, subsequent_indent=' ' * 15, break_on_hyphens=False)
    return text.replace('\0', ' ')


def text(facts: dict, config: dict, archive: str, apps: list[str], older=()) -> str:
    """`apps` are names as the owner knows them. `older`: [(name, archive)] of what only an older backup has."""
    system, network = config['system'], config['network']
    kept = 'reserved in the router' if network.get('stable_ip') == 'router' else 'static address, set on this server'
    user_id = f"{facts['username']} (user id {facts['uid']}, the first user of a new system has 1000)"
    tailscale = access.uses(config, 'tailscale')
    accounts = '   - the login of your Tailscale account\n' if tailscale else ''
    afterwards = f"""   - Tailscale: delete the old device in the admin console, approve the route {facts['lan_ip']}/32 of the new one
     and disable its key expiry. Split DNS stays as it is.
""" if tailscale else ''
    return f"""melSanKel - HOW TO RESTORE THIS BACKUP
======================================

Newest backup: {manager.archive_time(archive)}
               {archive}
{_apps(apps)}{''.join(f"""
{'Not in it:' if not number else '':15}{name}, take the backup from {manager.archive_time(other)}""" for number, (name, other) in enumerate(older))}

1. INSTALL THE NEW SYSTEM. THIS MUST BE THE SAME AS BEFORE:

   System            {facts['os_id'].capitalize()} {facts['os_version']} (no desktop needed)
   User              {user_id}
   Address on LAN    {facts['lan_ip']} ({kept})
                     The restore can set it on the new device. The device has to be in the same network
                     as before, and the old server has to be off.
   Domain            {facts['domain']} (it comes from the backup, you do not type it)

   This may be different: the name of the server (it was {system['hostname']}), the network card (it was {network['interface']}),
   Wi-Fi or cable, the disk, the processor (it was {facts['architecture']}; your own applications need images for the new one).

2. HAVE READY:

   - the recovery key (AGE-SECRET-KEY-1...). It is NOT in this file and nobody can replace it.
{accounts}   - this folder with the backups

3. RESTORE. On the new device, as the user above:

   sudo apt update && sudo apt install -y git
   git clone {release.REPOSITORY}
   cd {release.REPOSITORY.rstrip('/').rsplit('/', 1)[-1]}
   bash install.sh restore

   You choose the backup from this share or from a file on the server. No domain token, no new accounts and
   no backup setup are needed: all of that is in the backup.

4. AFTERWARDS:

{afterwards}   - Check everything:  sudo mlsk selftest
   - Make a new backup: sudo mlsk backup now
"""


def write(names, archive: str, apps: list[str], older=()) -> None:
    """Put the note on every destination. A backup never fails because of it."""
    folder = manager.staging_directory() if 'local' in names else manager.private_staging()
    path = Path(folder) / NAME
    failed = []
    try:
        manager.atomic_text(path, text(manager.host_facts(), manager.configured(), archive, apps, older), 0o600)
        manager._share_with_user(path)
        for name in names:
            if name != 'local':
                try:
                    manager.rclone('copyto', str(path), manager.remote_path(name) + '/' + NAME)
                except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
                    failed.append(error)
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as error:
        failed.append(error)
    for error in failed:
        status('  !', f'{NAME}, the note on how to restore, was not written: {error}', 'warning')
