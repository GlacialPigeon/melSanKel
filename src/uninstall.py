#!/usr/bin/env python3
"""Conservative melSanKel uninstall and revert: one command removes everything the installation made (13).

Never deletes untracked projects or user-modified host files. Docker and its data are deleted only when
melSanKel installed Docker itself, and only after the owner has seen what is not melSanKel's (U1). Local and remote
backups are never touched. No automatic system reboot.
"""
from __future__ import annotations
import argparse
import contextlib
import json
import os
import shlex
import pwd
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
import plugins
from events import clone_root
from terminal_format import Progress, blank_line, columns, command_block, error as _error, heading as _heading, name_list, status as _status
from terminal_format import color, output as print
from interaction import ask, choice as choose_number

import change_journal as journal
import changes_report
import uninstall_apps
import ssh_access
import uninstall_docker
from rollback_host import OVER_TAILSCALE, managed_packages, pulled_in, session_address, session_kind, undo_host
from setup_config import load

PULLED_IN = 'packages_pulled_in'  # only for the text, `--json` stays as it is
CLOSING = 'closing'  # the same
SAFE_SLUG = re.compile(r"^[a-z0-9_][a-z0-9_-]*$")
STACKS_ROOT = Path("/opt/stacks")
FSTAB_PATH = Path('/etc/fstab')
TAILSCALE_ADMIN = 'https://login.tailscale.com/admin/machines'
VAULT_TIMERS = ('melsankel-vault-signups-close', 'melsankel-vault-admin-off')
try:STACKS_ROOT=Path(load(allow_stale=True)['paths']['stacks_dir']).resolve()
except FileNotFoundError:pass


def _run(args: list[str]) -> tuple[bool, str]:
    try:
        p = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           text=True, timeout=180, check=False)
        return p.returncode == 0, (p.stderr or p.stdout)[-300:]
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, type(e).__name__


def _read(args: list[str]) -> tuple[bool, str]:
    """Like `_run`, but with the whole standard output (for lists)."""
    try:
        p = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=60, check=False)
        return p.returncode == 0, p.stdout
    except (OSError, subprocess.TimeoutExpired):
        return False, ''


def _owned_directories(root: Path) -> list[Path]:
    if root != STACKS_ROOT:
        raise RuntimeError("The folder to remove differs from the configured melSanKel data folder.")
    allowed: list[Path] = []
    events = journal._events()
    for e in events:
        if e.get("kind") != "managed_dir":
            continue
        p = Path(e["path"])
        if p.parent != root or not SAFE_SLUG.fullmatch(p.name):
            raise RuntimeError("Invalid recorded path; removal stopped.")
        if p.is_symlink():
            raise RuntimeError(f"Symbolic link detected: {p}")
        seals=[x for x in events if x.get("kind")=="managed_dir_sealed" and x.get("path")==str(p)]
        if not seals or not p.is_dir():
            continue
        if not journal.same_folder(p,seals[-1]):
            continue
        if p not in allowed:
            allowed.append(p)
    return allowed


def replaced_folders(plan: list[dict]) -> list[str]:
    """Folders of the installation that exist but are not the recorded ones any more. The removal leaves them alone."""
    return [Path(item["path"]).name for item in plan
            if item.get("kind")=="managed_dir" and item.get("status")=="PRESERVED_NOT_OWNED" and os.path.isdir(item["path"])]


class NotRecognised(RuntimeError):
    """Said before anything is asked: the removal would take Docker away under services that it does not touch."""
    commands=('bash install.sh report',)

    def __init__(self):
        super().__init__("melSanKel does not recognise its own folders, and their services are running.\nNothing was changed. Make a report and send it to us:")


def refuse_unknown_folders(root: Path, details: dict, read=None) -> None:
    replaced=set(replaced_folders(details.get("tracked_file_changes",[])))
    if not replaced or not shutil.which('docker'):
        return
    ok,listed=(read or _read)(['docker','ps','--format','{{.Label "com.docker.compose.project.working_dir"}}'])
    if ok and replaced & {Path(line).name for line in listed.splitlines() if Path(line).parent==root}:
        raise NotRecognised()


def _project_list(root: Path, owned: list[Path]) -> list[Path]:
    result=[]
    for path in owned:
        compose=path/"compose.yaml"
        if compose.is_file() and not compose.is_symlink():
            if not journal.compose_verified(compose):
                raise RuntimeError(f"Compose file is unverified or modified: {compose}. Automatic removal refused.")
            result.append(path)
    return result


def _network_created_here() -> bool:
    recorded=any(e.get("kind")=="docker_network" and e.get("name")=="mlsk_lab" and e.get("status")=="applied"
                 for e in journal._events())
    if not recorded or not shutil.which("docker"):
        return False
    ok,label=_run(["docker","network","inspect","mlsk_lab","--format",
                   '{{index .Labels "io.melsankel.managed"}}'])
    return ok and label.strip()=="true"


def _storage_availability(config: dict) -> tuple[bool, str]:
    storage=config.get("storage",{})
    try:
        from host_storage import verify as verify_storage
        verify_storage(config)
        return True, ""
    except (OSError,RuntimeError,ValueError) as exc:
        if storage.get("mountpoint"):
            return False, str(exc)
        raise


def _host_name(config: dict | None) -> str:
    return ((config or {}).get('system', {}).get('hostname')) or socket.gethostname()


def _backup_details(root: Path, storage_available: bool) -> tuple[str, list]:
    """(local backup folder, remote destinations as {"name", "label", "location"}). Backups are never touched."""
    settings = root / '_lab/backup-settings.json'
    if not storage_available or not settings.is_file():
        return '', []
    try:
        data = json.loads(settings.read_text())
    except (ValueError, OSError):
        return '', []
    local = data.get('local') if isinstance(data, dict) else None
    path = local.get('path', '') if isinstance(local, dict) else ''
    remotes = []
    if isinstance(data, dict):
        import backup_manager
        import backup_settings
        for name in data.get('remotes', []):
            if name not in backup_settings.REMOTES:
                continue
            try:
                place = backup_manager.location(name, folder=root, data=data)
            except (OSError, ValueError, RuntimeError, KeyError):
                place = 'melSanKel_backups'
            remotes.append({'name': name, 'label': backup_settings.LABELS[name], 'location': place})
    return path, remotes


