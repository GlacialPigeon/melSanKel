#!/usr/bin/env python3
"""melSanKel first-run host detection and local configuration.

This phase is intentionally non-destructive. Do not start Docker/Tailscale from
this module. The legacy installer is blocked until consumers use this config.
"""
from __future__ import annotations

import argparse
import ipaddress
import json
import os
import platform
import pwd
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path
import answers
import access
import channels
import config_home
import extras
import os_support
import packages
import plugins
from interaction import Paused, ask, choice as choose_number, choices as chosen_numbers, confirm, paused
from terminal_format import blank_line, color as _color, columns, command_block, error as _error, heading as _format_heading, status as _status
from terminal_format import output as print

APP = "melSanKel"
DEFAULT_STACKS = "/opt/stacks"
EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
# The format of config.toml and of the setup checkpoint. A new version reads only its own installations (18.2).
FORMAT_VERSION = 4
_NOTIFIERS = plugins.load("notifiers")
# One choice per channel, and "both" for all of them (the channels are the files of src/notifiers/).
NOTIFICATION_LABELS = tuple(m.LABEL for m in _NOTIFIERS) + (" and ".join(m.LABEL for m in _NOTIFIERS),)
NOTIFICATION_VALUES = tuple(m.ID for m in _NOTIFIERS) + (channels.ALL,)
NOTIFICATION_NOTES = tuple(m.NOTE for m in _NOTIFIERS) + ("",)  # the notes of the single channels say it all
NOTIFICATION_RECOMMENDED = len(NOTIFICATION_VALUES)  # the last choice: a message still arrives when Tailscale is off
NOTIFICATION_QUESTION = "Where do you want to receive alerts and other messages?"
STABLE_IP_CHOICES = ("router", "installer")
# Which images the services use (chosen once, at the installation): the tested versions, or the newest ones.
IMAGE_LABELS = ("Verified versions", "Latest versions")
IMAGE_VALUES = ("verified", "latest")
IMAGE_RECOMMENDED = 1
IMAGE_QUESTION = ("Which versions of the services do you want to install?\n"
                  "You cannot change this choice later. Updates are never installed without you.")
IMAGE_NOTES = ("The versions melSanKel was tested with.",
               "The newest versions today. They were not tested together.")


class StaleFormat(RuntimeError):
    """The saved installation was made by another version of melSanKel."""


ADMIN = "mlsk-admin"  # the main account of every service: not a person, and not the first name that somebody tries (B35)


def admin_email(domain: str) -> str:
    """The main account where a service wants an address, and the contact for Let's Encrypt. It is not a mailbox."""
    return f"{ADMIN}@{domain}"


def _cmd(*args: str) -> str:
    try:
        result = subprocess.run(args, capture_output=True, text=True, check=False, timeout=8)
        return result.stdout.strip() if result.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _os_info() -> dict[str, str]:
    data: dict[str, str] = {}
    path = Path("/etc/os-release")
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                data[k] = v.strip().strip('"').strip("'")
    return {"id": data.get("ID", ""), "version": data.get("VERSION_ID", "")}


def _network() -> dict[str, str]:
    """Use the unambiguous primary IPv4 default route; never guess a static IP."""
    try:
        routes = json.loads(_cmd("ip", "-j", "-4", "route", "show", "default") or "[]")
    except json.JSONDecodeError:
        routes = []
    routes = [r for r in routes if r.get("dst") == "default" and r.get("dev")]
    if not routes:
        return {"interface": "", "host_ip": "", "gateway": ""}
    routes.sort(key=lambda r: int(r.get("metric", 0)))
    if len(routes) > 1 and int(routes[0].get("metric", 0)) == int(routes[1].get("metric", 0)):
        return {"interface": "", "host_ip": "", "gateway": ""}
    route = routes[0]
    iface = route["dev"]
    ip = route.get("prefsrc") or route.get("src") or ""
    if not ip:
        try:
            interfaces = json.loads(_cmd("ip", "-j", "-4", "addr", "show", "dev", iface) or "[]")
        except json.JSONDecodeError:
            interfaces = []
        addresses = [
            a.get("local", "") for nic in interfaces for a in nic.get("addr_info", [])
            if a.get("family") == "inet" and a.get("scope") == "global"
        ]
        if len(addresses) == 1:
            ip = addresses[0]
    return {"interface": iface, "host_ip": ip, "gateway": route.get("gateway", "")}


def _interface_ipv4(interface: str) -> str:
    if not interface or not re.fullmatch(r"[A-Za-z0-9_.:@-]+", interface):
        return ""
    try:
        interfaces = json.loads(_cmd("ip", "-j", "-4", "addr", "show", "dev", interface) or "[]")
    except json.JSONDecodeError:
        return ""
    addresses = [a.get("local", "") for nic in interfaces for a in nic.get("addr_info", [])
                 if a.get("family")=="inet" and a.get("scope")=="global"]
    return addresses[0] if len(addresses)==1 else ""


def _interfaces() -> list[str]:
    try:
        nics=json.loads(_cmd("ip", "-j", "link", "show") or "[]")
    except json.JSONDecodeError:
        return []
    return sorted(n["ifname"] for n in nics if n.get("ifname") and n["ifname"]!="lo")


def detect() -> dict:
    if os.geteuid() == 0:
        raise RuntimeError("Run as a regular SSH user, without sudo.")
    user = pwd.getpwuid(os.getuid())
    tz = ""
    zone = Path("/etc/timezone")
    if zone.exists():
        tz = zone.read_text(encoding="utf-8").strip()
    if not tz:
        tz = _cmd("timedatectl", "show", "--property=Timezone", "--value")
    info = _os_info()
    support = os_support.current()
    network = _network()
    model = os_support.model()
    groups = set(os.getgroups())
    return {
        "system": {
            "username": user.pw_name,
            "uid": user.pw_uid,
            "gid": user.pw_gid,
            "hostname": socket.gethostname(),
            "timezone": tz or "Etc/UTC",
            "architecture": platform.machine(),
            "os_id": info["id"],
            "os_version": info["version"],
            "os_family": support["family"],
            "os_codename": support["codename"],
            "os_support": support["status"],
        },
        "support": support,
        "network": network,
        "diagnostics": {
            "model": model,
            "docker_installed": bool(shutil.which("docker")),
            "docker_accessible": bool(_cmd("docker", "info", "--format", "{{.ServerVersion}}")),
            "docker_group_active": _group_id("docker") in groups,
            "sudo_installed": bool(shutil.which("sudo")),
            "sudo_cached": _sudo_cached(),
        },
    }


def _sudo_cached() -> bool:
    if not shutil.which("sudo"):
        return False
    try:
        return subprocess.run(["sudo", "-n", "-v"], stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              timeout=5).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _group_id(name: str) -> int | None:
    import grp
    try:
        return grp.getgrnam(name).gr_gid
    except KeyError:
        return None


