#!/usr/bin/env python3
"""A stable server address (branch 4, 11.1): detection, the file, the safe apply, the journal.

Offline: commands are recorded by a fake runner and files are written in a temporary folder.
"""
import json
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
import change_journal as journal_module
import network_tools
import plugins
import static_ip as s
netplan=plugins.get('network_systems','netplan');ifupdown=plugins.get('network_systems','ifupdown')


def result(code=0, out='', err=''):
    return SimpleNamespace(returncode=code, stdout=out, stderr=err)


# --- 1. Which network system manages the wired interface ----------------------------------------------------------------
def tools(*present):
    return lambda name: '/usr/bin/' + name if name in present else None


with tempfile.TemporaryDirectory() as temp:
    netplan_dir = Path(temp)
    empty = lambda unit: False
    # NetworkManager on a wired interface; never on Wi-Fi.
    assert s.detect_system('eth0', active=lambda u: u == 'NetworkManager', which=tools('nmcli'), netplan_dir=netplan_dir,
                           nm_ethernet=True) == 'networkmanager'
    assert s.detect_system('eth0', active=lambda u: u == 'NetworkManager', which=tools('nmcli'), netplan_dir=netplan_dir,
                           nm_ethernet=False) == ''
    assert s.detect_system('wlan0', active=lambda u: True, which=tools('nmcli', 'networkctl'), netplan_dir=netplan_dir,
                           nm_ethernet=True) == ''
    assert s.detect_system('', active=lambda u: True, which=tools('nmcli'), netplan_dir=netplan_dir) == ''
    # systemd-networkd needs networkctl and an active daemon.
    assert s.detect_system('eth0', active=lambda u: u == 'systemd-networkd', which=tools('networkctl'),
                           netplan_dir=netplan_dir) == 'networkd'
    assert s.detect_system('eth0', active=lambda u: u == 'systemd-networkd', which=tools(), netplan_dir=netplan_dir) == ''
    assert s.detect_system('eth0', active=empty, which=tools('nmcli', 'networkctl'), netplan_dir=netplan_dir) == ''
    # netplan: only when its Ethernet entries are the interface itself.
    (netplan_dir / '50-cloud-init.yaml').write_text('network:\n  version: 2\n  ethernets:\n    eth0:\n      dhcp4: true\n')
    assert s.detect_system('eth0', active=empty, which=tools('netplan'), netplan_dir=netplan_dir) == 'netplan'
    (netplan_dir / '60-extra.yaml').write_text('network:\n  version: 2\n  ethernets:\n    other:\n      dhcp4: true\n')
    assert s.detect_system('eth0', active=empty, which=tools('netplan'), netplan_dir=netplan_dir) == ''
    (netplan_dir / '60-extra.yaml').write_text('network:\n  version: 2\n  ethernets:\n    eth0:\n      match: {name: "e*"}\n')
    assert s.detect_system('eth0', active=empty, which=tools('netplan'), netplan_dir=netplan_dir) == ''