def _kept_data(root: Path, owned: list[Path]) -> tuple[list, list]:
    """What people keep in the optional services: ([(what, service)] that is deleted, [what] whose own disk is not connected)."""
    here,away=[],[]
    for module in plugins.load('services'):
        if not hasattr(module,'KEEPS') or root/module.ID not in owned:continue
        if hasattr(module,'kept_in') and not module.kept_in(root).is_dir():away.append(module.KEEPS)
        else:here.append((getattr(module,'EXTRA_ORDER',module.ORDER),module.KEEPS,module.LABEL))
    return [(what,label) for _,what,label in sorted(here)],away


def _delete_elsewhere(root: Path, owned: list[Path]) -> list[dict]:
    """Data that is not in the folder of its service, for example on a disk of its own. The settings that name the place are still there."""
    results=[]
    for module in plugins.load('services'):
        if not hasattr(module,'delete_data') or root/module.ID not in owned:continue
        place=module.kept_in(root)
        if not place.is_dir():continue
        try:module.delete_data(root)
        except (OSError,RuntimeError) as error:results.append({"path":str(place),"status":"FAILED","detail":str(error)})
        else:results.append({"path":str(place),"status":"REMOVED"})
    return results


def describe(root: Path, storage_available: bool = True, config: dict | None = None) -> dict:
    owned=_owned_directories(root) if storage_available else []
    files=journal.plan()
    events=journal._events()
    projects=_project_list(root,owned) if storage_available else []
    kept,not_connected=_kept_data(root,owned)
    backup_path,remote_backups=_backup_details(root,storage_available)
    docker_ours='docker-ce' in managed_packages(events)
    user_apps=uninstall_apps.listing(root, storage_available)
    counts=(uninstall_docker.inventory(projects,_read,apps=[root/item["slug"] for item in user_apps]) if shutil.which('docker')
            else uninstall_docker.inventory([],lambda args:(False,'')))
    return {"tracked_directories": [str(p) for p in owned],
            "backup_path":backup_path,
            "remote_backups":remote_backups,
            "compose_projects": [str(p) for p in projects],
            "apps": [p.name for p in projects],
            "user_app_list": user_apps,
            "kept_data": kept,
            "kept_data_not_connected": not_connected,
            "kept_places": [str(module.kept_in(root)) for module in plugins.load('services') if hasattr(module,'kept_in') and root/module.ID in owned and not module.kept_in(root).is_dir()],
            "ssh_accounts": ssh_access.staying(),
            "packages": managed_packages(events),
            PULLED_IN: pulled_in(events),
            "tracked_file_changes": files,
            "managed_network": _network_created_here(),
            "boot_line": any(e.get("kind")=="kernel_options" for e in journal._events()),
            "storage_available": storage_available,
            "host_name": _host_name(config),
            "dns_stops": any(m.ID in {p.name for p in projects} for m in plugins.load('services') if getattr(m,'SERVES_DNS',False)),
            "docker": {"ours": docker_ours, "objects": counts,
                       "foreign": uninstall_docker.foreign_count(counts) if counts['available'] else 0},
            "limitations": [
                "Local and remote backups are never touched.",
                "Packages are preserved when removal could affect other services.",
                "External Tailscale Admin, router and phone settings require separate review.",
            ]}


def _labels() -> dict:
    return {module.ID:module.LABEL for module in plugins.load('services')}


def _service_names(slugs, known: dict | None = None) -> str:
    """`Pi-hole, Uptime Kuma`: the names of the services, in alphabetical order."""
    known=known or _labels()
    return name_list(sorted((known.get(slug,slug) for slug in slugs),key=str.casefold))


def _count(number: int, one: str) -> str:
    return f"{number} {one}{'' if number==1 else 's'}"


def _stays(details: dict) -> list:
    """What is still there afterwards, one place per line."""
    rows=[] if details.get('docker',{}).get('ours') else [('Docker','it was here before melSanKel')]
    places=[path for path in [details.get('backup_path')] if path]+[remote['location'] for remote in details.get('remote_backups',[])]
    rows+=[('Backups' if number==0 else ' ',color(place,'cyan')) for number,place in enumerate(places)] or [('Backups','there are none')]
    rows+=[('SSH',', '.join(details['ssh_accounts'])+', who can still sign in and use sudo')] if details.get('ssh_accounts') else []
    return rows+[('Computers' if number==0 else ' ',color(place,'cyan')) for number,place in enumerate(details.get('kept_places',[]))]


def _checkout(config: dict | None) -> list:
    """[`cd ~/melSanKel`]: the commands of the installer run in its folder, and `mlsk uninstall` was typed anywhere."""
    folder=clone_root()
    if folder is None:
        return []
    try:
        inside=folder.relative_to(pwd.getpwnam((config or {}).get('system',{}).get('username','')).pw_dir)
        if re.fullmatch(r'[\w./-]+',str(inside)):
            return ['cd ~/'+str(inside)]
    except (KeyError,ValueError):
        pass
    return ['cd '+shlex.quote(str(folder))]


