#!/usr/bin/env python3
"""Step 1 checks (branch 4): clean server, ports, memory and disks.

Offline: a fake Probe stands in for the host, no command is run and nothing is read from the system.
"""
import contextlib
import io
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
import host_checks as h


class FakeProbe:
    def __init__(self, commands=(), packages=(), snaps=(), folders=(), processes=(), links=(), k3s=False, podman_used=False):
        self.commands, self.packages, self._snaps = set(commands), set(packages), list(snaps)
        self.folders, self.processes, self.links, self.k3s = set(folders), set(processes), set(links), k3s
        self.podman_used = podman_used

    def which(self, name): return name in self.commands
    def installed_packages(self, names): return [n for n in names if n in self.packages]
    def snaps(self): return self._snaps
    def non_empty(self, path): return path in self.folders
    def process_running(self, name): return name in self.processes
    def link_exists(self, name): return name in self.links
    def k3s_present(self): return self.k3s
    def podman_in_use(self): return self.podman_used


# --- 1. A clean server is the only one that is accepted (16.1) --------------------------------------
assert h.find_container_runtime(FakeProbe()) == []
for probe, expected in [
    (FakeProbe(commands=['docker']), ('command', 'docker')),
    (FakeProbe(commands=['podman'], podman_used=True), ('command', 'podman')),
    (FakeProbe(packages=['docker.io']), ('conflict', 'docker.io')),
    (FakeProbe(packages=['podman-docker']), ('conflict', 'podman-docker')),
    (FakeProbe(packages=['moby-engine']), ('conflict', 'moby-engine')),
    (FakeProbe(packages=['podman'], podman_used=True), ('package', 'podman')),
    (FakeProbe(packages=['containerd']), ('package', 'containerd')),
    (FakeProbe(snaps=['core20', 'docker']), ('snap', 'docker')),
    (FakeProbe(snaps=['microk8s']), ('snap', 'microk8s')),
    (FakeProbe(k3s=True), ('other', 'k3s')),
    (FakeProbe(folders=['/var/lib/docker']), ('folder', '/var/lib/docker')),
    (FakeProbe(folders=['/etc/docker']), ('folder', '/etc/docker')),
    (FakeProbe(processes=['dockerd']), ('process', 'dockerd')),
    (FakeProbe(links=['docker0']), ('network', 'docker0')),
]:
    assert expected in h.find_container_runtime(probe), expected

# After an interrupted run only the Docker that melSanKel installed itself is let through.
# `ctr` comes with containerd.io: without it here an installation that was interrupted in step 2 could not go on (found on the Pi).
ours = FakeProbe(commands=['docker', 'ctr'], packages=['docker-ce', 'containerd.io'], folders=['/var/lib/docker', '/etc/docker'],
                 processes=['dockerd', 'containerd'], links=['docker0'])
assert h.find_container_runtime(ours, docker_is_ours=True) == []
assert ('command', 'ctr') in h.find_container_runtime(FakeProbe(commands=['ctr'])), 'without the journal it is a foreign one'
foreign = FakeProbe(commands=['docker', 'podman'], packages=['docker-ce', 'podman'], folders=['/var/lib/containers'], podman_used=True)
assert sorted(h.find_container_runtime(foreign, docker_is_ours=True)) == [
    ('command', 'podman'), ('folder', '/var/lib/containers'), ('package', 'podman')]

journal_docker_installed = [
    {'kind': 'package_change', 'package': 'docker-ce', 'previously_installed': False, 'status': 'planned'},
    {'kind': 'package_change', 'package': 'docker-ce', 'previously_installed': False, 'status': 'applied'}]
assert h.docker_installed_by_us(journal_docker_installed)
assert not h.docker_installed_by_us([])
assert not h.docker_installed_by_us(journal_docker_installed[:1])  # planned, never applied
assert not h.docker_installed_by_us([
    {'kind': 'package_change', 'package': 'docker-ce', 'previously_installed': True, 'status': 'planned'},
    {'kind': 'package_change', 'package': 'docker-ce', 'previously_installed': True, 'status': 'applied'}])

message, advice, commands = h.clean_system_message([('conflict', 'docker.io'), ('package', 'podman'),
                                                   ('snap', 'docker'), ('folder', '/var/lib/docker'), ('other', 'k3s')])
