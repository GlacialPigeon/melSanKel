#!/usr/bin/env python3
"""Finalize an already verified full uninstall so setup can start from scratch."""
from __future__ import annotations
import grp
import os
import pwd
import shutil
import subprocess
import sys
from pathlib import Path
from terminal_format import blank_line, command_block, error, heading, output, status
from interaction import choice as choose_number

import change_journal as journal
import changes_report
import config_home
import packages
from rollback_host import managed_packages
from setup_config import config_path, load

ROUTING_FILE=Path('/etc/sysctl.d/90-melsankel-routing.conf')

STATUS=Path("/var/lib/melsankel-status")
DOCKER_PATHS=("/var/lib/docker","/var/lib/containerd","/etc/docker")


def _clear_setup_state(config: Path, expected_uid: int) -> None:
    """Validate every checkpoint before clearing any; never remove backup archives."""
    states={'storage-reboot.json':expected_uid,'disk-preparation.json':0,
            'restore-location.json':expected_uid,'setup-progress.json':expected_uid}
    existing=[]
    for name,owner in states.items():
        state=config.parent/name
        if state.is_symlink():raise RuntimeError('Setup state is a symbolic link: '+name)
        if not state.exists():continue
        if not state.is_file() or state.stat().st_uid!=owner:
            raise RuntimeError('Setup state has unexpected ownership or type: '+name)
        existing.append(state)
    for state in existing:state.unlink()


def remove_config_folder(config: Path, expected_uid: int) -> list:
    """Delete the whole `~/.config/melsankel` after every entry was checked (U5), and `~/.config` if the installation created it.

    The folder holds the settings, the step checkpoints and receipts; the list of files is not repeated here, so a
    new file is never forgotten. Nothing is followed through a link, and nothing owned by another user is touched.
    """
    folder=config.parent
    if not os.path.lexists(folder):
        return []
    if folder.is_symlink() or not folder.is_dir():
        raise RuntimeError('The melSanKel settings folder is a link or not a folder: '+str(folder))
    for walk_root,directories,files in os.walk(folder,followlinks=False):
        for name in (*directories,*files):
            path=Path(walk_root)/name
            if path.is_symlink():
                raise RuntimeError('The melSanKel settings folder holds a symbolic link: '+str(path))
            if path.stat().st_uid not in (expected_uid,0):
                raise RuntimeError('The melSanKel settings folder holds a file of another user: '+str(path))
    created_parent=(folder/config_home.MARKER).is_file()
    shutil.rmtree(folder)
    removed=[folder]
    parent=folder.parent
    try:
        (parent/'rclone').rmdir()  # rclone makes it when it starts; one with something in it belongs to somebody
    except OSError:
        pass
    if created_parent and parent.name=='.config' and not parent.is_symlink():
        try:
            parent.rmdir()  # only when nothing else lives there
            removed.append(parent)
        except OSError:
            pass
    return removed


def _leftovers(events: list[dict], config: dict) -> list[str]:
    """Docker data, the bridge and group, folders and the Bitwarden data that a finished removal leaves nowhere (U1, U3, U6, U8, U13)."""
    errors=[]
    if 'docker-ce' in managed_packages(events):
        for name in DOCKER_PATHS:
            if os.path.lexists(name):
                errors.append(f"{name} is still there (Docker data)")
        link=subprocess.run(["ip","-o","link","show","dev","docker0"],capture_output=True,text=True,check=False)
        if link.returncode==0:
            errors.append("The network bridge docker0 is still there, until the server restarts")
        group=subprocess.run(["getent","group","docker"],capture_output=True,text=True,check=False)
        if group.returncode==0 and group.stdout.strip().split(":")[-1]=="":
            errors.append("The docker group is still there")
    for path,_how in journal.created_dirs(events):
        if os.path.lexists(path):
            errors.append(f"{path} is still there")
    try:
        data=Path(pwd.getpwnam(config["system"]["username"]).pw_dir)/".config/melsankel-bitwarden"
    except (KeyError,TypeError):
        data=None
    if data is not None and os.path.lexists(data):
        errors.append(f"{data} is still there")
    return errors