# Raspberry Pi OS (Debian 13): NetworkManager writes `90-NM-*.yaml` into /etc/netplan only to pass its own connections
# through netplan. Those files do not hide NetworkManager (real files from a Pi 4, ids shortened).
with tempfile.TemporaryDirectory() as temp:
    generated = Path(temp)
    (generated / '90-NM-1111.yaml').write_text(
        'network:\n  version: 2\n  ethernets:\n    NM-1111:\n      renderer: NetworkManager\n'
        '      match:\n        name: "eth0"\n      dhcp4: true\n      networkmanager:\n        name: "netplan-eth0"\n')
    (generated / '90-NM-2222.yaml').write_text(
        'network:\n  version: 2\n  wifis:\n    NM-2222:\n      renderer: NetworkManager\n'
        '      match:\n        name: "wlan0"\n      dhcp4: true\n      networkmanager:\n        name: "netplan-wlan0-Home"\n')
    nm_active = lambda unit: unit == 'NetworkManager'
    assert netplan.netplan_files(generated) == []
    assert s.detect_system('eth0', active=nm_active, which=tools('netplan', 'nmcli'), netplan_dir=generated,
                           nm_ethernet=True) == 'networkmanager'
    assert s.detect_system('wlan0', active=nm_active, which=tools('netplan', 'nmcli'), netplan_dir=generated,
                           nm_ethernet=True) == ''
    # PyYAML is installed only in step 2, after the settings are asked: the same result without it
    import builtins
    real_import = builtins.__import__
    def no_yaml(name, *a, **k):
        if name == 'yaml':
            raise ImportError('no yaml')
        return real_import(name, *a, **k)
    builtins.__import__ = no_yaml
    try:
        assert netplan.netplan_files(generated) == []
        assert s.detect_system('eth0', active=nm_active, which=tools('netplan', 'nmcli'), netplan_dir=generated,
                               nm_ethernet=True) == 'networkmanager'
    finally:
        builtins.__import__ = real_import
    # netplan files are readable only by root, the settings run as the user: judged by the name
    real_read = Path.read_text
    def unreadable(self, *a, **k):
        if self.parent == generated:
            raise PermissionError(13, 'Permission denied', str(self))
        return real_read(self, *a, **k)
    Path.read_text = unreadable
    try:
        assert netplan.netplan_files(generated) == []
        assert s.detect_system('eth0', active=nm_active, which=tools('netplan', 'nmcli'), netplan_dir=generated,
                               nm_ethernet=True) == 'networkmanager'
        (generated / '50-cloud-init.yaml').write_text('x')  # another file that cannot be read: not guessed
        assert s.detect_system('eth0', active=nm_active, which=tools('netplan', 'nmcli'), netplan_dir=generated,
                               nm_ethernet=True) == ''
        (generated / '50-cloud-init.yaml').unlink()
    finally:
        Path.read_text = real_read
    # a netplan file of the owner next to them still counts and still decides
    (generated / '50-cloud-init.yaml').write_text('network:\n  version: 2\n  ethernets:\n    eth0:\n      dhcp4: true\n')
    assert s.detect_system('eth0', active=nm_active, which=tools('netplan', 'nmcli'), netplan_dir=generated) == 'netplan'
    (generated / '50-cloud-init.yaml').write_text('network:\n  version: 2\n  ethernets:\n    other:\n      dhcp4: true\n')
    assert s.detect_system('eth0', active=nm_active, which=tools('netplan', 'nmcli'), netplan_dir=generated) == ''

# Stock Ubuntu Server: /etc/netplan/00-installer-config.yaml is mode 0600 and the settings run as the user. Root reads it for us.
import tempfile as _tempfile
from unittest.mock import patch as _patch
with _tempfile.TemporaryDirectory() as _name:
    owner = Path(_name)
    secret = owner / '00-installer-config.yaml'
    secret.write_text('network:\n  version: 2\n  ethernets:\n    eth0:\n      dhcp4: true\n')
    real_read = Path.read_text
    def root_only(self, *a, **k):
        if self.parent == owner:
            raise PermissionError(13, 'Permission denied', str(self))
        return real_read(self, *a, **k)
    text = secret.read_text()
    with _patch.object(Path, 'read_text', root_only):
        with _patch.object(netplan, '_sudo_cat', return_value=text):
            assert s.detect_system('eth0', active=nm_active, which=tools('netplan'), netplan_dir=owner) == 'netplan'
            assert s.detect_system('wlan0', active=nm_active, which=tools('netplan'), netplan_dir=owner) == ''
        with _patch.object(netplan, '_sudo_cat', return_value=None):  # nobody can read it: not guessed, as before
            assert s.detect_system('eth0', active=nm_active, which=tools('netplan'), netplan_dir=owner) == ''
        with _patch.object(netplan, '_sudo_cat', return_value='x'):  # not a netplan file: not guessed either
            assert s.detect_system('eth0', active=nm_active, which=tools('netplan'), netplan_dir=owner) == ''
    # sudo: first without a question, then with the prompt only when somebody is at the terminal
    class Done:
        def __init__(self, code, out=''):
            self.returncode, self.stdout = code, out
    calls = []
    def fake_run(command, **kw):
        calls.append(command)
        return Done(0, 'network: {}\n') if command[1] != '-n' else Done(1)
    with _patch.object(netplan.subprocess, 'run', side_effect=fake_run), _patch.object(netplan.sys.stdin, 'isatty', return_value=True):
        assert netplan._sudo_cat(secret) == 'network: {}\n'
    assert calls == [['sudo', '-n', 'cat', str(secret)], ['sudo', 'cat', str(secret)]]
    calls.clear()
    with _patch.object(netplan.subprocess, 'run', side_effect=fake_run), _patch.object(netplan.sys.stdin, 'isatty', return_value=False):
        assert netplan._sudo_cat(secret) is None, 'no terminal, no password prompt'
    assert calls == [['sudo', '-n', 'cat', str(secret)]]