def _preview(details: dict) -> None:
    """What needs attention first, then what goes and what stays. Every single change is in the recorded plan (--json)."""
    _heading("UNINSTALL")
    print(f"  This removes melSanKel and everything it installed on this server, {details['host_name']}.")
    docker=details.get('docker',{})
    counts=docker.get('objects',{})
    changes=details['tracked_file_changes']
    changed=[x["path"] for x in changes if x.get("kind")=="file" and x.get("status") in ("PRESERVED_USER_CHANGED","MANUAL_ACTION_REQUIRED")]
    replaced=replaced_folders(changes)
    attention=[]
    kept=[f'the {what} in {label}' for what,label in details.get('kept_data',[])]
    if kept:
        attention.append('This also deletes '+(', '.join(kept[:-1])+' and '+kept[-1] if len(kept)>1 else kept[0])+'.')
    for what in details.get('kept_data_not_connected',[]):
        attention.append(f'The disk with the {what} is not connected. They stay on it.')
    if docker.get('ours') and counts.get('available') and docker.get('foreign'):
        attention.append(uninstall_docker.foreign_text(counts))
    if details.get('dns_stops'):
        attention.append("Pi-hole stops. If your router gives out this server as DNS server, change that first. Otherwise your whole network finds no websites.")
    if not details.get("storage_available",True):
        attention.append("The data disk is not connected. What is on it cannot be deleted and stays there.")
    if replaced:
        attention.append("These folders stay, because they were replaced after the installation: "+', '.join(replaced)
                         +". If an older version of melSanKel restored them, run the restore again first: sudo mlsk backup restore")
    if changed:
        attention.append("These files stay, because they were changed after the installation: "+', '.join(changed))
    for text in attention:
        blank_line()
        _status('',text,'warning')
    apps=details.get('apps',[])
    packages=sorted({*details.get('packages',[]),*details.get(PULLED_IN,[])})
    files=sum(x.get("status")=="READY_TO_REVERT" for x in changes)+bool(details.get('boot_line'))
    gone=[('Services',_service_names(apps)+', with all their data')] if apps else []
    if docker.get('ours'):gone.append(('Docker','with all its containers, images and volumes'))
    if packages:gone.append(('Packages',', '.join(packages)))
    if files:gone.append(('System',_count(files,'file')+'. Added ones are deleted, changed ones get their old content back.'))
    for title,rows in (('Removed',gone),('Stays',_stays(details))):
        if rows:
            blank_line();print('  '+title);columns(rows,indent='    ')
    lines=uninstall_apps.preview_lines(details.get('user_app_list',[]),bool(docker.get('ours')))
    if lines:
        blank_line();print('  Your applications')
        for line in lines:print('    '+line)
    if not details['compose_projects'] and not details['tracked_directories'] and not details['managed_network'] and not files:
        blank_line();print("  There is nothing left to remove. Delete the records of the installation with:")
        blank_line();command_block("bash install.sh reset")
    blank_line()
    print("  Tailscale, your router and your phones are not changed from here. The end of the removal says what to do there.")


def _bitwarden_logout(config: dict) -> list:
    """Sign the Bitwarden CLI of the installing user out of the vault that is being removed (U6)."""
    try:
        account=pwd.getpwnam(config["system"]["username"])
    except (KeyError,TypeError):
        return []
    data=Path(account.pw_dir)/".config/melsankel-bitwarden"
    if not shutil.which("bw") or not data.is_dir() or data.is_symlink():
        return []
    ok,_=_run(["runuser","-u",config["system"]["username"],"--","env","BITWARDENCLI_APPDATA_DIR="+str(data),"bw","logout"])
    return [{"bitwarden":"logout","status":"REVERTED"}] if ok else []


def _remove_bitwarden_data(config: dict) -> list:
    """The Bitwarden CLI data of the installing user (logged-in session of the removed vault)."""
    try:
        account=pwd.getpwnam(config["system"]["username"])
    except (KeyError,TypeError):
        return []
    path=Path(account.pw_dir)/".config/melsankel-bitwarden"
    if not path.exists() and not path.is_symlink():
        return []
    if path.is_symlink() or not path.is_dir() or path.stat().st_uid!=account.pw_uid:
        return [{"path":str(path),"status":"PRESERVED_UNSAFE"}]
    shutil.rmtree(path)
    return [{"path":str(path),"status":"REMOVED"}]


def _docker_removed(result: dict) -> bool:
    return any(item.get("status")=="REVERTED" and "docker-ce" in item.get("packages",[]) for item in result["results"])


def _provider_label(config: dict) -> str:
    """Name of the domain provider, e.g. DuckDNS. A provider file that is missing must not stop an uninstall."""
    try:
        return plugins.get('providers',config.get('domain',{}).get('provider','')).LABEL
    except plugins.PluginError:
        return 'domain provider'


def _provider_removal(config: dict) -> str:
    """What is left at the domain provider, in its own words."""
    domain=config.get('domain',{}).get('name','')
    try:
        return plugins.get('providers',config.get('domain',{}).get('provider','')).removal(domain,**({'in_use':True} if config['domain'].get('in_use') else {}))
    except (plugins.PluginError,AttributeError):
        return f"delete the domain {domain} in your account"


def _ways_removal(config: dict) -> list:
    """What is left at the services for the access from outside, in their own words."""
    import access
    try:
        return [(way.LABEL,way.removal(config.get('domain',{}).get('name',''))) for way in access.chosen(config) if hasattr(way,'removal')]
    except plugins.PluginError:
        return []


def _target_action(remote: dict):
    """The own line of a backup destination for the uninstall summary, if its plugin has one."""
    try:
        return plugins.get('backup_targets',remote['name']).uninstall_action(remote['location'])
    except plugins.PluginError:
        return None


