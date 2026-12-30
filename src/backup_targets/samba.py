"""Backup destination: a Samba share or NAS through rclone."""
import configparser
import json
import os
import re
import subprocess
from pathlib import Path
from interaction import ask
from terminal_format import heading as _heading
from terminal_format import blank_line, status
from terminal_format import output as print
import rclone_config
import samba_name
from rclone_config import _call, _save

ID = "samba"
LABEL = "Samba share"
CHOICE = "Samba share or NAS"
SHORT_LABEL = "Samba"
PREPARE = "a Samba share"
DEFAULT_RETAIN = 30
ORDER = 20
REMOTE_NAME = "melsankel_samba"
RESTORE_CHOICE = "On a Samba share or NAS"
RESTORE_PLACE = "on this share"


def _targets(root):
    return Path(root) / "_lab/backup-targets.json"


def _folder(data):
    """The folder of this server under the share. A connection from before it had a name keeps its old place."""
    if "folder" not in data:
        return "melSanKel_backups"
    if not re.fullmatch(r"[a-z0-9-]+_[0-9a-f]+", str(data["folder"])):
        raise ValueError("Invalid Samba backup folder.")
    return "melSanKel_backups/" + data["folder"]


def remote_path(root):
    """The rclone address of the folder that holds the copies."""
    data = json.loads(_targets(root).read_text())
    base = data["samba_path"]
    if not base or base.startswith("/") or ".." in Path(base).parts:
        raise ValueError("Invalid Samba backup base path.")
    return REMOTE_NAME + ":" + base.rstrip("/") + "/" + _folder(data)


def location(folder):
    """Where the copies are, in words (T20)."""
    try:
        config = configparser.ConfigParser(interpolation=None)
        config.read(rclone_config.config_path(folder))
        data = json.loads(_targets(folder).read_text())
        host = data.get("samba_name") or config.get(REMOTE_NAME, "host", fallback="")
        return f"//{host}/{data['samba_path']}/{_folder(data)}"
    except (OSError, ValueError, KeyError):
        return "melSanKel_backups"


def works_note(root):
    """Which computer the name led to, so that a wrong one is seen."""
    try:
        name = json.loads(_targets(root).read_text()).get("samba_name")
    except (OSError, ValueError):
        return ""
    config = configparser.ConfigParser(interpolation=None)
    config.read(rclone_config.config_path(root))
    address = config.get(REMOTE_NAME, "host", fallback="")
    return f"{name} is at {address}. If the address changes, the server finds the computer by its name." if name and address else ""


def refresh(root):
    """Before a backup: when the share was given by the name of its computer, use the address that computer has now."""
    try:
        name = json.loads(_targets(root).read_text()).get("samba_name")
    except (OSError, ValueError):
        return
    found = samba_name.find(name) if name else ""
    path = rclone_config.config_path(root)
    config = configparser.ConfigParser(interpolation=None)
    config.read(path)
    if not found or not config.has_section(REMOTE_NAME) or config.get(REMOTE_NAME, "host", fallback="") == found:
        return
    owner = path.stat()
    _save(root, REMOTE_NAME, {**dict(config[REMOTE_NAME]), "host": found})
    if os.geteuid() == 0:
        os.chown(path, owner.st_uid, owner.st_gid)


def forget(root):
    """The share path is kept next to the rclone section; it goes with it. The folder name stays: a new connection uses it again."""
    from backup_manager import atomic_text
    path = _targets(root)
    if path.exists():
        data = json.loads(path.read_text())
        data.pop("samba_path", None)
        data.pop("samba_name", None)
        atomic_text(path, json.dumps(data, indent=2) + "\n")


def removal_notes():
    return []


def uninstall_action(location):
    return None  # the generic line is used


def _last_entry(root):
    """(share, username) of the connection entered before, also one that did not work; empty texts when there is none.
    The password is never offered again."""
    config = configparser.ConfigParser(interpolation=None)
    try:
        config.read(rclone_config.config_path(root))
        saved = config[REMOTE_NAME]
        data = json.loads(_targets(root).read_text())
        share = f"//{data.get('samba_name') or saved['host']}/{data['samba_path']}"
    except (OSError, ValueError, KeyError, configparser.Error):
        return "", ""
    user, domain = saved.get("user", ""), saved.get("domain", "WORKGROUP")
    return share, user if not user or domain == "WORKGROUP" else domain + "\\" + user


def configure(root):
    import backup_settings as rules
    _heading('SAMBA SHARE')
    last_share,last_user=_last_entry(root)
    def share_ok(address):
        try:
            rules.check_samba_share(address)
        except ValueError as exc:
            return str(exc)
        return None
    address=ask('share' if last_share else 'share, for example //192.168.1.10/backups',default=last_share or None,check=share_ok,key='samba_share')
    host,share,subdir=rules.check_samba_share(address)
    subdir=rules.without_own_folders(subdir)
    named=not samba_name.is_address(host)
    address=samba_name.find(host)
    if named and not address:
        status('',f'{host} was not found on this network. If the share does not work, enter the IP address of that computer.','warning')
    # A Windows domain is rare, so it is not asked for: it can stand in front of the name, as Windows writes it.
    domain,_,user=ask('username',default=last_user or 'guest',key='samba_user').rpartition('\\')
    password=ask('password',secret=True,optional=True,key='samba_password')
    obscured=_call(root,'obscure','-',input=password+'\n') if password else ''
    _save(root,'melsankel_samba',{'type':'smb','host':address or host,'user':user,'pass':obscured,'domain':domain or 'WORKGROUP'})
    path=Path(root)/'_lab/backup-targets.json'
    targets=json.loads(path.read_text()) if path.exists() else {}
    targets.pop('samba_name',None)
    if named and address:targets['samba_name']=host
    targets['samba_path']=share+('/'+subdir if subdir else '')
    targets.setdefault('folder',rules.own_folder(root))
    path.write_text(json.dumps(targets,indent=2)+'\n');path.chmod(0o600)


def open_for_restore(last, _private):
    """The connection for a restore on a new server."""
    import backup_settings as rules

    def check(address):
        try:
            rules.check_samba_share(address)
        except ValueError as error:
            return str(error)
        return None

    _heading('SAMBA SHARE')
    print('  It must be in this network. The access from outside is not set up yet.')
    blank_line()
    address = ask('share' if last.get('share') else 'share, for example //192.168.1.10/backups', default=last.get('share'), check=check)
    last['share'] = address
    host, share, folder = rules.check_samba_share(address)
    name, host = host, samba_name.find(host)
    if not host:
        raise ValueError(f'{name} was not found on this network. Enter the IP address of that computer instead of its name.')
    typed = last['user'] = ask('username', default=last.get('user') or 'guest')
    domain, _, user = typed.rpartition('\\')  # a Windows domain is rare: it can stand in front of the name
    password = ask('password', secret=True, optional=True)
    hidden = subprocess.run(['rclone', 'obscure', '-'], input=password + '\n', capture_output=True, text=True, check=True).stdout.strip() if password else ''
    section = {'type': 'smb', 'host': host, 'user': user, 'pass': hidden, 'domain': domain or 'WORKGROUP'}
    return section, share + (f'/{folder}' if folder else ''), host, ()