def pending() -> list[str]:
    from host_storage import mount_info, verify as verify_storage
    storage_unavailable=False
    try:
        config=load(allow_stale=True)
        storage=config.get('storage',{})
        if storage.get('managed_fstab') is True:
            mountpoint=storage.get('mountpoint','')
            info=mount_info(mountpoint)
            fstab=Path('/etc/fstab')
            lines=fstab.read_text().splitlines() if fstab.is_file() else []
            configured=any(len((fields:=line.split('#',1)[0].split()))>=2
                           and fields[1]==mountpoint for line in lines)
            events=journal._events()
            proof=next((e for e in reversed(events)
                        if e.get('kind')=='full_uninstall'
                        and e.get('status')=='applied'
                        and e.get('storage_uuid')==storage.get('uuid','')
                        and e.get('storage_disposition') in ('removed','unavailable')),None)
            if info.get('target')==mountpoint or configured:
                try:
                    verify_storage(config)
                except (OSError,RuntimeError,ValueError):
                    if not proof or proof.get('storage_disposition')!='unavailable':
                        raise
                    storage_unavailable=True
            elif proof:
                storage_unavailable=proof.get('storage_disposition')=='unavailable'
            else:
                raise RuntimeError('Full uninstall has not verified removal of data from the selected disk.')
        else:
            try:
                verify_storage(config)
            except (OSError,RuntimeError,ValueError):
                unavailable_proof=any(e.get('kind')=='full_uninstall'
                                     and e.get('status')=='applied'
                                     and e.get('storage_uuid')==storage.get('uuid','')
                                     and e.get('storage_disposition')=='unavailable'
                                     for e in journal._events())
                if not storage.get('mountpoint') or not unavailable_proof:
                    raise
                storage_unavailable=True
    except (OSError,RuntimeError,ValueError):return ['The data disk could not be checked, connect it']
    errors=[]
    events=journal._events()
    for e in events:
        if e.get("kind")!="file_before":continue
        p=Path(e["path"])
        if p.is_symlink():
            errors.append(f"{p} is a link now, look at it yourself")
        elif e.get("existed"):
            if not p.is_file() or journal._digest(p.read_bytes())!=e.get("sha256"):
                errors.append(f"{p} is not as it was before the installation")
        elif p.exists():
            errors.append(f"{p} is still there")
    mountpoint=Path(config.get('storage',{}).get('mountpoint','')) if storage_unavailable else None
    for e in events:
        path=Path(e.get("path",""))
        under_unavailable_disk=(mountpoint is not None and mountpoint.is_absolute()
                                and (path==mountpoint or mountpoint in path.parents))
        if under_unavailable_disk:
            continue
        if e.get("kind")=="managed_dir_sealed" and path.exists():
            errors.append(f"{e['path']} is still there")
        if e.get("kind")=="root_created" and path.exists() and not journal.only_user_data(path):
            errors.append(f"{e['path']} is still there")
    ownership={}
    for e in events:
        if e.get("kind")=="package_change":
            ownership.setdefault(e["package"],bool(e["previously_installed"]))
    applied={e["package"] for e in events if e.get("kind")=="package_change" and e.get("status")=="applied"}
    if any(e.get("kind")=="bitwarden_cli" and e.get("status")=="applied" for e in events):
        if shutil.which("bw"):
            errors.append("The Bitwarden CLI is still installed")
    for name in sorted(applied):
        if not ownership.get(name,True) and packages.is_installed(name):
            errors.append(f"The package {name} is still installed")
    groups={}
    for e in events:
        if e.get("kind")=="group_change":
            groups.setdefault(e["user"],bool(e.get("previously_member")))
    for username,old in groups.items():
        if old:continue
        try:
            if "docker" in [x.gr_name for x in grp.getgrall() if username in x.gr_mem]:
                errors.append(f"{username} still belongs to the docker group")
        except KeyError:
            pass
    routed=[e for e in events if e.get("kind")=="ip_forward"]
    if routed and any(e.get("status")=="applied" for e in routed):
        p=subprocess.run(["sysctl","-n","net.ipv4.ip_forward"],capture_output=True,text=True)
        # The value recorded before the change may have been set by Docker itself (Docker turns forwarding on),
        # and removing Docker (or a restart) legitimately turns it off. Forwarding only stays wrong when
        # melSanKel left it on although it was off before, or when its own setting file is still there.
        if p.returncode or (p.stdout.strip()=="1" and routed[0]["original"]=="0") or ROUTING_FILE.exists():
            errors.append("This server still passes on network traffic (IPv4 forwarding is on)")
    if any(e.get("kind")=="docker_network" and e.get("status")=="applied" for e in events):
        if shutil.which("docker"):
            p=subprocess.run(["docker","network","inspect","mlsk_lab"],capture_output=True)
            if p.returncode==0:
                errors.append("The Docker network mlsk_lab is still there")
    errors.extend(_leftovers(events,config))
    return errors