def manual_actions(config: dict, events: list[dict], details: dict) -> list[str]:
    """What only the owner can undo, built from what the journal and the saved settings say (U10, U12)."""
    config=config or {}
    network=config.get('network',{})
    domain=config.get('domain',{}).get('name','')
    host=details.get('host_name','')
    actions=[]
    tailscale=any(e.get('kind')=='tailscale_prefs' for e in events) or 'tailscale' in managed_packages(events)
    if tailscale:
        actions.append(f"Tailscale: in Tailscale Admin (https://login.tailscale.com/admin/machines) delete the device {host}, "
                       f"its route{' '+network['host_ip']+'/32' if network.get('host_ip') else ''} and the Split DNS entry"
                       f"{' for '+domain if domain else ''}.")
    if network.get('host_ip'):
        # With a static address set by melSanKel there is no reservation to remove.
        reserved=network.get('stable_ip')!='installer' or network.get('reserve') is True
        actions.append(f"Router: if its DNS server is {network['host_ip']}, set it back"
                       +(f". Remove the DHCP reservation for {network['host_ip']}." if reserved else "."))
    for remote in details.get('remote_backups',[]):
        special=_target_action(remote)
        actions.append(special or f"{remote['label']}: the backups are still in {remote['location']}. Delete them yourself if you do not need them.")
    actions.append("Phones: remove the topics in the ntfy app."+(" Sign out of the Tailscale app if you do not need it any more." if tailscale else ""))
    if domain:
        actions.append(f"Computers: restart them, or clear their DNS cache. They remember the names of {domain} for a while.")
        actions+=[f"{label}: {removal}, if you do not need it any more." for label,removal in _ways_removal(config)]
        if _provider_removal(config):actions.append(f"{_provider_label(config)}: {_provider_removal(config)}, if you do not need it any more.")
    if any(e.get('kind')=='group_change' and e.get('status')=='applied' and not e.get('previously_member') for e in events):
        actions.append("SSH: log out and log in again, this session still belongs to the docker group.")
    return actions


# Why something stays, for the person who looks at it afterwards. The states are part of the recorded result (--json).
REASONS={'PRESERVED_UNSAFE':'it is a link or belongs to another user, so it was not touched','PRESERVED_DAEMON_ACTIVE':'Docker still uses it',
         'PRESERVED_MOUNTPOINT':'a disk is mounted in it','PRESERVED_MOUNT_CONFIGURED':'the disk is still in /etc/fstab',
         'PRESERVED_MOUNT_CHANGED':'another disk is mounted there now','PRESERVED_STORAGE_UNAVAILABLE':'the data disk is not connected, its data was not deleted',
         'PRESERVED_USER_CHANGED':'it was changed after the installation','PRESERVED_NOT_SEALED':'it was changed while melSanKel was being installed',
         'PRESERVED_BY_DESIGN':'it stays on purpose','PRESERVED_CHANGED':'it was changed after the installation',
         'PRESERVED_NOT_EMPTY':'it is not empty','PRESERVED_NOT_OWNED':'melSanKel did not create it','PRESERVED':'it could not be removed','FAILED':'it could not be removed',
         'FAILED_UNMOUNT':'the disk could not be unmounted','MANUAL_REVIEW':'it needs a look'}


def _subject(item: dict) -> str:
    """What a line of the result is about."""
    if item.get('app'):return item['app']
    if item.get('packages'):return ', '.join(item['packages'])
    if item.get('group'):return (item['user']+' in the group ' if item.get('user') else 'group ')+item['group']
    known={'sysctl':'IPv4 forwarding','npm':'Bitwarden CLI','apt_mark':'list of installed packages','link':'network bridge '+str(item.get('link','')),
           'tailscale':'Tailscale '+str(item.get('tailscale','')),'network':'Docker network '+str(item.get('network','')),'bitwarden':'Bitwarden CLI'}
    named=next((text for key,text in known.items() if item.get(key)),None)
    return named or str(next((item[key] for key in ('path','compose','container') if item.get(key)),'something'))


def _state(item: dict) -> str:
    return item.get('status',item.get('result','UNKNOWN'))


def _outside_alarm(config: dict) -> bool:
    """`mlsk outage-alarm` is on: the outside service writes to the person when this server stops calling it."""
    try:return bool(re.search(r'^HEARTBEAT_URL="?[^"\s]',(Path(config['paths']['stacks_dir'])/'beszel/.env').read_text(),re.M))
    except (OSError,KeyError,UnicodeDecodeError):return False


def _closing(config: dict, events: list[dict], details: dict, applications: str | None) -> dict:
    """What the summary needs from the installation. It is read before the removal: `mlsk` runs from the folder that is deleted,
    and the names of the services and of the domain provider go with it."""
    network=config.get('network',{})
    ours='tailscale' in managed_packages(events)
    return {'names':_labels(),'stays':_stays(details),'backups':bool(details.get('backup_path') or details.get('remote_backups')),
            'checkout':_checkout(config),'host':details.get('host_name',''),'address':network.get('host_ip',''),
            'reserved':network.get('stable_ip')!='installer' or network.get('reserve') is True,'device':ours,
            'static':network.get('stable_ip')=='installer',
            'apps':{item['slug']:item['name'] for item in details.get('user_app_list',[])},
            'tailscale':ours or any(e.get('kind')=='tailscale_prefs' for e in events),
            'domain':config.get('domain',{}).get('name',''),'provider':_provider_label(config),'removal':_provider_removal(config),'applications':applications,
            'left_behind':[module.LEFT_BEHIND for module in plugins.load('services') if module.ID in details.get('apps',[]) and hasattr(module,'LEFT_BEHIND')],
            'outside':_outside_alarm(config),'ways':_ways_removal(config),
            'group':any(e.get('kind')=='group_change' and e.get('status')=='applied' and not e.get('previously_member') for e in events)}