# Subiquity on Hyper-V: the entry is `eth0` with `match: macaddress` and `set-name: eth0` (found on a VM; it was refused)
with _tempfile.TemporaryDirectory() as _name:
    sub = Path(_name)
    entry = lambda body: (sub / '00-installer-config.yaml').write_text('network:\n  version: 2\n  ethernets:\n' + body)
    MAC = '00:15:5d:01:09:07'
    entry("    eth0:\n      dhcp4: true\n      dhcp6: true\n      match:\n        macaddress: 00:15:5d:01:09:07\n      set-name: eth0\n")
    with _patch.object(netplan, '_interface_mac', return_value=MAC):
        assert s.detect_system('eth0', active=nm_active, which=tools('netplan'), netplan_dir=sub) == 'netplan'
    with _patch.object(netplan, '_interface_mac', return_value='aa:bb:cc:dd:ee:ff'):  # the match is another card
        assert s.detect_system('eth0', active=nm_active, which=tools('netplan'), netplan_dir=sub) == ''
    with _patch.object(netplan, '_interface_mac', return_value=''):  # the address of the card is not known: not guessed
        assert s.detect_system('eth0', active=nm_active, which=tools('netplan'), netplan_dir=sub) == ''
    entry("    eth0:\n      dhcp4: true\n      match:\n        macaddress: 00:15:5D:01:09:07\n      set-name: eth1\n")
    with _patch.object(netplan, '_interface_mac', return_value=MAC):  # it renames the card to something else
        assert s.detect_system('eth0', active=nm_active, which=tools('netplan'), netplan_dir=sub) == ''
    entry("    eth0:\n      dhcp4: true\n      match:\n        macaddress: 00:15:5D:01:09:07\n        driver: hv_netvsc\n")
    with _patch.object(netplan, '_interface_mac', return_value=MAC):  # another rule next to the address: not guessed
        assert s.detect_system('eth0', active=nm_active, which=tools('netplan'), netplan_dir=sub) == ''
    entry("    eth0:\n      dhcp4: true\n      match:\n        macaddress: 00:15:5D:01:09:07\n    eth9:\n      dhcp4: true\n")
    with _patch.object(netplan, '_interface_mac', return_value=MAC):  # a second card in the file: not supported
        assert s.detect_system('eth0', active=nm_active, which=tools('netplan'), netplan_dir=sub) == ''

# --- 2. The one file for each system ------------------------------------------------------------------------------------------
args = ('eth0', '192.0.2.20', 24, '192.0.2.1', ['192.0.2.1', '9.9.9.9'])
plan = s.build_plan('netplan', *args)
assert plan.path == Path('/etc/netplan/90-melsankel-static.yaml') and plan.mode == 0o600
import yaml
model = yaml.safe_load(plan.content)['network']['ethernets']['eth0']
assert model['dhcp4'] is False and model['addresses'] == ['192.0.2.20/24']
assert model['routes'] == [{'to': 'default', 'via': '192.0.2.1'}] and model['nameservers']['addresses'] == ['192.0.2.1', '9.9.9.9']
assert plan.apply[-1] == ['netplan', 'apply']
plan = s.build_plan('networkmanager', *args, previous_connection='Wired connection 1')
assert plan.path == Path('/etc/NetworkManager/system-connections/melsankel-static.nmconnection') and plan.mode == 0o600
assert 'interface-name=eth0' in plan.content and 'method=manual' in plan.content and 'address1=192.0.2.20/24,192.0.2.1' in plan.content
assert 'autoconnect-priority=100' in plan.content and 'type=ethernet' in plan.content
assert ['nmcli', 'connection', 'up', 'melsankel-static'] in plan.apply and ['nmcli', 'connection', 'up', 'Wired connection 1'] in plan.undo
plan = s.build_plan('networkd', *args)
assert plan.path == Path('/etc/systemd/network/10-melsankel-static.network') and plan.mode == 0o644
assert 'Name=eth0' in plan.content and 'Address=192.0.2.20/24' in plan.content and 'Gateway=192.0.2.1' in plan.content
assert plan.content.count('DNS=') == 2
for bad in [('eth0', '192.0.2.20', 4, '192.0.2.1', ['9.9.9.9']), ('eth0', 'x', 24, '192.0.2.1', ['9.9.9.9']),
            ('eth0', '192.0.2.20', 24, '192.0.2.1', ['no'])]:
    try:
        s.build_plan('netplan', *bad)
    except ValueError:
        pass
    else:
        raise AssertionError(bad)
try:
    s.build_plan('dhcpcd', *args)
except ValueError:
    pass
else:
    raise AssertionError('An unsupported network system must be refused')