assert 'docker.io, podman, docker, /var/lib/docker, k3s' in message
assert 'cannot be undone' in advice and 'clean server' in advice and 'Nothing was changed' in advice
assert 'sudo apt-get purge docker.io podman' in commands and 'sudo snap remove --purge docker' in commands
assert 'sudo rm -rf /var/lib/docker' in commands and any('k3s-uninstall' in c for c in commands)
message, advice, commands = h.clean_system_message([('command', 'nerdctl')])
assert commands == [] and 'commands below' not in advice and 'fresh operating system' in advice, 'no promise of commands that are not there'

# --- 2. Ports 53, 80 and 443 on the server address (G1) ------------------------------------------------------
SS = '''udp UNCONN 0 0 192.0.2.20:53 0.0.0.0:* users:(("dnsmasq",pid=1,fd=4))
tcp LISTEN 0 4096 0.0.0.0:80 0.0.0.0:* users:(("nginx",pid=2,fd=6))
tcp LISTEN 0 128 127.0.0.1:443 0.0.0.0:*
tcp LISTEN 0 128 192.0.2.99:53 0.0.0.0:*
tcp LISTEN 0 128 127.0.0.53%lo:53 0.0.0.0:*
tcp LISTEN 0 128 [::]:22 [::]:*
tcp LISTEN 0 128 *:443 *:* users:(("caddy",pid=3,fd=7))
'''
conflicts = h.port_conflicts('192.0.2.20', SS)
assert [(c['proto'], c['port'], c['process']) for c in conflicts] == [('udp', 53, 'dnsmasq'), ('tcp', 80, 'nginx'), ('tcp', 443, 'caddy')]
assert h.port_conflicts('192.0.2.20', '') == []
text, advice, commands = h.port_message('192.0.2.20', conflicts)
assert 'UDP port 53 (DNS) by dnsmasq' in text and 'TCP port 80 (HTTP) by nginx' in text and 'Nothing was changed' in advice
assert commands == ['sudo ss -lntup']