def remove_diagnostics(root=None) -> list:
    """Delete the install event log, the details log and saved reports.

    They hold command lines and output of this installation, so a reset leaves
    none of them behind. Returns the files that were removed.
    """
    import events
    root=root or events.clone_root()
    removed=[]
    if root is None:return removed
    legacy=Path(root)/"install-debug.log"  # written by the removed `record` command; it held the recovery key in plain text (U7)
    for path in (*events.local_artifacts(root),legacy):
        if path.is_symlink() or path.is_file():
            if path==legacy:
                status("",path.name+" may contain a recovery key in plain text. It is deleted now.","warning")
            path.unlink();removed.append(path)
    # Python leaves compiled files in the clone when it runs through sudo (U7).
    for name in ("src","dev/tests"):
        cache=Path(root)/name/"__pycache__"
        if cache.is_dir() and not cache.is_symlink():
            shutil.rmtree(cache);removed.append(cache)
    return removed


def main() -> int:
    if os.geteuid()!=0 or not os.environ.get("SUDO_USER"):
        output("  Run this without sudo (it asks for the password itself):",file=sys.stderr)
        command_block("bash install.sh reset", file=sys.stderr)
        return 1
    if not journal.STATE.is_dir() or journal.STATE.is_symlink():
        error("There is no installation to reset on this server.")
        return 1
    issues=pending()
    if issues:
        error("Nothing was reset, because this is still left of melSanKel:")
        for issue in issues:output("    "+issue,file=sys.stderr)
        blank_line(file=sys.stderr)
        output("  Restart the server and try again. If this does not help, run the removal again:",file=sys.stderr)
        blank_line(file=sys.stderr)
        command_block("bash install.sh uninstall",file=sys.stderr)
        return 2
    if not sys.stdin.isatty():
        error("Run this in an interactive SSH terminal.");return 1
    heading("RESET")
    output("  This deletes the settings and the records of melSanKel on this server, so that a new installation starts from the beginning.")
    output("  Your backups stay. Tailscale Admin and your router cannot be changed from here.\n")
    output('  [1] Delete the settings and records\n  [2] Cancel\n')
    if choose_number(yes_no=True)!='1':
        blank_line();output("  Cancelled, nothing was changed.");return 1
    blank_line()
    config=config_path()
    account=pwd.getpwnam(os.environ["SUDO_USER"])
    if config.exists():
        if config.is_symlink() or config.stat().st_uid!=account.pw_uid:
            error("The settings belong to another user, so they were not deleted. Run it as the user who installed melSanKel.")
            return 2
    try:_clear_setup_state(config,account.pw_uid)
    except (OSError,RuntimeError) as exc:
        error("The reset stopped: "+str(exc))
        return 2
    if config.exists():config.unlink()
    try:remove_config_folder(config,account.pw_uid)
    except (OSError,RuntimeError) as exc:
        error("The reset stopped: "+str(exc))
        return 2
    if STATUS.exists():
        if STATUS.is_symlink() or STATUS.stat().st_uid!=0:
            error("The records of the installation steps have an unexpected owner. The reset stopped.");return 2
        shutil.rmtree(STATUS)
    import restore_install
    restore_install.discard()  # an unpacked backup of a restore that was not finished
    remove_diagnostics()
    changes_report.remove({'system':{'username':account.pw_name}})
    # The complete private journal is intentionally erased only after every
    # reversible system change has been verified as restored.
    shutil.rmtree(journal.STATE)
    status("","The settings and records are deleted.","success")
    for text,command in (("Start a new installation:","bash install.sh"),
                         ("Or bring everything back from a backup:","bash install.sh restore")):
        blank_line();output("  "+text)
        blank_line();command_block(command)
    return 0


if __name__=="__main__":
    sys.exit(main())