def config_path() -> Path:
    explicit = os.environ.get("MLSK_CONFIG", "").strip()
    if explicit:
        return Path(explicit).expanduser()
    # sudo must read the initiating user's private config, not /root/config.
    sudo_user = os.environ.get("SUDO_USER", "").strip()
    if os.geteuid() == 0 and sudo_user and sudo_user != "root":
        return Path(pwd.getpwnam(sudo_user).pw_dir) / ".config" / "melsankel" / "config.toml"
    installed=Path('/etc/melsankel-config-path')
    if os.geteuid()==0 and installed.is_file() and not installed.is_symlink():
        return Path(installed.read_text().strip())
    return Path.home() / ".config" / "melsankel" / "config.toml"


def _valid_ipv4(value: str) -> str:
    try:
        parsed = ipaddress.IPv4Address(value)
    except ipaddress.AddressValueError as exc:
        raise ValueError("Enter a valid IPv4 address.") from exc
    if parsed.is_unspecified or parsed.is_loopback or parsed.is_multicast:
        raise ValueError("This IPv4 address is not suitable for the server.")
    return str(parsed)


def validate(config: dict) -> None:
    s, n, d, p = (config[key] for key in ("system", "network", "domain", "paths"))
    if not s["username"] or s["username"] == "root":
        raise ValueError("Invalid username.")
    if type(s["uid"]) is not int or type(s["gid"]) is not int or s["uid"] < 1 or s["gid"] < 1:
        raise ValueError("UID and GID must be integers.")
    if s['architecture'] not in ('aarch64','arm64','x86_64','amd64'):
        raise ValueError('Supported architectures are ARM64 and AMD64.')
    if s.get("os_family") not in ("debian", "ubuntu") or not re.fullmatch(r"[a-z][a-z0-9-]*", s.get("os_codename", "")):
        raise ValueError("The system is not Debian or Ubuntu based.")
    if s.get("os_support") not in ("supported", "derivative", "untested"):
        raise ValueError("The system is not supported.")
    if config.get("images", {}).get("mode") not in IMAGE_VALUES:
        raise ValueError("Choose verified or latest versions of the services.")
    if config.get("tls", {}).get("mode", "production") not in ("production", "staging"):
        raise ValueError("The certificate mode is production or staging.")
    _valid_ipv4(n["host_ip"])
    if n["gateway"]:
        _valid_ipv4(n["gateway"])
    domain = d["name"]
    try:
        provider = provider_of(config)
    except plugins.PluginError as error:
        raise ValueError(str(error)) from None
    if not provider.domain_ok(domain):
        raise ValueError(provider.domain_error())
    if type(d.get("in_use", False)) is not bool or d.get("in_use") and not getattr(provider, "CAN_BE_IN_USE", False):
        raise ValueError("This domain can only be used for this server.")
    if n.get("stable_ip") not in STABLE_IP_CHOICES:
        raise ValueError("Choose how the server keeps its address: router reservation or static address.")
    if n.get("move_to"):
        _valid_ipv4(n["move_to"])
        if n["stable_ip"] != "installer":
            raise ValueError("Only an address that is set on this server can be changed.")
    if type(n.get("reserve", False)) is not bool:
        raise ValueError("Invalid setting of the router reservation.")
    stacks=Path(p['stacks_dir'])
    if not stacks.is_absolute() or '..' in stacks.parts or not re.fullmatch(r'/[A-Za-z0-9_./-]+',str(stacks)):
        raise ValueError('Invalid data folder.')
    storage=config.get('storage',{})
    if str(stacks)!=DEFAULT_STACKS and str(stacks)!=storage.get('mountpoint','').rstrip('/')+'/melSanKel':
        raise ValueError('The data folder must be on the selected mounted disk.')
    if storage:
        mount=storage.get('mountpoint','')
        if not mount.startswith(('/mnt/','/media/')) or '..' in Path(mount).parts:
            raise ValueError('Invalid external storage mount point.')
        if storage.get('fstype')=='pending':
            action=storage.get('prepare_action')
            device_id=Path(storage.get('format_device','')).name
            valid_id=('-part' in device_id if action in ('format','mount')
                      else '-part' not in device_id if action=='partition-format' else False)
            if (action not in ('format','mount','partition-format')
                    or not str(storage.get('format_device','')).startswith('/dev/disk/by-id/')
                    or not valid_id
                    or not str(storage.get('expected_device','')).startswith('/dev/')
                    or type(storage.get('expected_size')) is not int
                    or storage['expected_size']<1
                    or not storage.get('expected_fstype')):
                raise ValueError('Invalid external disk preparation plan.')
        elif storage.get('fstype')!='ext4' or not storage.get('uuid'):
            raise ValueError('Invalid external storage configuration.')
    if config.get("notifications", {}).get("channel", "ntfy") not in NOTIFICATION_VALUES:
        raise ValueError("Unknown notification channel.")
    if not access.valid(access.saved(config)):
        raise ValueError("Unknown way to reach the services from outside.")
    if extras.problem(config):
        raise ValueError(extras.problem(config))


def _heading(title: str) -> None:
    _format_heading(title)


def _field(label: str, value: str) -> None:
    if label == 'Check':
        print(f'  {label}:')
        command_block(value)
        return
    if label in ('File', 'Data folder', 'Storage'):
        value = _color(value, 'cyan')
    print(f"  {label:<14} {value}")


def _require_clean_host() -> None:
    """The first check of the setup, before any question: no other container runtime and no package that conflicts with Docker CE (3.1)."""
    import host_checks
    problem = host_checks.early_check()
    if problem:
        message, advice, commands = problem
        error = RuntimeError(message + " " + advice)
        error.commands = commands
        raise error


def _require_supported_system(support: dict) -> None:
    """Stop before any change when the system is not supported; say what was found (T28).

    A Debian or Ubuntu release that is not on the list works only after the owner confirms it (11.3).
    """
    if support["status"] == "unsupported":
        raise RuntimeError(os_support.refusal(support))
    if support["status"] == "untested":
        _status("  !", os_support.untested_warning(support), "warning")
        confirm("Continue on this system?", "I understand, continue on this system")


def _ask(label: str, detected: str = "", validator=None, key=None) -> str:
    converted = {}

    def check(value):
        if validator is None:
            return None
        try:
            converted['value'] = validator(value)
        except ValueError as exc:
            return str(exc)
        return None

    value = ask(label, default=detected or None, check=check, key=key)
    return converted.get('value', value) if validator else value


def _boot_id() -> str:
    return Path('/proc/sys/kernel/random/boot_id').read_text().strip()


def _write_storage_state(path: Path, payload: dict) -> None:
    if path.parent.is_symlink() or path.is_symlink() or path.parent.resolve()!=path.parent:
        raise RuntimeError('Unsafe storage setup state path.')
    config_home.make_folder(path.parent)
    fd,name=tempfile.mkstemp(prefix='.storage-reboot-',dir=path.parent)
    try:
        with os.fdopen(fd,'w',encoding='utf-8') as stream:
            json.dump(payload,stream);stream.write('\n');stream.flush();os.fsync(stream.fileno())
        os.chmod(name,0o600)
        os.replace(name,path)
    finally:
        if os.path.exists(name):os.unlink(name)