# --- 3. Applying it: armed first, checked, and undone on any failure -----------------------------------------------------------
class FakeJournal:
    def __init__(self): self.events = []
    def before(self, path): self.events.append(('before', path))
    def after(self, path): self.events.append(('after', path))
    def rollback(self, path): self.events.append(('rollback', path))


def make_runner(calls, *, apply_fails=False, answers=True, timer_ok=True, path=None):
    def runner(command, **kw):
        command = [str(c) for c in command]
        calls.append(command)
        if command[0] == 'systemd-run':
            assert path is None or not path.exists(), 'the safety timer must be armed before the file is written'
            return result(0 if timer_ok else 1, err='' if timer_ok else 'no systemd')
        if command[:2] == ['netplan', 'apply'] and apply_fails:
            return result(1, err='invalid configuration')
        if command[:3] == ['ip', '-j', '-4'] and command[3] == 'addr':
            return result(0, json.dumps([{'addr_info': [{'local': '192.0.2.20' if answers else '192.0.2.99'}]}]))
        if command[:3] == ['ip', '-j', '-4'] and command[3] == 'route':
            return result(0, json.dumps([{'gateway': '192.0.2.1'}]))
        if command[0] == 'ping':
            return result(0 if answers else 1)
        return result(0)
    return runner


with tempfile.TemporaryDirectory() as temp:
    plan = s.build_plan('netplan', *args)
    plan.path = Path(temp) / '90-melsankel-static.yaml'
    # success
    calls, journal = [], FakeJournal()
    assert s.apply_plan(plan, journal=journal, runner=make_runner(calls, path=plan.path), sleep=lambda n: None) == 'applied'
    assert plan.path.read_text() == plan.content and (plan.path.stat().st_mode & 0o777) == 0o600
    assert journal.events == [('before', str(plan.path)), ('after', str(plan.path))]
    names = [c[0] for c in calls]
    assert names[0] == 'systemd-run' and '--on-active=120' in calls[0] and any(a.startswith('--unit=melsankel-ip-rollback') for a in calls[0])
    assert calls[-1] == ['systemctl', 'stop', 'melsankel-ip-rollback.timer'], calls   # cancelled only after the checks
    assert calls.index(['netplan', 'generate']) < calls.index(['netplan', 'apply'])
    assert any(c[0] == 'ping' for c in calls)
    timer_script = calls[0][-1]
    assert str(plan.path) in timer_script and 'netplan apply' in timer_script          # the timer undoes the file and the network
    # a second attempt does not overwrite a file melSanKel did not create
    try:
        s.apply_plan(plan, journal=FakeJournal(), runner=make_runner([]), sleep=lambda n: None)
    except RuntimeError as error:
        assert 'already exists' in str(error)
    else:
        raise AssertionError('An existing file must not be overwritten')
    plan.path.unlink()
    # the apply command fails: file removed, old setup applied again, journal records the rollback
    calls, journal = [], FakeJournal()
    try:
        s.apply_plan(plan, journal=journal, runner=make_runner(calls, apply_fails=True), sleep=lambda n: None)
    except RuntimeError as error:
        assert 'invalid configuration' in str(error)
    else:
        raise AssertionError('A failing apply must raise')
    assert not plan.path.exists() and journal.events == [('before', str(plan.path)), ('rollback', str(plan.path))]
    assert calls.count(['netplan', 'apply']) == 2 and calls[-1] == ['systemctl', 'stop', 'melsankel-ip-rollback.timer']
    # the server does not answer on the new configuration
    calls, journal = [], FakeJournal()
    try:
        s.apply_plan(plan, journal=journal, runner=make_runner(calls, answers=False), sleep=lambda n: None)
    except RuntimeError as error:
        assert 'did not answer' in str(error)
    else:
        raise AssertionError('An unreachable server must raise')
    assert not plan.path.exists() and journal.events[-1] == ('rollback', str(plan.path))
    # no safety timer, no change
    calls, journal = [], FakeJournal()
    try:
        s.apply_plan(plan, journal=journal, runner=make_runner(calls, timer_ok=False), sleep=lambda n: None)
    except RuntimeError as error:
        assert 'Nothing was changed' in str(error)
    else:
        raise AssertionError('Without the safety timer nothing may be written')
    assert not plan.path.exists() and [c[0] for c in calls] == ['systemd-run']