def _still_to_do(closing: dict, docker_removed: bool) -> None:
    """In the order it has to be done, each step with its command; what is only for somebody who does not come back is at the end."""
    address,domain=closing.get('address'),closing.get('domain')
    steps,after=[],[]
    if address:
        steps.append((f"If your router gives out {address} as DNS server, change that. Otherwise your whole network finds no websites.",[]))
    if docker_removed:
        steps.append(("Restart the server, its network still has rules of Docker:",["sudo reboot"]))
        # The address that melSanKel set goes with the restart, and the next step needs the server again.
        if address and closing.get('static'):
            after=["After that it uses its network settings from before the installation.",
                   f"If {address} does not answer, look for {closing.get('host') or 'the server'} in your router."]
    elif closing.get('group'):
        steps.append(("Log out and log in again, this session still belongs to the docker group.",[]))
    steps.append(("Delete the records of the installation:",[*closing.get('checkout',[]),"bash install.sh reset"]))
    if closing.get('device'):
        steps.append((f"Delete the device {closing['host']} in Tailscale Admin:",[TAILSCALE_ADMIN]))
    _heading('STILL TO DO')
    for number,(text,commands) in enumerate(steps,1):
        if number>1:blank_line()
        print(f"  {number}. {text}")
        if commands:
            blank_line();command_block(*commands,indent='       ')
        if after and commands==["sudo reboot"]:
            blank_line()
            for line in after:print('     '+line)
    if closing.get('backups'):
        blank_line();print("  To bring everything back from a backup, after these steps:")
        blank_line();command_block("bash install.sh restore")
    if closing.get('applications'):
        blank_line();print('  '+closing['applications'])
    rows=[]
    if closing.get('tailscale'):
        route='' if closing.get('device') or not address else f"the route {address}/32"
        entry=f"the Split DNS entry for {domain}" if domain else ''
        if route or entry:rows.append(('Tailscale','delete '+' and '.join(filter(None,(route,entry)))))
    if address and closing.get('reserved'):rows.append(('Router',f"remove the DHCP reservation for {address}"))
    rows+=closing.get('ways',[])
    if domain and closing['removal']:rows.append((closing['provider'],closing['removal']))
    if closing.get('outside'):rows.append(('Outside alarm','delete the check there, or it writes to you'))
    rows.append(('Phones','remove the topics in the ntfy app'+(', sign out of Tailscale' if closing.get('tailscale') else '')))
    if domain:rows.append(('Computers','restart them, they remember the old names for a while'))
    rows+=closing.get('left_behind',[])
    if closing.get('backups'):rows.append(('Backups','delete them yourself, they are never removed'))
    blank_line();print("  Only if you do not want melSanKel any more");columns(rows,indent='    ')


def _summary(result: dict) -> None:
    """First whether it is gone, then what was removed, what still needs a look and what only the owner can do."""
    results=result['results']
    closing=result.get(CLOSING) or {}
    exceptions=[item for item in results if _state(item).startswith(('FAILED','PRESERVED','MANUAL_REVIEW'))]
    stopped=result['status']=='INCOMPLETE'
    _heading('THE REMOVAL STOPPED' if stopped else 'melSanKel IS REMOVED')
    if exceptions:
        print('  This could not be removed, so nothing after it was touched:' if stopped else '  This is still there, please look at it:')
        why=lambda item: item.get('detail') or item.get('reason') or REASONS.get(_state(item),_state(item).lower().replace('_',' '))
        columns([('Packages',_subject(item)+': '+why(item)) if item.get('packages') else (_subject(item),why(item)) for item in exceptions],indent='    ')
        blank_line()
        commands=[item['command'] for item in exceptions if item.get('command')]
        if commands:
            print('  To remove the packages yourself:')
            blank_line();command_block(*commands)
            blank_line()
    if stopped:
        print('  When it is fixed, run it again. It goes on where it stopped:')
        blank_line();command_block(*closing.get('checkout',[]),'bash install.sh uninstall')
        return
    done=[item for item in results if item not in exceptions]
    services=[Path(item['compose']).name for item in done if item.get('compose')]
    apps=[item for item in done if item.get('app')]
    packages=[name for item in done if _state(item)=='REVERTED' for name in item.get('packages',[])]
    settings=sum(1 for item in done if item.get('path') and not item.get('app') and _state(item)=='REVERTED')
    rows=[('Services',_service_names(services,closing.get('names'))+', with all their data')] if services else []
    for states,text in ((('REMOVED_WITH_DATA',),', with all their data'),(('STOPPED','KEPT'),', only stopped, the folders are still there')):
        names=[(closing.get('apps') or {}).get(item['app'],item['app']) for item in apps if _state(item) in states]
        if names:rows.append((' ' if rows and rows[-1][0]=='Applications' else 'Applications',', '.join(names)+text))
    if _docker_removed(result):rows.append(('Docker','with all its containers, images and volumes'))
    if packages:rows.append(('Packages',', '.join(sorted(packages))))
    if settings:rows.append(('System',_count(settings,'file')+'. Added ones are deleted, changed ones have their old content back.'))
    if rows:
        print('  Removed');columns(rows,indent='    ')
    if closing.get('stays'):
        blank_line();print('  Stays');columns(closing['stays'],indent='    ')
    notes=[item['detail'] for item in apps if item.get('detail') and _state(item)!='KEPT']
    for text in notes:
        blank_line();_status('',text,'warning')
    _still_to_do(closing,_docker_removed(result))


def _confirm(details: dict, *, type_name=None, pick=None) -> None:
    """Typing the host name is the confirmation (17.1). Enter or a different text cancels."""
    if not sys.stdin.isatty():
        raise RuntimeError("Removal requires an interactive terminal.")
    host=details["host_name"]
    pick=pick or (lambda: choose_number(yes_no=True))
    type_name=type_name or (lambda: ask(f"type the host name {host} to remove everything (Enter cancels)",optional=True))
    blank_line()
    if type_name()!=host:
        raise RuntimeError("Cancelled, nothing was changed.")
    if details.get("dns_stops"):
        blank_line();print("  Pi-hole stops. Does your router still give out this server as DNS server?")
        blank_line();print("  [1] No, go on\n  [2] Yes, cancel\n")
        if pick()!='1':
            raise RuntimeError("Cancelled, nothing was changed.")
    docker=details.get("docker",{})
    if docker.get("ours") and docker.get("foreign"):
        blank_line();print("  "+uninstall_docker.foreign_text(docker["objects"]))
        blank_line();print("  [1] Delete them too\n  [2] Cancel\n")
        if pick()!='1':
            raise RuntimeError("Cancelled, nothing was changed.")