def _save_storage_reboot_state(path: Path, storage: dict) -> None:
    payload={'mountpoint':storage['mountpoint'],'uuid':storage['uuid'],
             'managed_fstab':bool(storage.get('managed_fstab')),'boot_id':_boot_id(),'verified':False}
    _write_storage_state(path,payload)


def _reboot_block(title: str, lead: str, username: str, ssh_ip: str) -> None:
    """The one block after a disk change: reboot, reconnect, one command (T17)."""
    install_dir = Path(__file__).resolve().parents[1]
    _heading(title)
    print(f'  {lead}')
    print('  On the server, run:')
    command_block('sudo reboot')
    print('\n  After the server is back, on your computer, run:')
    command_block(f'ssh {username}@{ssh_ip or "<server-ip>"}', f'cd {install_dir}', 'bash install.sh continue')


def _external_storage_before_settings(model: str, target: Path, ssh_ip: str = '', select_only=False):
    """Prepare a selected disk before asking for service settings; require a reboot check."""
    from host_storage import SetupPaused, choose as choose_storage, mount_info, persistent_mount
    if select_only:
        try:return choose_storage(model)
        except SetupPaused:return None
    state_path=target.parent/'storage-reboot.json'
    if state_path.is_symlink() or state_path.parent.is_symlink() or state_path.parent.resolve()!=state_path.parent:
        raise RuntimeError('Invalid storage setup state. Remove the unexpected symbolic link, then run bash install.sh.')
    if state_path.exists():
        if not state_path.is_file():
            raise RuntimeError('Invalid storage setup state. Manual review required.')
        if state_path.stat().st_uid!=os.getuid():
            raise RuntimeError('Storage setup state has unexpected ownership. Manual review required.')
        state=json.loads(state_path.read_text())
        current_boot=_boot_id()
        if state.get('boot_id')==current_boot and not state.get('verified'):
            _reboot_block('EXTERNAL DISK · REBOOT REQUIRED',
                          'The partition is formatted and /etc/fstab is configured. Reboot to verify that it mounts automatically.',
                          pwd.getpwuid(os.getuid()).pw_name, ssh_ip)
            return None
        mountpoint=state.get('mountpoint','')
        if not state.get('verified'):
            info=mount_info(mountpoint)
            if (info.get('target')!=mountpoint or info.get('uuid')!=state.get('uuid')
                    or info.get('fstype')!='ext4' or 'rw' not in info.get('options','').split(',')
                    or not persistent_mount(info)):
                raise RuntimeError(
                    f'The selected disk is not mounted at {mountpoint}. '
                    f'Check its /etc/fstab entry and fix the mount, then run '
                    'bash install.sh continue. No installation settings have been saved.'
                )
            state['verified']=True;state['boot_id']=current_boot
            _write_storage_state(state_path,state)
            _status('  ✓','External disk mounted automatically after reboot and passed verification.','success')
        return mountpoint.rstrip('/')+'/melSanKel',{
            'mountpoint':mountpoint,'uuid':state['uuid'],'fstype':'ext4',
            'managed_fstab':bool(state.get('managed_fstab'))}

    try:
        stacks_dir,storage=choose_storage(model)
    except SetupPaused:
        return None
    if storage.get('fstype')!='pending':
        if storage:
            _save_storage_reboot_state(state_path,storage)
            _reboot_block('EXTERNAL DISK · REBOOT REQUIRED',
                          'The selected disk is configured in /etc/fstab. Reboot to verify its automatic mount before you enter settings.',
                          pwd.getpwuid(os.getuid()).pw_name, ssh_ip)
            return None
        return stacks_dir,storage
    plan=json.dumps(storage,separators=(',',':'))
    if not shutil.which('sudo'):
        raise RuntimeError('sudo is required to prepare the external disk. Install sudo, then run bash install.sh again.')
    _heading('ADMINISTRATOR AUTHENTICATION')
    print('    Enter the password of your account at the sudo prompt.')
    print('    It is needed to prepare the selected disk and configure its automatic mount in /etc/fstab.\n')
    if subprocess.run(['sudo','-v'],check=False).returncode:
        raise RuntimeError('Administrator authentication is required to prepare the disk. Run bash install.sh again.')
    helper=Path(__file__).resolve().with_name('prepare_storage.py')
    result=subprocess.run(['sudo',sys.executable,str(helper),'--early-plan',plan,
                           '--state-file',str(state_path)],check=False)
    if result.returncode:
        raise RuntimeError('External disk preparation failed. No installer settings have been saved.')
    _reboot_block('EXTERNAL DISK · REBOOT REQUIRED','Disk preparation is complete. A reboot is required to continue.',
                  pwd.getpwuid(os.getuid()).pw_name, ssh_ip)
    return None


def ensure_tools(required, target):
    """Only bootstrap dependencies, with a receipt for the normal ownership journal."""
    missing=sorted({package for tool,package in required.items() if not shutil.which(tool)})
    if not missing:return
    if not shutil.which('sudo'):
        raise RuntimeError('Administrator access is required to install bootstrap tools: '+', '.join(missing))
    config_home.make_folder(target.parent)
    receipt=target.parent/'bootstrap-packages.json'
    records=json.loads(receipt.read_text()) if receipt.exists() else {}
    for package in missing:
        records.setdefault(package,{'previous':packages.is_installed(package),'applied':False})
    _write_storage_state(receipt,records)
    print('\n  Installing the tools for the setup: '+', '.join(missing)+' ...',flush=True)
    log=target.parent/'bootstrap-details.log'
    # No spinner here: sudo may ask for the password in the middle of it.
    with log.open('a') as stream:
        log.chmod(0o600)
        try:
            subprocess.run(['sudo',*packages.UPDATE],check=True,stdout=stream,stderr=stream)
            # The state before and after is written to the journal, so the removal takes back what apt pulled in (U2, R16).
            recorder=['sudo',sys.executable,str(Path(__file__).resolve().with_name('change_journal.py'))]
            subprocess.run([*recorder,'apt-before'],check=True,stdout=stream,stderr=stream)
            subprocess.run(['sudo',*packages.install(*missing)],check=True,stdout=stream,stderr=stream)
            subprocess.run([*recorder,'apt-after'],check=True,stdout=stream,stderr=stream)
        except subprocess.CalledProcessError:
            raise RuntimeError('Required setup tools could not be installed. Details: '+str(log)) from None
    _status('','Installed the tools for the setup','success')
    for package in missing:records[package]['applied']=True
    _write_storage_state(receipt,records)


