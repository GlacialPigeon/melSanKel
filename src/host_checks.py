#!/usr/bin/env python3
"""Checks of the host that run before anything is changed.

Used by the wizard (step 0: warnings in the summary) and by the preflight
(step 1: the checks that stop the installation). Every check is a function of
plain values, so the offline tests feed it fixtures instead of a real host.

    python3 host_checks.py preflight       # step 1 (needs sudo for the journal and ports)
    python3 host_checks.py memory           # one line, exit 1 below the minimum
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

GIB = 1024 ** 3
MEMORY_BLOCK = 1 * GIB
MEMORY_WARN = 2 * GIB
DISK_RECOMMENDED = 64 * 1000 ** 3  # "64 GB" of a disk is decimal, as sold and as lsblk reports it

# 16.1: what makes a host "not clean". Nothing here is ever removed by melSanKel.
RUNTIME_COMMANDS = ('docker', 'podman', 'nerdctl', 'buildah', 'ctr')
RUNTIME_PACKAGES = ('docker.io', 'docker-ce', 'docker-ce-cli', 'docker-compose', 'docker-compose-v2',
                    'docker-compose-plugin', 'podman', 'podman-docker', 'buildah', 'containerd',
                    'containerd.io', 'runc', 'moby-engine')
# Packages that cannot live next to Docker CE (D4). `podman` itself is allowed while it holds no containers, images or volumes.
CONFLICT_PACKAGES = ('podman-docker', 'moby-engine', 'docker.io')
RUNTIME_SNAPS = ('docker', 'microk8s', 'lxd')
RUNTIME_FOLDERS = ('/var/lib/docker', '/var/lib/containerd', '/var/lib/containers', '/etc/docker')
RUNTIME_PROCESSES = ('dockerd', 'containerd')
# What melSanKel's own Docker installation leaves behind (skipped when the journal proves it is ours).
OURS_COMMANDS = ('docker', 'ctr')  # `ctr` comes with containerd.io
OURS_PACKAGES = ('docker-ce', 'docker-ce-cli', 'containerd.io', 'docker-compose-plugin', 'docker-buildx-plugin')
OURS_FOLDERS = ('/var/lib/docker', '/var/lib/containerd', '/etc/docker')

# G1: the addresses the core services publish on the server address.
REQUIRED_PORTS = ((53, 'tcp', 'DNS'), (53, 'udp', 'DNS'), (80, 'tcp', 'HTTP'), (443, 'tcp', 'HTTPS'))


# --- memory (17.4) ------------------------------------------------------------

def memory_total(meminfo: str | None = None) -> int:
    """Total memory in bytes (MemTotal, not the free part); 0 when unknown."""
    text = meminfo if meminfo is not None else Path('/proc/meminfo').read_text()
    for line in text.splitlines():
        if line.startswith('MemTotal:'):
            return int(line.split()[1]) * 1024
    return 0


BALLOON_DRIVERS = ('/sys/bus/vmbus/drivers/hv_balloon', '/sys/module/hv_balloon')


def dynamic_memory(exists=os.path.exists) -> bool:
    """True on a Hyper-V virtual machine with Dynamic Memory: the guest sees only the memory it has now and gets more when it needs it."""
    return any(exists(path) for path in BALLOON_DRIVERS)


def memory_verdict(total: int, dynamic: bool = False) -> tuple[str, str]:
    """('ok'|'warning'|'block', message). Below 2 GiB works but is not recommended, below 1 GiB is blocked.

    With dynamic memory the number is what the machine has at this moment, so below 1 GiB is only a warning."""
    if not total:
        return 'ok', ''
    gib = total / GIB
    if total < MEMORY_BLOCK and dynamic:
        return 'warning', (f'This virtual machine has {gib:.1f} GiB of memory now, because its memory is dynamic. '
                           'The installation needs at least 1 GiB while it runs, and 2 GiB or more is recommended. '
                           'Set the startup memory of the machine to at least 2 GiB.')
    if total < MEMORY_BLOCK:
        return 'block', (f'This server has {gib:.1f} GiB of memory. The core services need at least 1 GiB, '
                         'and 2 GiB or more is recommended. Nothing was changed.')
    if total < MEMORY_WARN:
        return 'warning', (f'This server has {gib:.1f} GiB of memory. The installation works, '
                           'but at least 2 GiB is recommended.')
    return 'ok', ''


# --- disks (16.2) ---------------------------------------------------------------

def disk_warnings(kind: str, size: int) -> list[str]:
    """Warnings for the disk that holds Docker and the service data. None of them blocks."""
    warnings = []
    if kind == 'SD card':
        warnings.append('SD cards are not recommended for Docker data. Use an SSD or HDD if you can.')
    if size and size < DISK_RECOMMENDED:
        warnings.append('The disk is smaller than 64 GB. At least 64 GB is recommended.')
    return warnings


# --- free space: warnings, never a block (D1, 3.3) ---------------------------------------------------

SYSTEM_FREE_RECOMMENDED = 2 * GIB
DATA_FREE_RECOMMENDED = 8 * GIB
EXTERNAL_DISK_RECOMMENDED = 8 * GIB


def space_warnings(system_free: int, data_free: int | None = None, external_capacity: int | None = None) -> list[str]:
    """What is too small, with how much there is and how much is recommended. Empty when nothing is. Never blocks."""
    found = []
    if system_free < SYSTEM_FREE_RECOMMENDED:
        found.append(f'Only {system_free / GIB:.1f} GiB is free on the system disk. At least {SYSTEM_FREE_RECOMMENDED // GIB} GiB '
                     'is recommended for the packages. The installation may run out of space.')
    if external_capacity is not None and external_capacity < EXTERNAL_DISK_RECOMMENDED:
        found.append(f'The selected disk has a capacity of {external_capacity / GIB:.1f} GiB. At least '
                     f'{EXTERNAL_DISK_RECOMMENDED // GIB} GiB is recommended for the application data.')
    if data_free is not None and data_free < DATA_FREE_RECOMMENDED:
        found.append(f'Only {data_free / GIB:.1f} GiB is free for the application data. At least {DATA_FREE_RECOMMENDED // GIB} GiB '
                     'is recommended for the core services. The services may stop when the disk is full.')
    return found


# --- IPv6 (D6, 3.4) ---------------------------------------------------------------------------------

def ipv6_global(addresses: str) -> list[str]:
    """Public IPv6 addresses from `ip -6 -o addr show scope global`. Private (fc00::/7), temporary and deprecated ones are left out."""
    found = []
    for line in addresses.splitlines():
        fields = line.split()
        if 'inet6' not in fields:
            continue
        address = fields[fields.index('inet6') + 1].split('/')[0].lower()
        flags = set(fields)
        if address.startswith(('fc', 'fd', 'fe80')) or flags & {'temporary', 'deprecated', 'tentative'}:
            continue
        found.append(address)
    return found


def ipv6_warning(found: list[str]) -> str:
    return (f'This server has a public IPv6 address ({", ".join(found)}). melSanKel does not support IPv6: the services '
            'are set up for IPv4 only. Check that your router does not open IPv6 access to this server.')


def server_ipv6(interface: str) -> list[str]:
    try:
        result = subprocess.run(['ip', '-6', '-o', 'addr', 'show', 'dev', interface, 'scope', 'global'],
                                capture_output=True, text=True, check=False)
    except OSError:  # no `ip` (or not allowed to run it): there is nothing to warn about
        return []
    return ipv6_global(result.stdout) if result.returncode == 0 else []


# --- firewall (0.5, 3.9) --------------------------------------------------------------------------------

def firewall_warnings(ufw: str = '', nft: str = '') -> list[str]:
    """Warnings from `ufw status verbose` and `nft list ruleset`. melSanKel changes no firewall rule.

    Docker puts the ports it publishes in front of ufw, so a ufw that is on usually does not hide the services.
    The warning says what to open when a phone or a computer cannot reach them.
    """
    found = []
    allow = 'sudo ufw allow 53 && sudo ufw allow 80/tcp && sudo ufw allow 443/tcp'
    if re.search(r'^Status:\s*active', ufw, re.MULTILINE) and re.search(r'Default:\s*(deny|reject)\s*\(incoming\)', ufw):
        found.append('The firewall ufw is on and blocks incoming traffic by default. Docker opens the ports of the services '
                     'by itself, which usually bypasses ufw. If your phone or computer cannot reach the services, '
                     f'open ports 53, 80 and 443: {allow}')
    if re.search(r'hook input[^\n]*\n?[^}]*policy drop', nft) or re.search(r'hook input priority[^;]*;\s*policy drop', nft):
        found.append('An nftables firewall drops incoming traffic by default. Check that ports 53 (TCP and UDP), 80 and 443 '
                     'are allowed on the server address, or your devices cannot reach the services.')
    return found


def read_firewall() -> tuple[str, str]:
    """(ufw text, nft text) as far as this user may read them; empty when not installed or not allowed."""
    texts = []
    for command in (['ufw', 'status', 'verbose'], ['nft', 'list', 'ruleset']):
        if shutil.which(command[0]) is None:
            texts.append('')
            continue
        for prefix in ([], ['sudo', '-n']):
            result = subprocess.run([*prefix, *command], capture_output=True, text=True, check=False, stdin=subprocess.DEVNULL)
            if result.returncode == 0:
                texts.append(result.stdout)
                break
        else:
            texts.append('')
    return texts[0], texts[1]


# --- desktop editions: sleep and shutdown when idle (3.7) --------------------------------------------

SLEEP_TARGETS = ('sleep.target', 'suspend.target', 'hibernate.target', 'hybrid-sleep.target')
SLEEP_ADVICE = ('Turn that off: sudo systemctl mask ' + ' '.join(SLEEP_TARGETS)
                + '. Also set the power settings of the desktop to never suspend or shut down.')


def desktop_sleep_warning(run) -> str | None:
    """A warning when this is a desktop edition that may go to sleep or shut down when idle, otherwise None.

    `run(args)` returns (exit code, stdout). A server edition is never warned: it has no graphical default target, or
    (Ubuntu Server) it has that target but no login screen (`display-manager.service`). A desktop is safe when systemd
    masks all the sleep targets: then neither GNOME nor KDE can suspend it.
    """
    code, out = run(['systemctl', 'get-default'])
    if code != 0 or out.strip() != 'graphical.target':
        return None
    code, out = run(['systemctl', 'show', '--property=LoadState', '--value', 'display-manager.service'])
    if code != 0 or out.strip() in ('', 'not-found'):
        return None
    code, out = run(['systemctl', 'is-enabled', *SLEEP_TARGETS])
    states = out.split()
    if len(states) == len(SLEEP_TARGETS) and all(state == 'masked' for state in states):
        return None
    return 'This server has a desktop, and a desktop can go to sleep when nobody uses it. Then your services stop.'


def _run(args):
    try:
        result = subprocess.run(args, capture_output=True, text=True, check=False, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return 127, ''
    return result.returncode, result.stdout


# --- cgroup memory on a Raspberry Pi (R18, 17.2): src/kernel_memory.py turns it on ----

def cgroup_memory_available(controllers: str, proc_cgroups: str) -> bool:
    """True when the kernel can enforce memory limits (cgroup v2 controller, or an enabled v1 entry)."""
    if 'memory' in controllers.split():
        return True
    for line in proc_cgroups.splitlines():
        fields = line.split()
        if len(fields) >= 4 and fields[0] == 'memory':
            return fields[3] == '1'
    return False


def _read(path: str) -> str:
    try:
        return Path(path).read_text()
    except OSError:
        return ''


# --- a clean host (16.1) -----------------------------------------------------------

class Probe:
    """Reads the real host. The tests replace it with a fake that has the same methods."""

    def which(self, name: str) -> bool:
        return shutil.which(name) is not None

    def installed_packages(self, names) -> list[str]:
        try:
            result = subprocess.run(['dpkg-query', '-W', '-f=${db:Status-Status} ${Package}\n', *names],
                                    capture_output=True, text=True, check=False)
        except FileNotFoundError:
            return []  # not a Debian-family system: nothing of dpkg is installed
        found = []
        for line in result.stdout.splitlines():
            state, _, package = line.partition(' ')
            if state == 'installed' and package in names:
                found.append(package)
        return found

    def snaps(self) -> list[str]:
        if not shutil.which('snap'):
            return []
        try:
            result = subprocess.run(['snap', 'list'], capture_output=True, text=True, check=False)
        except FileNotFoundError:
            return []
        return [line.split()[0] for line in result.stdout.splitlines()[1:] if line.split()]

    def non_empty(self, path: str) -> bool:
        p = Path(path)
        try:
            return p.is_dir() and any(p.iterdir())
        except OSError:
            return True  # Unreadable means we cannot say it is empty.

    def process_running(self, name: str) -> bool:
        try:
            return subprocess.run(['pgrep', '-x', name], capture_output=True, check=False).returncode == 0
        except FileNotFoundError:
            return False

    def link_exists(self, name: str) -> bool:
        try:
            return subprocess.run(['ip', '-o', 'link', 'show', 'dev', name],
                                  capture_output=True, check=False).returncode == 0
        except FileNotFoundError:
            return Path('/sys/class/net', name).exists()  # `ip` is installed later, by the setup

    def podman_in_use(self) -> bool:
        """True when Podman holds containers, images or volumes of this user. When it cannot be asked, it counts as in use."""
        if shutil.which('podman') is None:
            return False
        for arguments in (['ps', '-aq'], ['images', '-q'], ['volume', 'ls', '-q']):
            try:
                result = subprocess.run(['podman', *arguments], capture_output=True, text=True, check=False, stdin=subprocess.DEVNULL)
            except FileNotFoundError:
                return False
            if result.returncode != 0 or result.stdout.strip():
                return True
        return False

    def k3s_present(self) -> bool:
        return shutil.which('k3s') is not None or Path('/etc/systemd/system/k3s.service').exists()


def find_container_runtime(probe: Probe | None = None, *, docker_is_ours: bool = False) -> list[tuple[str, str]]:
    """Everything that stops the installation, as (group, what) pairs; empty for a clean host.

    With `docker_is_ours` (the journal shows that melSanKel installed Docker in an
    interrupted run) the Docker commands, packages, folders and processes of that
    installation are not counted, but anything else still is.
    """
    probe = probe or Probe()
    found: list[tuple[str, str]] = []
    packages = [p for p in probe.installed_packages(RUNTIME_PACKAGES + CONFLICT_PACKAGES)
                if not (docker_is_ours and p in OURS_PACKAGES)]
    # Podman without containers, images and volumes does no harm (D4). Its helper `runc` and its data folder go with it.
    podman_unused = ('podman' in packages or probe.which('podman')) and not probe.podman_in_use()
    for name in RUNTIME_COMMANDS:
        if probe.which(name) and not (docker_is_ours and name in OURS_COMMANDS) and not (name == 'podman' and podman_unused):
            found.append(('command', name))
    for package in dict.fromkeys(packages):
        if package in CONFLICT_PACKAGES:
            found.append(('conflict', package))
        elif not (podman_unused and package in ('podman', 'runc')):
            found.append(('package', package))
    snaps = probe.snaps()
    found.extend(('snap', s) for s in RUNTIME_SNAPS if s in snaps)
    if probe.k3s_present():
        found.append(('other', 'k3s'))
    for folder in RUNTIME_FOLDERS:
        if probe.non_empty(folder) and not (docker_is_ours and folder in OURS_FOLDERS) and not (podman_unused and folder == '/var/lib/containers'):
            found.append(('folder', folder))
    if not docker_is_ours:
        found.extend(('process', p) for p in RUNTIME_PROCESSES if probe.process_running(p))
        if probe.link_exists('docker0'):
            found.append(('network', 'docker0'))
    return found


def clean_system_message(found: list[tuple[str, str]]):
    """(message, advice, commands) for a host that is not clean."""
    names = ', '.join(what for _, what in found)
    conflicts = [what for group, what in found if group == 'conflict']
    message = f'This server already has a container runtime or its data: {names}.'
    if conflicts and len(found) == len(conflicts):
        one = len(conflicts) == 1
        message = (f'The package{"" if one else "s"} {names} {"conflicts" if one else "conflict"} with Docker CE, '
                   'which melSanKel installs.')
    elif conflicts:
        message += f' The package{"" if len(conflicts) == 1 else "s"} {", ".join(conflicts)} also conflicts with Docker CE, which melSanKel installs.'
    advice = ('melSanKel needs a clean server. It installs and manages Docker itself and removes it completely '
              'when you uninstall it, so it cannot share the server with another container runtime. '
              'Nothing was changed. The best way is a fresh operating system (such as Debian, Ubuntu Server '
              'or Armbian), then run the installer again.')
    packages = [what for group, what in found if group in ('package', 'conflict')]
    commands = []
    if packages:
        commands.append('sudo apt-get purge ' + ' '.join(packages))
    commands.extend(f'sudo snap remove --purge {what}' for group, what in found if group == 'snap')
    if any(what == 'k3s' for _, what in found):
        commands.append('sudo /usr/local/bin/k3s-uninstall.sh')
    commands.extend(f'sudo rm -rf {what}' for group, what in found if group == 'folder')
    if commands:  # a program that was put there by hand has none
        advice += (' To remove what was found yourself, run the commands below. '
                   'They delete the containers, images and data in it, and that cannot be undone.')
    return message, advice, commands


def early_check(probe: Probe | None = None):
    """The clean-host check for the very start of the setup, before any question (3.1).

    None for a clean host, otherwise (message, advice, commands). Runs as the person, not as root, so a folder it cannot
    read counts as present; the preflight of step 1 repeats the check as root and knows Docker that melSanKel installed itself.
    """
    found = find_container_runtime(probe)
    return clean_system_message(found) if found else None


def docker_installed_by_us(events: list[dict]) -> bool:
    """The journal shows `docker-ce` was not on the server before melSanKel installed it."""
    first = {}
    applied = set()
    for event in events:
        if event.get('kind') != 'package_change':
            continue
        name = event.get('package')
        first.setdefault(name, event.get('previously_installed', True))
        if event.get('status') == 'applied':
            applied.add(name)
    return 'docker-ce' in applied and first.get('docker-ce') is False


# --- ports (G1) ----------------------------------------------------------------------

_USERS = re.compile(r'users:\(\("([^"]+)"')


def port_conflicts(host_ip: str, listening: str) -> list[dict]:
    """Listeners (output of `ss -lntupH`) on the server address, or on every address, for the needed ports."""
    wanted = {(port, proto): purpose for port, proto, purpose in REQUIRED_PORTS}
    anywhere = {host_ip, '0.0.0.0', '*', '[::]', '::'}
    found = []
    for line in listening.splitlines():
        fields = line.split()
        if len(fields) < 5:
            continue
        proto, local = fields[0], fields[4]
        address, _, port = local.rpartition(':')
        address = address.split('%')[0]
        if not port.isdigit() or (int(port), proto) not in wanted:
            continue
        if address not in anywhere:
            continue
        match = _USERS.search(line)
        found.append({'port': int(port), 'proto': proto, 'purpose': wanted[(int(port), proto)],
                      'address': address, 'process': match.group(1) if match else ''})
    return found


def port_message(host_ip: str, conflicts: list[dict]):
    """(message, advice, commands) naming each port and, where known, the program that holds it."""
    parts = []
    for item in conflicts:
        who = f' by {item["process"]}' if item['process'] else ''
        parts.append(f'{item["proto"].upper()} port {item["port"]} ({item["purpose"]}){who}')
    message = f'Ports that melSanKel needs on {host_ip} are already in use: ' + '; '.join(parts) + '.'
    advice = ('Pi-hole needs port 53 and Nginx Proxy Manager ports 80 and 443 on this address. melSanKel does not stop '
              'other programs. Stop or uninstall the program that holds them, or use a server that does not run it. '
              'Nothing was changed. To see what listens:')
    return message, advice, ['sudo ss -lntup']


def listening_ports() -> str:
    for command in (['sudo', '-n', 'ss', '-lntupH'], ['ss', '-lntupH']):
        result = subprocess.run(command, capture_output=True, text=True, check=False, stdin=subprocess.DEVNULL)
        if result.returncode == 0:
            return result.stdout
    return ''


# --- the preflight --------------------------------------------------------------------

def _model() -> str:
    path = Path('/proc/device-tree/model')
    return path.read_bytes().rstrip(b'\0').decode(errors='replace') if path.exists() else ''


def preflight(root: str, confirm=None) -> int:
    sys.path.insert(0, str(Path(root) / 'src'))
    from setup_config import load
    from terminal_format import command_block, output as print, status
    config = load()
    host_ip = config['network']['host_ip']
    stacks = Path(config['paths']['stacks_dir'])
    storage = config.get('storage', {})

    def stop(message, advice, commands):
        status('  ✗', message, 'error', file=sys.stderr)
        print('  ' + advice, file=sys.stderr)
        if commands:
            command_block(*commands, file=sys.stderr)
        return 1

    # Before anything else: a supported system and processor (R13, T28), nothing is changed on a refusal.
    import os_support
    system = os_support.current()
    if system['status'] == 'unsupported':
        return stop(os_support.refusal(system), 'Install on a supported system and run the installer again.', [])
    if system['status'] == 'untested':
        status('  !', os_support.untested_warning(system) + ' You confirmed it in the setup.', 'warning')
    else:
        status('  ✓', f"System: {system['found']}", 'success')

    # A clean server (16.1). The journal is root-only, so this check runs as root.
    from change_journal import _events
    found = find_container_runtime(docker_is_ours=docker_installed_by_us(_events()))
    if found:
        return stop(*clean_system_message(found))
    status('  ✓', 'No other Docker or containers on this server', 'success')

    conflicts = port_conflicts(host_ip, listening_ports())
    if conflicts:
        return stop(*port_message(host_ip, conflicts))
    status('  ✓', 'Ports 53, 80 and 443 are free', 'success')

    level, message = memory_verdict(memory_total(), dynamic_memory())
    if level == 'block':
        return stop(message, 'Use a server with more memory.', [])
    if level == 'warning':
        status('  !', message, 'warning')

    # Space is a warning with one confirmation, never a block (D1).
    system_free = shutil.disk_usage('/').free
    space = f'{system_free / GIB:.1f} GiB'
    data_free = capacity = None
    if storage.get('fstype') == 'pending':
        capacity = storage['expected_size']
        space += f' on the system disk, {capacity / GIB:.1f} GiB on the new data disk'
    else:
        target = stacks
        while not target.exists():
            target = target.parent
        data_free = shutil.disk_usage(target).free
        if os.stat(target).st_dev != os.stat('/').st_dev:
            space += f' on the system disk, {data_free / GIB:.1f} GiB on the data disk'
    low = space_warnings(system_free, data_free, capacity)
    if low:
        for line in low:
            status('  !', line, 'warning')
        import answers
        from interaction import Paused, confirm as ask_confirm, paused
        if answers.lookup('accept_low_space') == 'yes':
            print('  Continuing with little space (from the prepared answers).')
        else:
            try:
                (confirm or ask_confirm)('Continue although the space is below the recommended size?',
                                         'I understand, continue with little space')
            except Paused:
                paused()
                return 3
    else:
        status('  ✓', 'Free space: ' + space, 'success')

    interface = config.get('network', {}).get('interface', '')
    if interface:
        public = server_ipv6(interface)
        if public:
            status('  !', ipv6_warning(public), 'warning')
    for line in firewall_warnings(*read_firewall()):
        status('  !', line, 'warning')
    sleeping = desktop_sleep_warning(_run)
    if sleeping:
        status('  !', sleeping + ' ' + SLEEP_ADVICE, 'warning')
    return 0


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    action = argv[0] if argv else ''
    if action == 'preflight':
        return preflight(argv[1])
    if action == 'memory':
        level, message = memory_verdict(memory_total(), dynamic_memory())
        print('  ' + (message or 'Memory is sufficient.'))
        return 1 if level == 'block' else 0
    print('usage: host_checks.py preflight ROOT | memory', file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main())