def _record_full_uninstall_if_complete(storage: dict, results: list[dict],
                                       storage_available: bool = True) -> bool:
    events=journal._events()
    mountpoint=Path(storage["mountpoint"]) if storage.get("mountpoint") else None
    recorded_paths=[Path(e['path']) for e in events
                    if e.get('kind') in ('managed_dir','managed_dir_sealed')
                    or e.get('kind')=='root_created' and not journal.only_user_data(Path(e['path']))]
    for path in recorded_paths:
        if not storage_available and mountpoint and (path==mountpoint or mountpoint in path.parents):
            continue
        if path.exists() or path.is_symlink():
            return False
    if not storage_available:
        journal.record_full_uninstall(storage.get('uuid',''),"unavailable")
        return True
    if storage.get('managed_fstab') is True:
        mountpoint=storage.get('mountpoint','')
        completed=any(item.get('path')==mountpoint and item.get('status') in
                      ('UNMOUNTED','PRESERVED_MOUNT_CONFIGURED') for item in results)
        if not completed:
            return False
    journal.record_full_uninstall(storage.get('uuid',''),"removed")
    return True


def _unit_names(events: list[dict]) -> list[str]:
    """The timers this installation created (an existing unit is protected by the journal's hash checks)."""
    created=[]
    for name in ('cert-check','backup','watch'):  # cert-check: installations from before `mlsk watch` checked the certificate
        timer=f'/etc/systemd/system/melsankel-{name}.timer'
        records=[e for e in events if e.get('kind')=='file_before' and e.get('path')==timer]
        if records and records[0].get('existed') is False:
            created.append(name)
    return created


TELEGRAM_UNIT = 'melsankel-telegram.service'


def _telegram_created(events: list[dict]) -> bool:
    """The Telegram bot (a service, not a timer) was made by this installation."""
    records = [e for e in events if e.get('kind') == 'file_before' and e.get('path') == '/etc/systemd/system/' + TELEGRAM_UNIT]
    return bool(records) and records[0].get('existed') is False


BOOT_UNIT = 'melsankel-boot.service'


def _boot_created(events: list[dict]) -> bool:
    """The start-order unit (7.5) was made by this installation."""
    records = [e for e in events if e.get('kind') == 'file_before' and e.get('path') == '/etc/systemd/system/' + BOOT_UNIT]
    return bool(records) and records[0].get('existed') is False


def _log_file() -> Path:
    """Where a detached removal writes: the clone, which stays, else /var/tmp."""
    checkout=os.environ.get("MLSK_ROOT")
    folder=Path(checkout) if checkout and Path(checkout).is_dir() else Path('/var/tmp')
    return folder/'uninstall.log'


def _follow(pid: int, log: Path) -> int:
    """Show what the detached removal writes, until it ends. Losing this terminal does not matter to it."""
    with log.open(encoding='utf-8',errors='replace') as stream:
        while True:
            try:
                ended,state=os.waitpid(pid,os.WNOHANG)
                sys.stdout.write(stream.read())
                sys.stdout.flush()
                if ended:
                    return os.waitstatus_to_exitcode(state)
                time.sleep(0.3)
            except KeyboardInterrupt:
                print("\n  The removal goes on in the background. Its result: "+str(log))
                return 130