class _InitialSetupProgress:
    """Persist only completed, non-secret initial choices for this host identity."""
    KEYS={'storage','interface','host_ip','gateway','domain','domain_in_use','provider','access','stable_ip','move_to','reserve','channel','images','extras'}

    def __init__(self,target,system):
        self.path=target.parent/'setup-progress.json'
        self.identity={key:system[key] for key in ('username','uid','gid','hostname','architecture','os_id','os_version','os_codename')}
        self.values={}
        if self.path.is_symlink() or self.path.parent.is_symlink() or self.path.parent.resolve()!=self.path.parent:
            raise RuntimeError('Unsafe initial setup checkpoint path.')
        if self.path.exists():
            if not self.path.is_file() or self.path.stat().st_uid!=os.getuid() or self.path.stat().st_mode & 0o077:
                raise RuntimeError('Initial setup checkpoint is not private or belongs to another user.')
            state=json.loads(self.path.read_text())
            if state.get('version')!=FORMAT_VERSION:
                self.path.unlink()  # a checkpoint of another version is not read (18.2); the questions are asked again
            else:
                if state.get('identity')!=self.identity:
                    raise RuntimeError('Initial setup checkpoint belongs to a different host identity.')
                self.values=state['answers']
                if not isinstance(self.values,dict) or set(self.values)-self.KEYS:raise RuntimeError('Invalid initial setup checkpoint.')

    def remember(self,key,ask):
        if key not in self.KEYS:raise ValueError('Unsupported initial setup checkpoint field.')
        if key in self.values:return self.values[key]
        value=ask()
        if value is not None:
            self.values[key]=value
            _write_storage_state(self.path,{'version':FORMAT_VERSION,'identity':self.identity,'answers':self.values})
        return value

    def menu(self,key,labels,question=None,notes=(),values=None,recommended=0):
        """A numbered choice. `values` are the words of the options for prepared answers (answers.py)."""
        if key not in self.values and values:
            prepared=answers.pick(key,values)
            if prepared is not None:
                _field((question or key).split('\n')[0],labels[int(prepared)-1]+' (from the prepared answers)')
                answers.record(key,values[int(prepared)-1])
                return self.remember(key,lambda:prepared)
        if key in self.values:
            value=self.values[key]
            if value not in {str(i) for i in range(1,len(labels)+1)}:raise RuntimeError('Invalid saved setup choice.')
            _field('Saved choice',labels[int(value)-1])
            return value
        return self.remember(key,lambda:self._typed(key,values,_menu(labels,question,notes,recommended)))

    @staticmethod
    def _typed(key,values,number):
        if values:answers.record(key,values[int(number)-1])
        return number

    def answer(self,key,label,default='',validator=None):
        if key in self.values:
            value=self.values[key]
            try:
                if validator:value=validator(value)
            except ValueError:self.values.pop(key)
            else:
                _field(label.strip(),value)
                return value
        return self.remember(key,lambda:_ask(label,default,validator=validator,key=key))

    def clear(self):
        self.path.unlink(missing_ok=True);self.values={}


def _memory_and_disk_notes() -> None:
    """Memory below 2 GiB is a warning, below 1 GiB stops the setup (17.4)."""
    import host_checks
    level, message = host_checks.memory_verdict(host_checks.memory_total(), host_checks.dynamic_memory())
    if level == "block":
        raise RuntimeError(message)
    if level == "warning":
        _status("  !", message, "warning")


def _server_address_choice(progress, interface: str, host_ip: str, *, other_address: bool = True) -> str:
    """How the server keeps its address (11.1). Returns 'router' or 'installer'. A restore needs the address of the
    backup, so there no other one is offered."""
    from static_ip import detect_system
    system = detect_system(interface)
    place = "Step 4" if other_address else "Part 3"  # a restore has parts of its own (scripts/restore.sh)
    _heading("SERVER ADDRESS")
    changes = f"  The server needs an address that never changes. Its address is now {host_ip or 'unknown'}.\n"
    if not system:
        print(changes)
        wireless = Path("/sys/class/net", interface, "wireless").exists()
        print(f"  {'Over Wi-Fi' if wireless else 'On this system'} melSanKel cannot set it, so it has to be reserved in your router. {place} shows what to enter.\n")
        if progress:
            progress.remember("stable_ip", lambda: "1")
        return "router"
    if other_address and not answers.has("stable_ip") and not (progress and "stable_ip" in progress.values):
        import dhcp_probe
        if dhcp_probe.present(interface) is False:  # there is no router that could reserve it, so that is not asked
            print("  No device in your network gives out addresses (DHCP), so melSanKel sets the address on this server.\n")
            answers.record("stable_ip", "installer")
            if progress:
                progress.remember("stable_ip", lambda: "2")
            return "installer"
    labels = ("Reserve it in the router", "Set it on this server")
    notes = (f"You do this yourself in the router. {place} shows what to enter.",
             "melSanKel does this. You can keep the current address or enter another one." if other_address else
             f"melSanKel does this in {place.lower()}. If the connection is lost, the change undoes itself.")
    # Over Wi-Fi the router sees the computer that runs the virtual machine, never the machine itself, so a reservation has no
    # effect. The machine cannot find that out: from the inside its network always looks like a cable.
    import host_checks
    virtual = host_checks.virtual_machine()
    if virtual:
        notes = (notes[0] + "\nIt does not work if the computer that runs this virtual machine uses Wi-Fi.", notes[1])
    recommended = 2 if virtual else 0
    print(changes)
    question = "How do you want to keep it?"
    selected = progress.menu("stable_ip", labels, question, notes, values=STABLE_IP_CHOICES, recommended=recommended) if progress else _menu(labels, question, notes, recommended)
    return STABLE_IP_CHOICES[int(selected) - 1]


def _other_address(progress, network: dict) -> None:
    """The address the owner wants for the server goes to `move_to`; the move itself is made by server_address.py."""
    from server_address import ask_address
    network.pop("move_to", None)
    network.pop("reserve", None)
    if network["stable_ip"] != "installer":
        return
    # A file that says who keeps the address, but not which one, means the current address.
    if answers.has("stable_ip") and not answers.has("static_ip"):
        return
    if progress and "move_to" in progress.values:
        wanted, reserve = progress.values["move_to"], progress.values.get("reserve")
        _field("Server address", wanted or network["host_ip"])
    else:
        wanted, reserve = ask_address(network)
        if progress:
            progress.remember("reserve", lambda: reserve)
            progress.remember("move_to", lambda: wanted)
    if wanted and wanted != network["host_ip"]:
        network["move_to"] = wanted
    if reserve is not None:
        network["reserve"] = reserve