# --- 3. Memory (17.4): below 2 GiB a warning, below 1 GiB a block ------------------------------------------------------
GIB = 1024 ** 3
assert h.memory_total('MemTotal:        4046848 kB\nMemFree: 1 kB\n') == 4046848 * 1024
assert h.memory_total('nothing here') == 0
assert h.memory_verdict(4 * GIB)[0] == 'ok' and h.memory_verdict(0)[0] == 'ok'
assert h.memory_verdict(2 * GIB)[0] == 'ok'
assert h.memory_verdict(2 * GIB - 1)[0] == 'warning' and h.memory_verdict(1 * GIB)[0] == 'warning'
level, text = h.memory_verdict(GIB - 1)
assert level == 'block' and 'at least 1 GiB' in text and 'Nothing was changed' in text
# Hyper-V: with Dynamic Memory the guest sees what it has now (512 MB at the start), so below 1 GiB is only a warning.
# The driver is loaded with static memory too (finding 141), so no text may say that the memory is dynamic.
level, text = h.memory_verdict(GIB // 2, dynamic=True)
assert text.startswith('This virtual machine has 0.5 GiB of memory now. If its memory is dynamic, it can get more. The installation needs at least 1 GiB'), text
assert level == 'warning' and 'startup memory' in text and 'Nothing was changed' not in text
assert h.memory_verdict(GIB // 2, dynamic=False)[0] == 'block'
assert h.memory_verdict(4 * GIB, dynamic=True)[0] == 'ok'
import extras
note = extras.memory_note(['nextcloud', 'paperless', 'urbackup'], 4280 * 1024**2, dynamic=True)
assert note == ('This server has 4.2 GiB of memory. With these extras, 6 GB or more is recommended. With less it gets slow when more people '
                'work at the same time. If this virtual machine has dynamic memory, it can get more.'), note
assert extras.memory_note(['nextcloud', 'paperless', 'urbackup'], 4280 * 1024**2).endswith('work at the same time.')
assert h.dynamic_memory(lambda path: path == '/sys/bus/vmbus/drivers/hv_balloon')
assert h.dynamic_memory(lambda path: path == '/sys/module/hv_balloon')
assert not h.dynamic_memory(lambda path: False)

# --- 4. Disks (16.2): an SD card of any board, and a disk below 64 GB ---------------------------------------------------------
assert h.disk_warnings('SSD', 256 * 1000**3) == []
assert h.disk_warnings('SD card', 128 * 1000**3) == ['SD cards are not recommended for Docker data. Use an SSD or HDD if you can.']
assert h.disk_warnings('SSD', 32 * 1000**3) == ['The disk is smaller than 64 GB. At least 64 GB is recommended.']
assert len(h.disk_warnings('SD card', 16 * 1000**3)) == 2
assert h.disk_warnings('SSD', 64 * 1000**3) == [] and h.disk_warnings('unknown storage', 0) == []

def paused(*args):
    import interaction
    raise interaction.Paused()


# --- 5b. Space, IPv6, firewall: warnings only (D1, D6, 3.3, 3.4, 3.9) -----------------------------------------------------------
assert h.space_warnings(10 * GIB, 20 * GIB) == []
assert len(h.space_warnings(1 * GIB, 3 * GIB)) == 2 and 'Only 3.0 GiB is free for the application data' in h.space_warnings(10 * GIB, 3 * GIB)[0]
assert h.space_warnings(10 * GIB, None, 4 * GIB)[0].startswith('The selected disk has a capacity of 4.0 GiB')
IP6 = '''2: eth0    inet6 2001:db8:1::5/64 scope global dynamic mngtmpaddr
2: eth0    inet6 fd12:3456::1/64 scope global
2: eth0    inet6 2001:db8:1::9/64 scope global temporary dynamic
2: eth0    inet6 2001:db8:1::7/64 scope global deprecated
'''
assert h.ipv6_global(IP6) == ['2001:db8:1::5'] and h.ipv6_global('') == []
assert 'does not support IPv6' in h.ipv6_warning(['2001:db8:1::5']) and '2001:db8:1::5' in h.ipv6_warning(['2001:db8:1::5'])
UFW_ON = 'Status: active\nLogging: on (low)\nDefault: deny (incoming), allow (outgoing), disabled (routed)\n'
assert 'ufw is on' in h.firewall_warnings(UFW_ON)[0] and 'sudo ufw allow 80/tcp' in h.firewall_warnings(UFW_ON)[0]
assert h.firewall_warnings('Status: inactive\n') == [] and h.firewall_warnings(UFW_ON.replace('deny', 'allow')) == []
NFT_DROP = 'table inet filter {\n chain input {\n  type filter hook input priority filter; policy drop;\n }\n}\n'
assert 'nftables' in h.firewall_warnings('', NFT_DROP)[0]
assert h.firewall_warnings('', NFT_DROP.replace('policy drop', 'policy accept')) == []
assert h.firewall_warnings('', 'table ip filter {\n chain FORWARD {\n type filter hook forward priority filter; policy drop;\n }\n}\n') == []

# 3.2, D4: Podman that holds nothing is allowed, the three conflicting packages are not, and the message says how to remove them.
assert h.find_container_runtime(FakeProbe(commands=['podman'], packages=['podman', 'runc'], folders=['/var/lib/containers'])) == []
message, advice, commands = h.clean_system_message([('conflict', 'podman-docker'), ('conflict', 'docker.io')])
assert message == 'The packages podman-docker, docker.io conflict with Docker CE, which melSanKel installs.' and commands == ['sudo apt-get purge podman-docker docker.io']
# 3.1: the check for the start of the setup, before any question
assert h.early_check(FakeProbe()) is None
assert 'moby-engine' in h.early_check(FakeProbe(packages=['moby-engine']))[0]

# --- 6. The preflight as a whole ----------------------------------------------------------------------------------------------------
import change_journal, setup_config, os_support
SUPPORTED = os_support.assess({'ID': 'debian', 'VERSION_ID': '13', 'PRETTY_NAME': 'Debian GNU/Linux 13 (trixie)'}, 'aarch64', 'arm64')
CONFIG = {'paths': {'stacks_dir': '/opt/stacks'}, 'network': {'host_ip': '192.0.2.20'}, 'storage': {}}


def run_preflight(found=(), listening='', memory=4 * GIB, free=64 * GIB, config=CONFIG, events=(), system=SUPPORTED, confirm=lambda *a: None,
                  ipv6=(), firewall=('', '')):
    out, err = io.StringIO(), io.StringIO()
    with patch.object(setup_config, 'load', return_value=config), patch.object(change_journal, '_events', return_value=list(events)), \
         patch.object(os_support, 'current', return_value=system), \
         patch.object(h, 'find_container_runtime', return_value=list(found)) as finder, \
         patch.object(h, 'listening_ports', return_value=listening), patch.object(h, 'memory_total', return_value=memory), patch.object(h, 'dynamic_memory', return_value=False), \
         patch.object(h, 'server_ipv6', return_value=list(ipv6)), patch.object(h, 'read_firewall', return_value=firewall), \
         patch.object(h.shutil, 'disk_usage', return_value=SimpleNamespace(free=free)), \
         contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = h.preflight(str(Path(__file__).resolve().parents[2]), confirm=confirm)
    return code, ' '.join(out.getvalue().split()), ' '.join(err.getvalue().split()), finder


code, out, err, _ = run_preflight()
assert code == 0 and 'No other Docker or containers on this server' in out and 'Ports 53, 80 and 443 are free' in out
assert out.count('GiB') == 1 and 'Free space: 64.0 GiB' in out, out          # one number when system and data share a disk
code, out, err, _ = run_preflight(found=[('conflict', 'docker.io')])
assert code == 1 and 'docker.io' in err and 'Ports' not in out
_, _, _, finder = run_preflight(events=journal_docker_installed)
assert finder.call_args.kwargs['docker_is_ours'] is True
code, out, err, _ = run_preflight(listening=SS)
assert code == 1 and 'port 80' in err
code, out, err, _ = run_preflight(memory=GIB // 2)
assert code == 1 and 'at least 1 GiB' in err
code, out, err, _ = run_preflight(memory=GIB + GIB // 2)
assert code == 0 and 'at least 2 GiB is recommended' in out
# D1, 3.3: little space is a warning with one confirmation, never a block.
code, out, err, _ = run_preflight(free=1 * GIB)
assert code == 0 and 'Only 1.0 GiB is free on the system disk. At least 2 GiB is recommended' in out and 'Only 1.0 GiB is free for the application data' in out
code, out, err, _ = run_preflight(free=1 * GIB, confirm=paused)
assert code == 3 and 'Installation paused' in out
pending = {**CONFIG, 'storage': {'fstype': 'pending', 'expected_size': 4 * GIB}}
code, out, err, _ = run_preflight(config=pending)
assert code == 0 and 'capacity of 4.0 GiB. At least 8 GiB is recommended' in out
import answers
answers.install(answers.Store({'accept_low_space': 'yes'}))
code, out, err, _ = run_preflight(free=1 * GIB, confirm=paused)
assert code == 0 and 'from the prepared answers' in out          # the prepared answer replaces the question
answers.reset()
code, out, err, _ = run_preflight(free=64 * GIB, confirm=paused)
assert code == 0 and 'Free space: 64.0 GiB' in out          # enough space: no question
code, out, err, _ = run_preflight(config={**CONFIG, 'network': {'host_ip': '192.0.2.20', 'interface': 'eth0'}}, ipv6=['2001:db8::5'], firewall=(UFW_ON, ''))
assert code == 0 and 'does not support IPv6' in out and 'ufw is on' in out      # warnings, the preflight goes on
big = {**CONFIG, 'storage': {'fstype': 'pending', 'expected_size': 900 * GIB}}
assert 'Free space: 64.0 GiB on the system disk, 900.0 GiB on the new data disk' in run_preflight(config=big)[1]

# R13, T28: an unsupported system or a 32-bit userland stops the preflight before any other check; nothing is changed.
bad = os_support.assess({'ID': 'fedora', 'VERSION_ID': '42', 'PRETTY_NAME': 'Fedora Linux 42'}, 'x86_64', 'amd64')
code, out, err, finder = run_preflight(system=bad)
assert code == 1 and 'Fedora Linux 42' in err and 'melSanKel supports Debian 13 and Ubuntu 26.04 LTS on ARM64 and AMD64' in err and not finder.called
code, out, err, finder = run_preflight(system=os_support.assess({'ID': 'debian', 'VERSION_ID': '13'}, 'aarch64', 'armhf'))
assert code == 1 and 'installed system is armhf' in err and not finder.called
code, out, err, _ = run_preflight(system=os_support.assess({'ID': 'debian', 'VERSION_ID': '12', 'VERSION_CODENAME': 'bookworm'}, 'x86_64', 'amd64'))
assert code == 0 and 'not on the list of tested systems' in out and 'You confirmed it in the setup' in out

for text in (Path(__file__).resolve().parents[2] / 'scripts/system.sh',):
    source = text.read_text()
    for removed in ('docker_ready', 'conflicting', '/var/lib/containerd', 'recommends a reboot'):
        assert removed not in source, removed
print('HOST CHECKS TEST OK: clean server, ports, memory, disks and the whole preflight')