# --- 3b. A minimal Ubuntu Server has no `ping`: the router is then checked with ARP (found on an Ubuntu 26.04 VM) -----------------
def without_ping(calls, neighbours):
    normal = make_runner(calls)

    def runner(command, **kw):
        if str(command[0]) == 'ping':
            calls.append([str(c) for c in command])
            raise FileNotFoundError(2, 'No such file or directory', 'ping')
        if [str(c) for c in command[:4]] == ['ip', '-j', 'neigh', 'show']:
            calls.append([str(c) for c in command])
            return result(0, json.dumps(neighbours))
        return normal(command, **kw)
    return runner


with tempfile.TemporaryDirectory() as temp, patch.object(s, '_knock', create=True) as knock:
    plan = s.build_plan('netplan', *args)
    plan.path = Path(temp) / '90-melsankel-static.yaml'
    calls, journal = [], FakeJournal()
    answered = [{'dst': '192.0.2.1', 'lladdr': '02:00:00:00:00:01', 'state': ['REACHABLE']}]
    assert s.apply_plan(plan, journal=journal, runner=without_ping(calls, answered), sleep=lambda n: None) == 'applied'
    assert plan.path.is_file() and journal.events[-1] == ('after', str(plan.path))
    knock.assert_called_with('192.0.2.1')
    # an old entry of the router proves nothing: it is dropped before the router is asked
    flush = next(i for i, c in enumerate(calls) if c[:3] == ['ip', 'neigh', 'flush'])
    assert flush < next(i for i, c in enumerate(calls) if c[:4] == ['ip', '-j', 'neigh', 'show'])
    plan.path.unlink()
    # the router does not answer: undone, as with ping
    for silent in ([], [{'dst': '192.0.2.1', 'state': ['FAILED']}], [{'dst': '192.0.2.1', 'state': ['INCOMPLETE']}]):
        calls, journal = [], FakeJournal()
        try:
            s.apply_plan(plan, journal=journal, runner=without_ping(calls, silent), sleep=lambda n: None)
        except RuntimeError as error:
            assert 'did not answer' in str(error)
        else:
            raise AssertionError('A router that does not answer must raise')
        assert not plan.path.exists() and journal.events[-1] == ('rollback', str(plan.path))

# --- 4. The journal: a rolled-back file disappears from the removal plan; a kept file is reverted (uninstall) -----------------------
with tempfile.TemporaryDirectory() as tmp, patch.object(journal_module, '_root'):
    base = Path(tmp)
    journal_module.STATE = base / 'state'
    journal_module.JOURNAL = journal_module.STATE / 'changes.jsonl'
    journal_module.SNAPSHOTS = journal_module.STATE / 'original-configs'
    target = base / '90-melsankel-static.yaml'
    j = s.Journal()
    j.before(str(target))
    target.write_text('x')
    try:
        journal_module.rollback_file(str(target))
    except ValueError:
        pass
    else:
        raise AssertionError('A file that still exists is not rolled back')
    target.unlink()
    assert [p['status'] for p in journal_module.plan()] == ['MANUAL_ACTION_REQUIRED']   # half-finished until rolled back
    j.rollback(str(target))
    assert journal_module.plan() == [] and journal_module.restore_files() == []
    # a second attempt after the rollback is a new, complete record
    j.before(str(target))
    target.write_text('new content')
    j.after(str(target))
    assert [p['status'] for p in journal_module.plan()] == ['READY_TO_REVERT']
    assert journal_module.restore_files()[0]['result'] == 'REVERTED' and not target.exists()
    # only a file that was new can be recorded as rolled back
    existing = base / 'existing'
    existing.write_text('keep')
    journal_module.before_file(str(existing))
    existing.unlink()
    try:
        journal_module.rollback_file(str(existing))
    except ValueError as error:
        assert 'new' in str(error)
    else:
        raise AssertionError('An existing file cannot be rolled back this way')

# An existing file (ifupdown): uninstall puts the old text back, and does not touch a file the owner edited afterwards
with tempfile.TemporaryDirectory() as tmp, patch.object(journal_module, '_root'):
    base = Path(tmp)
    journal_module.STATE = base / 'state'
    journal_module.JOURNAL = journal_module.STATE / 'changes.jsonl'
    journal_module.SNAPSHOTS = journal_module.STATE / 'original-configs'
    interfaces = base / 'interfaces'
    interfaces.write_text('iface eth0 inet dhcp\n')
    j = s.Journal()
    j.before(str(interfaces))
    interfaces.write_text('iface eth0 inet static\n')
    j.after(str(interfaces))
    assert [p['status'] for p in journal_module.plan()] == ['READY_TO_REVERT']
    assert journal_module.restore_files()[0]['result'] == 'REVERTED' and interfaces.read_text() == 'iface eth0 inet dhcp\n'