def prepare_list(config: dict) -> list[str]:
    """What the owner must have at hand, from the chosen options (T14). How it is used is explained in the step that needs it."""
    provider = provider_of(config)
    accounts = [*([provider.LABEL] if hasattr(provider, "TOKEN_LABEL") else []), *(way.ACCOUNT for way in access.chosen(config) if hasattr(way, "ACCOUNT"))]
    items = [f"Your {' and '.join(accounts)} account" + ("s" if len(accounts) > 1 else "")] if accounts else []
    if config["network"].get("stable_ip") == "router" or config["network"].get("reserve") or hasattr(provider, "ONLY_PIHOLE"):
        items.append("Access to the settings of your router")
    items += [notifier.PREPARE for notifier in channels.chosen(config.get("notifications", {}).get("channel", "ntfy")) if hasattr(notifier, "PREPARE")]
    items.append("A safe place for two secrets: your Vaultwarden master password and the recovery key of the backups")
    ready = " or ".join(m.PREPARE for m in plugins.load("backup_targets"))
    items.append(f"{ready[:1].upper()}{ready[1:]}, if you want backups on another device")
    return items


def _summary_warnings(config: dict) -> list[str]:
    """The memory and disk warnings, repeated where the owner confirms (16.2, 17.4)."""
    import host_checks
    warnings = []
    if config.get("tls", {}).get("mode") == "staging":
        warnings.append("Test certificate (Let's Encrypt staging): browsers will not trust it. Use it for tests only.")
    level, message = host_checks.memory_verdict(host_checks.memory_total(), host_checks.dynamic_memory())
    message = extras.memory_note(extras.chosen(config), host_checks.memory_total(), host_checks.dynamic_memory()) or (message if level == "warning" else "")
    if message:
        warnings.append(message)
    storage = config.get("storage") or {}
    try:
        if storage.get("fstype") == "pending":
            kind, size = "", int(storage.get("expected_size", 0))
        else:
            from host_storage import describe
            info = describe(storage.get("mountpoint") or "/")
            kind, size = info.get("kind", ""), int(info.get("size") or 0)
    except Exception:
        kind, size = "", 0
    warnings += host_checks.disk_warnings(kind, size)
    try:
        data = shutil.disk_usage(Path(storage.get("mountpoint") or "/"))
        warnings += host_checks.space_warnings(shutil.disk_usage("/").free,
                                               None if storage.get("fstype") == "pending" else data.free,
                                               int(storage["expected_size"]) if storage.get("fstype") == "pending" else None)
    except (OSError, KeyError, ValueError):
        pass
    interface = config.get("network", {}).get("interface", "")
    if interface:
        public = host_checks.server_ipv6(interface)
        if public:
            warnings.append(host_checks.ipv6_warning(public))
    return warnings


def _access_text(config: dict) -> str:
    return " and ".join(way.LABEL for way in access.chosen(config)) or "not now"


def _address_text(network: dict) -> str:
    return (network.get("move_to") or network["host_ip"]) + (", reserved in the router" if network.get("stable_ip") == "router" else ", set on this server")


def _summary(config: dict) -> None:
    """The choices in the order of the questions. The login of Nginx Proxy Manager is not here: it goes to Vaultwarden."""
    _heading("SUMMARY")
    _field("Domain", config["domain"]["name"] + (", also used for something else" if config["domain"].get("in_use") else ""))
    _field("From outside", _access_text(config))
    _field("Server address", _address_text(config["network"]))
    _field("Notifications", NOTIFICATION_LABELS[NOTIFICATION_VALUES.index(config["notifications"]["channel"])])
    _field("Extras", _extras_text(config))
    for module in extras.modules():
        if module.ID in extras.chosen(config) and hasattr(module, "OPTION"):
            _field(module.LABEL, module.OPTION["summary"](extras.saved(config)[module.OPTION["key"]]))
    _field("Versions", IMAGE_LABELS[IMAGE_VALUES.index(config["images"]["mode"])])
    _field("Data folder", config["paths"]["stacks_dir"])
    storage = config.get("storage")
    if storage:
        _field("Storage", storage["mountpoint"])
        if storage.get("fstype") == "pending" and storage.get("prepare_action") == "format":
            _field("Disk setup", f"Format {storage['expected_device']} as ext4 after confirmation")
        elif storage.get("fstype") == "pending" and storage.get("prepare_action") == "partition-format":
            _field("Disk setup", f"Create one ext4 partition on {storage['expected_device']} after confirmation")
    for warning in _summary_warnings(config):
        _status("  !", warning, "warning")
    _heading("HAVE READY")
    print("  The installation takes 30 to 60 minutes. Most of it runs by itself, and every step shows you what to do.")
    print("  You will need:\n")
    for item in prepare_list(config):
        print(f"    - {item}")