def detach(config: dict) -> None:
    """Go on in a session of its own, so that the end of this connection does not stop the removal halfway.

    Called after every question was answered. The parent shows the log and never returns from here.
    """
    log=_log_file()
    print("  The connection ends when Tailscale is removed. The removal goes on by itself; its result: "+str(log))
    print("  Afterwards connect directly, from the same network:")
    command_block(f"ssh {config['system']['username']}@{config['network']['host_ip']}",where="computer")
    log.unlink(missing_ok=True)
    fd=os.open(log,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    owner=log.parent.stat()
    if os.environ.get("MLSK_ROOT"):
        os.fchown(fd,owner.st_uid,owner.st_gid)
    sys.stdout.flush();sys.stderr.flush()
    pid=os.fork()
    if pid:
        os.close(fd)
        code=_follow(pid,log)
        sys.stdout.flush()
        os._exit(code if 0<=code<256 else 1)
    os.setsid()
    signal.signal(signal.SIGHUP,signal.SIG_IGN)
    nothing=os.open(os.devnull,os.O_RDONLY)
    os.dup2(nothing,0);os.dup2(fd,1);os.dup2(fd,2)
    os.close(nothing);os.close(fd)


def remove(json_output: bool = False, over_tailscale: bool = False) -> dict:
    if os.geteuid()!=0:
        raise PermissionError("Use sudo mlsk uninstall.")
    config=load(allow_stale=True)
    storage_available,storage_error=_storage_availability(config)
    root=Path(config["paths"]["stacks_dir"]).resolve()
    details=describe(root,storage_available=storage_available,config=config)
    details["storage_error"]=storage_error
    refuse_unknown_folders(root,details)
    local=details.get('backup_path')
    if local and any(Path(p)==Path(local) or Path(p) in Path(local).parents for p in details['tracked_directories']):
        raise RuntimeError("The local backup folder "+local+" lies inside a folder that is removed. Move the backups elsewhere first. Nothing was changed.")
    if not json_output:
        _preview(details)
    _confirm(details)
    apps=details.get('user_app_list',[])
    delete=uninstall_apps.ask_data(apps,lambda:choose_number(yes_no=True),
        lambda name:ask(f"type {name} to delete its folder and data (Enter keeps it)",optional=True))
    closing=_closing(config,journal._events(),details,uninstall_apps.reuse_note(root,apps,delete))
    if over_tailscale:
        detach(config)
    result=_carry_out(config,root,details,storage_available,apps,delete,_Steps(not json_output,closing['names']))
    result[CLOSING]=closing
    return result


class _Steps:
    """One line for every part of the removal, with a clock while it lasts. With `--json` the report is the only output."""

    def __init__(self, shown: bool, names: dict | None = None):
        self.shown,self.names=shown,names or {}

    def title(self, text: str) -> None:
        if self.shown:
            blank_line();print(f"  {text} ...",flush=True)

    @contextlib.contextmanager
    def __call__(self, label: str):
        """Gives the list for the results of this part: a failure among them makes its line red."""
        found=[]
        if not self.shown:
            yield found
            return
        with Progress(label) as progress:
            yield found
            progress.done(not any(_state(item).startswith(('FAILED','MANUAL_REVIEW')) for item in found),label)


def _delete_folders(root: Path) -> list[dict]:
    """The folders of the services, with all their data."""
    results=[]
    owned=_owned_directories(root)
    for path in sorted(owned,key=lambda p:len(p.parts),reverse=True):
        if not path.exists():
            continue
        if path.is_symlink() or not path.is_dir():
            results.append({"path":str(path),"status":"PRESERVED_UNSAFE"})
            continue
        if path.name in ('_docker','_containerd'):
            service='docker' if path.name=='_docker' else 'containerd'
            active,_=_run(['systemctl','is-active','--quiet',service+'.service'])
            if active:
                results.append({'path':str(path),'status':'PRESERVED_DAEMON_ACTIVE'})
                continue
        # The top-level directory is journal-owned. Never follow any
        # symlinks on recursive removal; rmtree only unlinks symlinks.
        mounted = os.path.ismount(path)
        if not mounted:
            for walk_root, directories, _ in os.walk(path, followlinks=False):
                if os.path.ismount(walk_root):
                    mounted=True
                    break
                for dirname in directories:
                    if os.path.ismount(os.path.join(walk_root,dirname)):
                        mounted=True
                        break
                if mounted:
                    break
        if mounted:
            results.append({"path":str(path),"status":"PRESERVED_MOUNTPOINT"})
            continue
        shutil.rmtree(path)
        results.append({"path":str(path),"status":"REMOVED"})
    return results


def _carry_out(config: dict, root: Path, details: dict, storage_available: bool, apps: list, delete: set, step: _Steps) -> dict:
    """The removal after every question was answered."""
    storage=config.get('storage',{})
    events=journal._events()
    # Before anything is deleted: the texts name the domain provider, whose file goes too.
    manual=manual_actions(config,events,details)
    docker_ours=details["docker"]["ours"]
    results=[]
    if storage_available:
        projects=_project_list(root,_owned_directories(root))
    else:
        projects=[]
        results.append({"path":storage.get("mountpoint",""),"status":"PRESERVED_STORAGE_UNAVAILABLE",
                        "detail":"Managed application data cannot be inspected or deleted."})
    # Applications you added go first: stopping them needs NPM, Homepage and Uptime Kuma to be running.
    app_results=[{"path":str(root/item["app"]),**item} for item in uninstall_apps.remove_all(root,apps,delete)]
    results.extend(app_results)
    if any(item["status"]=="FAILED" for item in app_results):
        # Fail closed, like a core project: nothing else was touched yet, so the removal can be run again.
        return {"status":"INCOMPLETE","results":results}
    if projects:
        step.title('Removing the services')
    for path in reversed(projects):
        # Work only with journal-owned paths and never pass --remove-orphans.
        cmd=["docker","compose","-f",str(path/"compose.yaml"),
             "--project-directory",str(path),"--profile","*",
             "down","--timeout","60","--volumes"]
        with step(step.names.get(path.name,path.name)) as found:
            success,reason=_run(cmd)
            found.append({"compose":str(path),"status":"REMOVED" if success else "FAILED",
                          "detail":"" if success else reason})
        results.extend(found)
        if not success:
            # Fail closed: never delete project data if containers were not removed.
            return {"status":"INCOMPLETE", "results":results}
    results.extend(uninstall_docker.remove_helpers(projects,_read))
    label_ok=False
    if details["managed_network"] and shutil.which("docker"):
        label_ok,label=_run(["docker","network","inspect","mlsk_lab","--format",
                             '{{index .Labels "io.melsankel.managed"}}'])
        label_ok = label_ok and label.strip()=="true"
    if label_ok:
        success,reason=_run(["docker","network","rm","mlsk_lab"])
        results.append({"network":"mlsk_lab","status":"REMOVED" if success else "PRESERVED",
                        "detail":"" if success else reason})
        if not success and storage_available:
            return {"status":"INCOMPLETE","results":results}
    # Stop only timers that our install created.
    step.title('Removing the rest')
    created_units=_unit_names(events)
    telegram_created=_telegram_created(events)
    with step('Checks, backup schedule and Telegram bot' if telegram_created else 'Checks and backup schedule'):
        for name in created_units:
            _run(['systemctl','disable','--now',f'melsankel-{name}.timer'])
            _run(['systemctl','stop',f'melsankel-{name}.service'])
        if telegram_created:
            _run(['systemctl','disable','--now',TELEGRAM_UNIT])
        if _boot_created(events):
            _run(['systemctl','disable','--now',BOOT_UNIT])
        # The temporary timers that close new accounts and the admin page of Vaultwarden are no files of ours; they may still be waiting.
        for name in VAULT_TIMERS:_run(['systemctl','stop',name+'.timer'])
    with step('System files') as found:
        found.extend(_bitwarden_logout(config))
        found.extend(journal.restore_files())
        found.extend(ssh_access.undo())
        _run(["systemctl","daemon-reload"])
        for name in created_units:
            # A unit that failed once stays listed as "not-found failed" after its file is gone.
            _run(['systemctl','reset-failed',f'melsankel-{name}.service',f'melsankel-{name}.timer'])
        for name in VAULT_TIMERS:_run(['systemctl','reset-failed',name+'.service',name+'.timer'])
        if telegram_created:
            _run(['systemctl','reset-failed',TELEGRAM_UNIT])
        if _boot_created(events):
            _run(['systemctl','reset-failed',BOOT_UNIT])
        found.extend(_remove_bitwarden_data(config))
    results.extend(found)
    results.extend(undo_host(allow_foreign=docker_ours,step=step))
    if storage_available:
        with step('Data of the services') as found:
            found.extend(_delete_elsewhere(root,_owned_directories(root)))
            found.extend(_delete_folders(root))
        results.extend(found)
    if storage_available and root.is_dir() and not root.is_symlink():
        roots=[e for e in journal._events() if e.get("kind")=="root_created" and e.get("path")==str(root)]
        if roots:
            if journal.same_folder(root,roots[-1]):
                try:
                    root.rmdir()  # Never remove an external file or remaining user data.
                    results.append({"path":str(root),"status":"REMOVED_EMPTY_ROOT"})
                except OSError:
                    kept={item["slug"] for item in apps if item["slug"] not in delete}
                    others=sorted(p.name for p in root.iterdir() if p.name not in kept)
                    # Only the applications the owner chose to keep: that is the result he asked for, not something to review.
                    results.append({"path":str(root),"status":"PRESERVED_NOT_EMPTY","detail":"It still holds: "+", ".join(others)}
                                   if others else {"path":str(root),"status":"KEPT","detail":"the applications you kept"})
    if storage_available and storage.get('managed_fstab') is True:
        from host_storage import mount_info
        mountpoint=storage.get('mountpoint','')
        info=mount_info(mountpoint)
        if info.get('target')==mountpoint and info.get('uuid')==storage.get('uuid'):
            fstab=FSTAB_PATH
            entries=fstab.read_text().splitlines() if fstab.is_file() else []
            still_configured=any(len((fields:=line.split('#',1)[0].split()))>=2
                                 and fields[1]==mountpoint for line in entries)
            if still_configured:
                results.append({'path':mountpoint,'status':'PRESERVED_MOUNT_CONFIGURED'})
            else:
                success,reason=_run(['umount',mountpoint])
                results.append({'path':mountpoint,'status':'UNMOUNTED' if success else 'FAILED_UNMOUNT',
                                'detail':'' if success else reason})
        elif info:
            results.append({'path':mountpoint,'status':'PRESERVED_MOUNT_CHANGED'})
    _record_full_uninstall_if_complete(storage,results,storage_available)
    reuse=uninstall_apps.reuse_note(root,apps,delete)
    if reuse:
        results.append({"status":"MANUAL_ACTION_REQUIRED","detail":reuse})
    for text in manual:
        results.append({"status":"MANUAL_ACTION_REQUIRED","detail":text})
    open_items=[r for r in results if str(r.get("status","")).startswith(("FAILED","PRESERVED","MANUAL_REVIEW"))]
    if not open_items and (report:=changes_report.remove(config)):
        results.append({"path":str(report),"status":"REMOVED"})
    # Journal persists until all remaining manual actions are explicitly reviewed.
    return {"status":"INCOMPLETE_MANUAL_REVIEW" if open_items else "COMPLETE","results":results}


def run_cli(dry_run: bool = False, json_output: bool = False, over_tailscale: bool = False) -> int:
    if over_tailscale:
        os.environ[OVER_TAILSCALE]='1'
    try:
        if os.geteuid()!=0:
            raise PermissionError("To review recorded changes, use sudo mlsk uninstall --dry-run.")
        config=load(allow_stale=True)
        storage_available,_storage_error=_storage_availability(config)
        root=Path(config["paths"]["stacks_dir"]).resolve()
        reached=session_kind()
        # An unknown path only matters when Tailscale would be removed: then every package would stay behind.
        if not dry_run and (reached=='tailscale' or (reached=='unknown' and 'tailscale' in managed_packages(journal._events()))):
            # Removing Tailscale would cut this very session, so it is not started at all.
            address=config['network']['host_ip']
            if reached=='tailscale':
                print(f"  This connection runs through Tailscale, it comes from {session_address()}. The removal also deletes Tailscale and "
                      "would end it. Nothing was changed.")
                blank_line()
                print(f"  Turn Tailscale off on your computer and connect again. While it is on, your computer uses it for {address} too. "
                      "Exit in its menu can leave the connection on, this command ends it:")
            else:
                print("  It is not clear whether this session runs through Tailscale. The removal also removes Tailscale "
                      "and could end it. Nothing was changed.")
                blank_line()
                print("  Run the removal again on the server itself, or connect to it directly:")
            blank_line()
            command_block(*(["tailscale down"] if reached=='tailscale' else []),f"ssh {config['system']['username']}@{address}")
            blank_line();print("  Then run on the server:")
            blank_line();command_block(*_checkout(config),"bash install.sh uninstall")
            blank_line();print("  Or accept that this connection ends. The removal then goes on by itself:")
            blank_line();command_block(*_checkout(config),"bash install.sh uninstall --over-tailscale")
            return 1
        if dry_run:
            result=describe(root,storage_available=storage_available,config=config)
            if not json_output:refuse_unknown_folders(root,result)
        else:
            result=remove(json_output=json_output,over_tailscale=over_tailscale)
        if json_output:
            for name in (CLOSING,PULLED_IN):result.pop(name,None)
            result.get('docker',{}).get('objects',{}).pop(uninstall_docker.NAMES,None)
            sys.stdout.write(json.dumps(result,indent=2,ensure_ascii=False)+'\n')
        elif dry_run:
            _preview(result)
            blank_line();print("  Every single change:")
            blank_line();command_block("bash install.sh uninstall --dry-run --json")
        else:
            _summary(result)
        return 0 if dry_run or result["status"]=="COMPLETE" else 1
    except (OSError,RuntimeError,ValueError,PermissionError) as e:
        _error(str(e))
        if getattr(e,'commands',None):
            blank_line(file=sys.stderr);command_block(*e.commands,file=sys.stderr)
        return 1


def main() -> int:
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run",action="store_true")
    parser.add_argument("--json",action="store_true",help="Print the full machine-readable report")
    parser.add_argument("--over-tailscale",action="store_true",help="Remove although this session runs through Tailscale and will end")
    args=parser.parse_args()
    return run_cli(dry_run=args.dry_run,json_output=args.json,over_tailscale=args.over_tailscale)


if __name__=="__main__":
    sys.exit(main())