with tempfile.TemporaryDirectory() as tmp, patch.object(journal_module, '_root'):
    base = Path(tmp)
    journal_module.STATE = base / 'state'
    journal_module.JOURNAL = journal_module.STATE / 'changes.jsonl'
    journal_module.SNAPSHOTS = journal_module.STATE / 'original-configs'
    interfaces = base / 'interfaces'
    interfaces.write_text('iface eth0 inet dhcp\n')
    j = s.Journal()
    j.before(str(interfaces))
    interfaces.write_text('iface eth0 inet static\n')
    j.after(str(interfaces))
    interfaces.write_text('iface eth0 inet static\n# my edit\n')
    assert journal_module.restore_files()[0]['result'] == 'PRESERVED_USER_CHANGED' and 'my edit' in interfaces.read_text()

# On Debian a normal user has no /usr/sbin in PATH: ifup and ifdown must still be found (found on a Debian VM)
with tempfile.TemporaryDirectory() as temp:
    sbin = Path(temp) / 'sbin'
    sbin.mkdir()
    for name in ('ifup', 'ifdown'):
        (sbin / name).write_text('#!/bin/sh\n')
        (sbin / name).chmod(0o755)
    with patch.dict('os.environ', {'PATH': '/nonexistent'}):
        with patch.object(network_tools, 'SBIN', str(Path(temp) / 'missing-sbin')):
            assert network_tools.which('ifup') is None
        with patch.object(network_tools, 'SBIN', str(sbin)):
            assert network_tools.which('ifup') == str(sbin / 'ifup') and network_tools.which('nothing-like-this') is None
            (Path(temp) / 'interfaces').write_text('iface eth0 inet dhcp\n')
            assert s.detect_system('eth0', active=lambda u: False, netplan_dir=Path(temp) / 'none',
                                   interfaces=Path(temp) / 'interfaces') == 'ifupdown'