def _setup_once(path: Path | None = None, fresh: bool = False) -> dict:
    target = path or config_path()
    if target.exists():
        existing = load(target)
        _heading("melSanKel - CONFIGURATION")
        _field("Domain", existing["domain"]["name"])
        _field("File", str(target))
        _field("Check", "bash install.sh check")
        return existing
    if not sys.stdin.isatty() and answers.store() is None:
        raise RuntimeError("First run requires an interactive SSH terminal (or prepared answers: bash install.sh --answers FILE).")
    found = detect()
    system, network = found["system"], found["network"]
    _require_supported_system(found["support"])
    _require_clean_host()
    ensure_tools({'ip':'iproute2'}, target)
    progress=_InitialSetupProgress(target,system)
    if fresh:progress.clear()
    if not network['interface']:
        network = _network()
    _heading("melSanKel - INITIAL SETUP")
    _heading("SYSTEM")
    _field("Hostname", system["hostname"])
    _field("Model", found['diagnostics']['model'] or 'Server')
    _field("OS", found["support"]["label"])
    _field("Architecture", 'linux/'+{'aarch64':'arm64','arm64':'arm64','x86_64':'amd64','amd64':'amd64'}.get(system['architecture'],system['architecture']))
    _field("User", system['username'])
    _field("Timezone", system["timezone"])
    _field('CPU',str(os.cpu_count() or 'unknown')+' logical cores')
    memory=next((line.split()[1] for line in Path('/proc/meminfo').read_text().splitlines() if line.startswith('MemTotal:')),None)
    if memory:_field('Memory',f'{int(memory)/1024**2:.1f} GiB')
    _memory_and_disk_notes()
    _field("Network", f"{network['interface'] or 'unknown'} · {network['host_ip'] or 'not detected'}")
    if 'storage' in progress.values:
        from host_storage import show_saved
        show_saved(*progress.values['storage'])
    selected_storage=progress.remember('storage',lambda:_external_storage_before_settings(found['diagnostics']['model'],target,network['host_ip'],select_only=True))
    if selected_storage is None:return None
    stacks_dir,storage=selected_storage
    if not network["interface"]:
        options=_interfaces()
        print("  Default network interface is ambiguous. Available interfaces:", ", ".join(options))
        network["interface"]=progress.answer('interface',"  Network interface",
            validator=lambda v: v if v in options else (_ for _ in ()).throw(ValueError("Select an existing interface.")))
        network["host_ip"]=_interface_ipv4(network["interface"])
    network["host_ip"] = (_valid_ipv4(network["host_ip"]) if network["host_ip"] else
                          progress.answer('host_ip',"  Server IPv4", validator=_valid_ipv4))
    if not network["gateway"]:
        network["gateway"]=progress.answer('gateway',"  Default gateway IPv4", validator=_valid_ipv4)
    _heading("SETTINGS")
    provider = _choose_provider(progress)
    if "domain" not in progress.values:  # after a pause the answer is there already, and only it is shown
        _domain_is_ready(provider)
        for line in provider.domain_help():
            print(line)
        # The name is part of every address, of the certificate and of the passkeys in Vaultwarden.
        print("  Choose a name you want to keep. You cannot change it after the installation.\n")
    while True:
        domain = progress.answer('domain',provider.domain_prompt(),validator=_domain_checker(provider))
        in_use = _in_use_choice(progress, provider)
        if not in_use or _names_are_free(domain):
            break
        for key in ('domain', 'domain_in_use'):
            progress.values.pop(key, None)
    outside = _access_choice(progress, provider)
    network["stable_ip"] = _server_address_choice(progress, network["interface"], network["host_ip"])
    _other_address(progress, network)
    _heading("NOTIFICATIONS")
    choice=progress.menu('channel',NOTIFICATION_LABELS,
        NOTIFICATION_QUESTION, NOTIFICATION_NOTES, values=NOTIFICATION_VALUES, recommended=NOTIFICATION_RECOMMENDED)
    channel=NOTIFICATION_VALUES[int(choice)-1]
    if "extras" in progress.values:
        _heading("EXTRAS")
        _field("Saved choice", _extras_text({"extras": progress.values["extras"]}))
    chosen_extras = progress.remember("extras", _extras_choice)
    _heading("SERVICE VERSIONS")
    images=progress.menu('images',IMAGE_LABELS,IMAGE_QUESTION,IMAGE_NOTES,values=IMAGE_VALUES,recommended=IMAGE_RECOMMENDED)
    tls = answers.lookup('tls') or 'production'
    answers.record('tls', tls)
    config = {"meta": {"format_version": FORMAT_VERSION}, "system": system, "network": network,
              "domain": {"name": domain, "provider": provider.ID, **({"in_use": True} if in_use else {})},
              "tls": {"mode": tls},
              "paths": {"stacks_dir": stacks_dir},
              "access": {"outside": outside},
              "extras": chosen_extras,
              "notifications": {"channel": channel},
              "images": {"mode": IMAGE_VALUES[int(images)-1]}}
    if storage:config['storage']=storage
    validate(config)
    _summary(config)
    save(target, config)
    progress.clear()
    state_path=target.parent/'storage-reboot.json'
    if state_path.is_file() and not state_path.is_symlink():state_path.unlink()
    blank_line()
    _status("✓", "Settings saved in " + _color(str(target), "cyan"), "success")
    return config


def setup(path: Path | None = None) -> dict | None:
    from host_storage import SetupRestart
    fresh = False
    while True:
        try:
            return _setup_once(path, fresh)
        except Paused:
            paused(configured=False)
            return None
        except SetupRestart:
            print('\n  Returning to initial setup.\n')
            fresh = True


def ready() -> int:
    """After the settings are saved and before anything is changed (R9). 0 start, 4 change settings, 3 pause."""
    prepared = answers.lookup("start")
    if prepared is not None:
        print("\n  Start installation with these settings? " + prepared + " (from the prepared answers)")
        answers.record("start", prepared)
        return 0 if prepared == "yes" else 3
    print("\n  Start installation with these settings?\n")
    print("  [1] Start installation")
    print("  [2] Change settings")
    print("  [3] Pause installation\n")
    try:
        selected = choose_number(("1", "2", "3"))
    except (EOFError, KeyboardInterrupt):
        return 3
    return {"1": 0, "2": 4, "3": 3}[selected]


def installation_started() -> bool:
    """True once any installation step has been completed (the markers are written by the steps)."""
    marks = Path("/var/lib/melsankel-status")
    try:
        return marks.is_dir() and any(marks.iterdir())
    except PermissionError:
        return True


def answers_are_closed(mlsk: Path = Path("/usr/local/bin/mlsk")) -> None:
    """What can still be changed after the first change of the server, and what needs a new installation."""
    print("  Your setup answers can be changed only before the installation starts.")
    if mlsk.exists():
        print("  You can still change:")
        blank_line()
        columns([(_color("mlsk backup configure", "cyan"), "Where and when backups are made"),
                 (_color("mlsk config show", "cyan"), "Limits of the checks, DNS servers"),
                 (_color("mlsk telegram setup", "cyan"), "Connect Telegram")], indent="    ")
        blank_line()
    print("  The domain, the data folder and the server address need a new installation:")
    blank_line()
    command_block("bash install.sh help remove")


def reconfigure(path: Path | None = None) -> int:
    """Change one saved answer before the first change of the server (R9).

    0 back to the menu, 3 pause, 5 the saved answers are removed and install.sh starts the setup again."""
    target = path or config_path()
    if installation_started():
        answers_are_closed()
        return 1
    config = load(target)
    _heading("CHANGE SETTINGS")
    print("  What do you want to change?\n")
    current_images = IMAGE_LABELS[IMAGE_VALUES.index(config["images"]["mode"])]
    provider = provider_of(config)
    labels = (f"Domain: {config['domain']['name']}",
              f"From outside: {_access_text(config)}",
              f"Server address: {_address_text(config['network'])}",
              f"Notifications: {NOTIFICATION_LABELS[NOTIFICATION_VALUES.index(config.get('notifications',{}).get('channel','ntfy'))]}",
              f"Extras: {_extras_text(config)}",
              f"Versions: {current_images}",
              "Answer all questions again",
              "Nothing, go back")
    for number, label in enumerate(labels, 1):
        print(f"  [{number}] {label}")
    print()
    try:
        selected = choose_number([str(n) for n in range(1, len(labels) + 1)])
    except (EOFError, KeyboardInterrupt):
        return 3
    if selected == "1":
        config["domain"]["name"] = _ask(provider.domain_prompt(), config["domain"]["name"], validator=_domain_checker(provider))
        config["domain"].pop("in_use", None)
        if _in_use_choice(None, provider):
            config["domain"]["in_use"] = True
            if not _names_are_free(config["domain"]["name"]):
                return 0
    elif selected == "2":
        config["access"] = {"outside": _access_choice(None, provider)}
    elif selected == "3":
        config["network"]["stable_ip"] = _server_address_choice(
            None, config["network"]["interface"], config["network"]["host_ip"])
        _other_address(None, config["network"])
    elif selected == "4":
        choice = _menu(NOTIFICATION_LABELS, NOTIFICATION_QUESTION, NOTIFICATION_NOTES, NOTIFICATION_RECOMMENDED)
        config.setdefault("notifications", {})["channel"] = NOTIFICATION_VALUES[int(choice) - 1]
    elif selected == "5":
        config["extras"] = _extras_choice()
    elif selected == "6":
        choice = _menu(IMAGE_LABELS, IMAGE_QUESTION, IMAGE_NOTES, IMAGE_RECOMMENDED)
        config["images"] = {"mode": IMAGE_VALUES[int(choice) - 1]}
    elif selected == "7":
        target.unlink()
        return 5
    else:
        return 0
    validate(config)
    save(target, config, replace=True)
    _summary(config)
    blank_line()
    _status("✓", "Settings saved in " + _color(str(target), "cyan"), "success")
    return 0


def provider_of(config: dict):
    """The domain provider plugin named in the configuration."""
    return plugins.get("providers", config.get("domain", {}).get("provider", ""))


def _choose_provider(progress):
    """The only provider is used without asking. With several, the person chooses."""
    providers = plugins.load("providers")
    if len(providers) == 1:
        return providers[0]
    labels = [p.LABEL for p in providers]
    choice = progress.menu("provider", labels, "Which service holds your domain name?",
                           [getattr(p, "NOTE", "") for p in providers], values=[p.ID for p in providers])
    return providers[int(choice) - 1]


ACCESS_QUESTION = ("How do you want to reach your services from outside?\n"
                   "At home or in the office they work without this. No router ports are opened.")
ACCESS_LATER = "Only in this network. You can add it later with: mlsk access"


def _domain_is_ready(provider) -> None:
    """Somebody who never used this provider gets the way to the domain first (finding 13). Nothing is stored: after a pause it is asked again."""
    if not hasattr(provider, "domain_steps") or answers.lookup("domain") is not None:
        return
    blank_line()
    if _menu(["Yes", "Not yet, show me how"], provider.DOMAIN_READY) == "1":
        blank_line()
        return
    blank_line()
    for line in provider.domain_steps():
        print(line)
    print("\n  You can leave now with Ctrl+C. Your answers are saved. Go on later with:\n")
    command_block("bash install.sh continue")
    blank_line()
    _menu([provider.DOMAIN_DONE])
    blank_line()


IN_USE_QUESTION = "Is this domain already used for a website or for mail?"
IN_USE_LABELS = ("No, it is only for this server", "Yes")
IN_USE_NOTES = ("", "melSanKel adds only the names of its services and leaves everything else as it is.")


def _in_use_choice(progress, provider) -> bool:
    """Whether the website or the mail of a company has this domain too (src/shared_domain.py)."""
    if not getattr(provider, "CAN_BE_IN_USE", False):
        return False
    blank_line()
    if progress:
        return progress.menu("domain_in_use", IN_USE_LABELS, IN_USE_QUESTION, IN_USE_NOTES, values=["no", "yes"], recommended=1) == "2"
    return _menu(IN_USE_LABELS, IN_USE_QUESTION, IN_USE_NOTES, 1) == "2"


def _names_are_free(domain: str) -> bool:
    """A look at the internet before anything is changed. False: the person enters another domain."""
    import shared_domain
    services = [module for module in plugins.load("services") if hasattr(module, "HOMEPAGE") or hasattr(module, "HOSTNAME")]
    taken = shared_domain.in_the_way(domain, [f"{getattr(module, 'HOSTNAME', module.ID)}.{domain}" for module in services])
    if not taken:
        return True
    blank_line()
    _status("  !", "These names exist in the domain already: " + ", ".join(taken), "warning")
    print("  melSanKel needs them. If they are not from an earlier melSanKel, use another domain.\n")
    return _menu(["Continue, melSanKel looks again in step 5 and changes nothing of somebody else", "Enter another domain"]) == "1"


def _access_choice(progress, provider) -> str:
    """Whether and how the services can be reached from outside. Only what works with this domain is offered."""
    _heading("ACCESS FROM OUTSIDE")
    ways = access.offered(provider.ID)
    values = [way.ID for way in ways] + [access.NONE]
    labels, notes = [way.LABEL for way in ways] + ["Not now"], [way.NOTE for way in ways] + [ACCESS_LATER]
    choice = progress.menu("access", labels, ACCESS_QUESTION, notes, values=values) if progress else _menu(labels, ACCESS_QUESTION, notes)
    return values[int(choice) - 1]


def _extras_text(config: dict) -> str:
    return ", ".join(module.LABEL for module in extras.modules() if module.ID in extras.chosen(config)) or "none"


def _extras_choice() -> dict:
    """The optional services, and the one question that some of them have."""
    import host_checks
    _heading("EXTRAS")
    offered = extras.offered()
    prepared = answers.lookup("extras")
    if prepared is not None:
        names = extras.listed(prepared)
        _field("Extras", ", ".join(module.LABEL for module in offered if module.ID in names) or "none")
    else:
        print("  Do you want any extras? You can enter more numbers, for example 1 2.")
        print("  You can add them later with: mlsk extra")
        blank_line()
        for number, (label, note) in enumerate([*((module.LABEL, module.EXTRA) for module in offered), ("No extras", "")], 1):
            print(f"  [{number}] {label}")
            for line in note.splitlines():
                print("      " + line)
        blank_line()
        last = str(len(offered) + 1)
        picked = chosen_numbers([str(number) for number in range(1, len(offered) + 2)], alone=(last,))
        names = [offered[int(number) - 1].ID for number in picked if number != last]
    answers.record("extras", ",".join(names) or extras.NONE)
    note = extras.memory_note(names, host_checks.memory_total(), host_checks.dynamic_memory())
    if note:
        blank_line()
        _status("  !", note, "warning")
    result = {"services": ",".join(names) or extras.NONE}
    for module in offered:
        if module.ID in names and hasattr(module, "OPTION"):
            key = module.OPTION["key"]
            value = answers.lookup(key)
            blank_line()
            if value is None:
                print("  " + module.LABEL.upper())  # `mlsk extra add` has a heading with the name already
            result.update({key: extras.option_value(module, value)} if value is not None else extras.ask_option(module))
            answers.record(key, result[key])
    return result


def _domain_checker(provider):
    def check(s: str) -> str:
        s = getattr(provider, "full_name", str)(s.lower().rstrip("."))
        if not provider.domain_ok(s):
            raise ValueError(f"Use a name such as {provider.DOMAIN_EXAMPLE}.")
        return s
    return check


def _menu(labels, question=None, notes=(), recommended=0):
    """A question, then one numbered line per option, each with its explanation below it (T16).

    `recommended` is the number of an option that is marked in the menu only, not where the choice is shown later.
    """
    if question:
        for line in question.split("\n"):
            print(f"  {line}")
        print()
    for n, label in enumerate(labels, 1):
        print(f"  [{n}] {label}" + (" (recommended)" if n == recommended else ""))
        if n <= len(notes) and notes[n - 1]:
            for line in notes[n - 1].split("\n"):
                print(f"      {line}")
    print()
    return choose_number([str(n) for n in range(1, len(labels) + 1)])