# --- 4a. ifupdown (Debian without a desktop): the one `iface eth0 inet dhcp` line is replaced ---------------------------------------
DEBIAN = """# This file describes the network interfaces available on your system
# and how to activate them. For more information, see interfaces(5).

source /etc/network/interfaces.d/*

# The loopback network interface
auto lo
iface lo inet loopback

# The primary network interface
allow-hotplug eth0
iface eth0 inet dhcp
"""
with tempfile.TemporaryDirectory() as temp:
    base = Path(temp)
    (base / 'interfaces.d').mkdir()
    main = base / 'interfaces'

    def detect(text, interface='eth0', extra=None, tool=('ifup', 'ifdown')):
        main.write_text(text.replace('/etc/network/interfaces.d', str(base / 'interfaces.d')))
        for name in list((base / 'interfaces.d').iterdir()):
            name.unlink()
        for name, body in (extra or {}).items():
            (base / 'interfaces.d' / name).write_text(body)
        return s.detect_system(interface, active=lambda u: False, which=tools(*tool), netplan_dir=base / 'none', interfaces=main)

    assert detect(DEBIAN) == 'ifupdown'                                   # the file found on a Debian VM (Hyper-V)
    assert detect(DEBIAN, tool=('ifup',)) == '', 'both ifup and ifdown are needed'
    assert detect(DEBIAN, interface='eth1') == '', 'another interface has no stanza'
    assert detect(DEBIAN.replace('inet dhcp', 'inet manual')) == ''
    assert detect(DEBIAN.replace('inet dhcp', 'inet static\n    address 192.0.2.5/24')) == '', 'already static'
    assert detect(DEBIAN + '    hwaddress ether 00:11:22:33:44:55\n') == '', 'options of its own are not guessed'
    assert detect(DEBIAN + '    # a comment is fine\n') == 'ifupdown'
    assert detect(DEBIAN + 'iface eth0 inet6 auto\n') == 'ifupdown', 'IPv6 is not touched'
    assert detect(DEBIAN, extra={'eth0': 'iface eth0 inet dhcp\n'}) == '', 'two IPv4 stanzas for the interface'
    assert detect(DEBIAN.replace('iface eth0 inet dhcp', ''), extra={'50-eth0': 'auto eth0\niface eth0 inet dhcp\n'}) == 'ifupdown'
    assert detect(DEBIAN.replace('iface eth0 inet dhcp', ''),
                  extra={'50-cloud-init': '# This file is generated from cloud-init\niface eth0 inet dhcp\n'}) == '', 'cloud-init writes it again'
    assert detect(DEBIAN.replace('iface eth0 inet dhcp', 'iface eth0:1 inet dhcp')) == '', 'an alias is another interface'
    assert s.detect_system('eth0', active=lambda u: u == 'NetworkManager', which=tools('nmcli', 'ifup', 'ifdown'),
                           netplan_dir=base / 'none', nm_ethernet=True, interfaces=main) == 'networkmanager', 'NetworkManager comes first'
    assert s.detect_system('wlan0', active=empty, which=tools('ifup', 'ifdown'), netplan_dir=base / 'none', interfaces=main) == ''

    # the plan changes one line and nothing else
    resolv = base / 'resolv.conf'
    resolv.write_text('nameserver 192.0.2.1\n')
    patcher = patch.object(ifupdown, 'RESOLV_CONF', resolv)
    patcher.start()
    main.write_text(DEBIAN.replace('/etc/network/interfaces.d', str(base / 'interfaces.d')))
    original = main.read_text()
    plan = s.build_plan('ifupdown', *args, interfaces=main)
    assert plan.path == main and plan.original == original and plan.mode == 0o644
    assert [l for l in plan.content.splitlines() if l.startswith('iface eth0')] == ['iface eth0 inet static']   # dhcp stays only in the comment
    assert 'iface eth0 inet static\n    address 192.0.2.20/24\n    gateway 192.0.2.1\n    dns-nameservers 192.0.2.1 9.9.9.9' in plan.content
    for kept in ('auto lo', 'iface lo inet loopback', 'allow-hotplug eth0', 'source ' + str(base / 'interfaces.d') + '/*'):
        assert kept in plan.content
    assert plan.pre == [['ifdown', 'eth0']] and plan.apply == [['ifup', 'eth0']]
    assert plan.undo == [['ifdown', '--force', 'eth0'], ['ip', 'addr', 'flush', 'dev', 'eth0'], ['ifup', 'eth0']]

    # apply: the old line is taken down first (the new text would not stop dhclient), the file is replaced, the old file is kept for the timer
    backup = base / 'orig'
    with patch.object(s, 'BACKUP', backup):
        main.chmod(0o640)
        calls, journal = [], FakeJournal()
        assert s.apply_plan(plan, journal=journal, runner=make_runner(calls), sleep=lambda n: None) == 'applied'
        assert main.read_text() == plan.content and (main.stat().st_mode & 0o777) == 0o640, 'mode of the old file is kept'
        assert not backup.exists() and not list(base.glob('*.melsankel-new'))
        assert journal.events == [('before', str(main)), ('before', str(resolv)), ('after', str(main)), ('after', str(resolv))]
        assert resolv.read_text() == 'nameserver 192.0.2.1\n', 'a resolv.conf that still has a nameserver is not touched'
        assert calls.index(['ifdown', 'eth0']) < calls.index(['ifup', 'eth0']) and calls[0][0] == 'systemd-run'
        assert f'cp -p {backup} {main}' in calls[0][-1] and 'ifup eth0' in calls[0][-1], calls[0]
        assert calls[-1] == ['systemctl', 'stop', 'melsankel-ip-rollback.timer']
        # the file was changed by somebody else in the meantime: nothing is touched
        try:
            s.apply_plan(plan, journal=FakeJournal(), runner=make_runner([]), sleep=lambda n: None)
        except RuntimeError as error:
            assert 'changed since' in str(error)
        else:
            raise AssertionError('A changed file must not be overwritten')

        # ifup fails: the old file is back, the old setup is brought up again, the journal ends with the original
        main.write_text(original)
        plan = s.build_plan('ifupdown', *args, interfaces=main)

        def failing(calls, bad, **kw):
            inner = make_runner(calls, **kw)

            def runner(command, **k):
                if [str(c) for c in command] == bad:
                    calls.append(bad)
                    return result(1, err='RTNETLINK answers: File exists')
                return inner(command, **k)
            return runner
        calls, journal = [], FakeJournal()
        try:
            s.apply_plan(plan, journal=journal, runner=failing(calls, ['ifup', 'eth0']), sleep=lambda n: None)
        except RuntimeError as error:
            assert 'File exists' in str(error)
        else:
            raise AssertionError('A failing ifup must raise')
        assert main.read_text() == original and not backup.exists() and not list(base.glob('*.melsankel-new'))
        assert journal.events == [('before', str(main)), ('before', str(resolv)), ('after', str(resolv)), ('after', str(main))]
        assert calls.count(['ifup', 'eth0']) == 2 and ['ifdown', '--force', 'eth0'] in calls and calls[-1][0] == 'systemctl'
        # ifdown fails before anything is written
        calls = []
        try:
            s.apply_plan(plan, journal=FakeJournal(), runner=failing(calls, ['ifdown', 'eth0']), sleep=lambda n: None)
        except RuntimeError:
            pass
        else:
            raise AssertionError('A failing ifdown must raise')
        assert main.read_text() == original
        # the server does not answer
        calls, journal = [], FakeJournal()
        try:
            s.apply_plan(plan, journal=journal, runner=make_runner(calls, answers=False), sleep=lambda n: None)
        except RuntimeError as error:
            assert 'did not answer' in str(error)
        else:
            raise AssertionError('No answer must raise')
        assert main.read_text() == original and not backup.exists()
        # the safety timer cannot be set: nothing was changed and the journal is closed
        calls, journal = [], FakeJournal()
        try:
            s.apply_plan(plan, journal=journal, runner=make_runner(calls, timer_ok=False), sleep=lambda n: None)
        except RuntimeError as error:
            assert 'safety timer' in str(error)
        else:
            raise AssertionError('No timer must raise')
        assert main.read_text() == original and not backup.exists() and journal.events == [('before', str(main)), ('after', str(main))]
        assert not any(c[0] in ('ifdown', 'ifup') for c in calls)

        # dhcpcd empties /etc/resolv.conf when it stops (found on a Debian VM: only the header was left)
        HEADER = '# Generated by dhcpcd\n# /etc/resolv.conf.head can replace this line\n# /etc/resolv.conf.tail can replace this line\n'

        def dhcpcd(calls, **kw):
            inner = make_runner(calls, **kw)

            def runner(command, **k):
                if [str(c) for c in command] == ['ifdown', 'eth0']:
                    calls.append(['ifdown', 'eth0'])
                    resolv.write_text(HEADER)
                    return result(0)
                return inner(command, **k)
            return runner
        main.write_text(original)
        plan = s.build_plan('ifupdown', *args, interfaces=main)
        resolv.write_text(HEADER + 'nameserver 192.0.2.1\n')
        calls, journal = [], FakeJournal()
        assert s.apply_plan(plan, journal=journal, runner=dhcpcd(calls), sleep=lambda n: None) == 'applied'
        assert resolv.read_text() == HEADER + 'nameserver 192.0.2.1\nnameserver 9.9.9.9\n', resolv.read_text()
        assert journal.events[-2:] == [('after', str(main)), ('after', str(resolv))] and ('before', str(resolv)) in journal.events
        # the same, and the apply fails: resolv.conf is what it was before ifdown
        main.write_text(original)
        plan = s.build_plan('ifupdown', *args, interfaces=main)
        resolv.write_text(HEADER + 'nameserver 192.0.2.1\n')
        calls, journal = [], FakeJournal()
        try:
            s.apply_plan(plan, journal=journal, runner=dhcpcd(calls, answers=False), sleep=lambda n: None)
        except RuntimeError:
            pass
        else:
            raise AssertionError('No answer must raise')
        assert resolv.read_text() == HEADER + 'nameserver 192.0.2.1\n' and main.read_text() == original
        # a resolv.conf that is a link (systemd-resolved) or missing is not touched
        link = base / 'link.conf'
        link.symlink_to(resolv)
        calls, journal = [], FakeJournal()
        main.write_text(original)
        plan = s.build_plan('ifupdown', *args, interfaces=main)
        plan.resolv = link
        assert s.apply_plan(plan, journal=journal, runner=dhcpcd(calls), sleep=lambda n: None) == 'applied'
        assert journal.events == [('before', str(main)), ('after', str(main))]
        main.write_text(original)
        plan = s.build_plan('ifupdown', *args, interfaces=main)
        plan.resolv = base / 'missing.conf'
        calls, journal = [], FakeJournal()
        assert s.apply_plan(plan, journal=journal, runner=make_runner(calls), sleep=lambda n: None) == 'applied'
        assert journal.events == [('before', str(main)), ('after', str(main))] and not (base / 'missing.conf').exists()


patcher.stop()

# --- 5. The two ways in the installation step ---------------------------------------------------------------------------------------------
source = (Path(__file__).resolve().parents[2] / 'src/static_ip.py').read_text()
assert 'DHCP reservation' in source and 'Choice' not in source  # prompts come from interaction.choice
assert 'reserve the address in your router' in source.lower() or 'Reserve this address' in source
print('STATIC IP TEST OK: detection, one file per system, timer armed first, undone on failure, journal rollback')