def save(path: Path, config: dict, *, replace: bool = False) -> None:
    validate(config)
    config = {**config, "meta": {"format_version": FORMAT_VERSION}}
    if path.is_symlink() or path.parent.is_symlink():
        raise ValueError("Configuration must not use symbolic links.")
    previous=path.stat() if path.exists() else None
    if previous and not replace:
        raise FileExistsError(f"Refusing to overwrite existing configuration: {path}")
    config_home.make_folder(path.parent)
    os.chmod(path.parent, 0o700)
    fd, tmp = tempfile.mkstemp(prefix=".config-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            for section in ("meta", "system", "network", "domain", "tls", "paths", "access", "extras", "notifications", "images", "storage"):
                if section not in config:
                    continue
                out.write(f"[{section}]\n")
                for key, value in config[section].items():
                    out.write(f"{key} = {json.dumps(value, ensure_ascii=False)}\n")
                out.write("\n")
            out.flush()
            os.fsync(out.fileno())
        os.chmod(tmp, 0o600)
        if previous:
            os.chown(tmp,previous.st_uid,previous.st_gid)
        if path.exists() and not replace:
            raise FileExistsError(f"Refusing to overwrite existing configuration: {path}")
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def load(path: Path | None = None, *, allow_stale: bool = False) -> dict:
    """The saved configuration. A configuration of another version is refused (18.2).

    `allow_stale` is for removal and diagnostics only: they must work on an installation of an older version.
    """
    target = path or config_path()
    if target.is_symlink() or target.parent.is_symlink():
        raise ValueError("Configuration must not be a symbolic link.")
    if not target.exists():
        raise FileNotFoundError(f"Configuration does not exist yet: {target}. Run first: bash install.sh")
    if target.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        raise ValueError("Configuration permissions must be 0600.")
    with target.open("rb") as file:
        cfg = tomllib.load(file)
    if cfg.get("meta", {}).get("format_version") != FORMAT_VERSION:
        if allow_stale:
            return cfg
        raise StaleFormat("This installation was made by another version of melSanKel and cannot be continued. "
                          "Remove it with bash install.sh uninstall, then install again. To read an old backup, "
                          "check out the version that made it.")
    validate(cfg)
    return cfg


def verify_host() -> dict:
    """Verify that saved identity and network still match the live host."""
    cfg = load()
    from host_storage import verify as verify_storage
    verify_storage(cfg)
    user = cfg["system"]
    actual_user = pwd.getpwnam(user["username"])
    if (actual_user.pw_uid, actual_user.pw_gid) != (user["uid"], user["gid"]):
        raise RuntimeError("User UID/GID changed. Installation stopped.")
    found_os = _os_info()
    if (found_os["id"], found_os["version"]) != (user["os_id"], user["os_version"]):
        raise RuntimeError("Operating system changed.")
    if os_support.current()["codename"] != user["os_codename"]:
        raise RuntimeError("Operating system release changed.")
    if platform.machine() != user["architecture"]:
        raise RuntimeError("Architecture changed.")
    net = _network()
    if not net["host_ip"]:
        net["host_ip"]=_interface_ipv4(cfg["network"]["interface"])
        net["interface"]=cfg["network"]["interface"] if net["host_ip"] else ""
    if not net["host_ip"] or net["host_ip"] != cfg["network"]["host_ip"]:
        old = cfg["network"]["host_ip"]
        raise RuntimeError((f"The address of this server is now {net['host_ip']}, but melSanKel was set up for {old}. "
                            if net["host_ip"] else f"This server has no address in the network, but melSanKel was set up for {old}. ")
                           + f"Give it {old} again, for example with a reservation in your router, restart it and run: bash install.sh continue")
    if net["interface"] != cfg["network"]["interface"]:
        raise RuntimeError("Active network interface changed.")
    if net["gateway"] and cfg["network"]["gateway"] and net["gateway"]!=cfg["network"]["gateway"]:
        raise RuntimeError("Default gateway changed.")
    return cfg


READABLE_FIELDS = {
    "system.username", "system.uid", "system.gid", "system.hostname", "system.architecture",
    "system.timezone", "network.host_ip", "network.gateway", "network.stable_ip", "network.move_to", "network.reserve", "notifications.channel",
    "network.interface", "domain.name", "domain.email", "domain.step_note", "domain.certificate_page", "paths.stacks_dir",
    "system.os_family", "system.os_codename", "images.mode", "access.outside", "extras.services"
}


def read_field(key: str) -> str:
    allowed = READABLE_FIELDS
    if key not in allowed:
        raise ValueError("Unknown configuration field.")
    config = load()
    if key == "domain.email":
        return admin_email(config["domain"]["name"])
    if key == "domain.step_note":
        import certificates
        provider = provider_of(config)
        return certificates.of(provider).step_note(provider)
    if key == "domain.certificate_page":  # only when a device has to install the certificate
        import certificates
        page = getattr(certificates.of(provider_of(config)), "PAGE", "")
        return page and f"http://{config['network']['host_ip']}{page}"
    section, name = key.split(".", 1)
    if key == "access.outside":
        return access.saved(config)
    if key == "extras.services":  # empty when none was chosen
        import extras
        return ",".join(extras.chosen(config))
    if key in ("network.move_to", "network.reserve"):  # not there, unless the settings needed them
        return str(config[section].get(name, ""))
    return str(config[section][name])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("detect", "setup", "resume-storage", "ready", "reconfigure", "check", "get", "verify"))
    parser.add_argument("field", nargs="?")
    args = parser.parse_args()
    if args.command in ("setup", "reconfigure", "check"):
        plugins.stop_if_broken()
    try:
        if args.command == "detect":
            sys.stdout.write(json.dumps(detect(),indent=2,ensure_ascii=False)+'\n')
        elif args.command == "setup":
            if setup() is None:
                return 0
        elif args.command == "resume-storage":
            if setup() is None:
                return 0
        elif args.command == "ready":
            return ready()
        elif args.command == "reconfigure":
            return reconfigure()
        elif args.command == "get":
            if not args.field:
                raise ValueError("Missing field name, e.g. system.username")
            sys.stdout.write(read_field(args.field)+'\n')
        elif args.command == "verify":
            verify_host()
            print("  Host matches saved configuration.")
        else:
            cfg = load()
            print(f"  Configuration valid: {config_path()} | domain: {cfg['domain']['name']}")
        return 0
    except KeyboardInterrupt:  # install.sh says that it is paused and how to go on: Ctrl+C reaches both, and once is enough
        return 130
    except EOFError:
        print("\n  Input ended. Installation has not started.", file=sys.stderr)
        return 1
    except (OSError, RuntimeError, ValueError, KeyError) as exc:  # StaleFormat is a RuntimeError
        _error(str(exc))
        if getattr(exc,'commands',None):command_block(*exc.commands,file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

