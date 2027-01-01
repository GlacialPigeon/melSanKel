#!/usr/bin/env python3
"""Branch 10: `mlsk watch` (33.4, 36.5) and `mlsk config`.

Offline: no Docker, no systemd, no root. A fake host answers every question the checks ask. Checks
  * the settings: order of the thresholds, damaged files, only changed values stored, the upstream DNS;
  * the sixteen checks with their warning, critical and recovery values (hysteresis included);
  * the rules against a flood of messages: speak on change, remind a critical one after 24 h, say "back",
    first run only speaks when something is wrong, undelivered messages are tried again;
  * the weekly summary, the state file, the heartbeat, the Skipped answer while a backup holds the lock (R10);
  * `mlsk config`, the push monitor file, `mlsk doctor`, the selftest area `Host`, the one retry of the test message;
  * the timer script and the renamed phase (alerts -> watch).
"""
import contextlib
import datetime
import io
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT / 'dev/tests')]
import checks_wait
import watch
import watch_settings
from _sample_config import sample_config

NOW = datetime.datetime(2026, 11, 15, 9, 40).timestamp()  # a Sunday, after the 09:00 of the weekly summary
S = watch_settings.defaults()

# --- 1. The settings ---------------------------------------------------------------------------------------------------------------------------
assert watch_settings.order_problem(S) is None
assert [k for k in S if k.startswith('disk.')] == ['disk.warning', 'disk.critical', 'disk.recover']
assert watch_settings.parse('disk.warning', '85') == 85 and watch_settings.parse('summary.day', 'Monday') == 'mon'
assert watch_settings.parse('summary.time', '07:05') == '07:05'
assert watch_settings.parse('dns.upstream', '1.1.1.1; 1.0.0.1') == '1.1.1.1,1.0.0.1'
assert watch_settings.parse('smart.usb', 'ON') == 'on' and watch_settings.parse('smart.usb', 'no') == 'off' and watch_settings.defaults()['smart.usb'] == 'off'
try:
    watch_settings.parse('smart.usb', 'maybe')
except watch_settings.SettingError:
    pass
else:
    raise AssertionError('smart.usb needs on or off')
for key, bad in (('disk.warning', 'x'), ('disk.warning', '0'), ('disk.warning', '101'), ('disk.warning', '-5'), ('summary.day', 'funday'),
                 ('summary.time', '25:00'), ('dns.upstream', 'dns.example.org'), ('dns.upstream', '127.0.0.1'), ('dns.upstream', ''),
                 ('nothing.here', '1')):
    try:
        watch_settings.parse(key, bad)
    except watch_settings.SettingError as error:
        assert str(error)
    else:
        raise AssertionError((key, bad))
for key, bad in (('disk.warning', '95'), ('disk.recover', '85'), ('memory.warning', '5'), ('memory.recover', '10'),
                 ('certificate.critical', '20'), ('backup.warning', '5')):
    try:
        watch_settings.change(S, key, bad)
    except watch_settings.SettingError as error:
        assert key.split('.')[0] in str(error), error
    else:
        raise AssertionError((key, bad))
assert watch_settings.change(S, 'disk.warning', '85')['disk.warning'] == 85

with tempfile.TemporaryDirectory(prefix='melsankel-watch-') as temp:
    base = Path(temp)
    (base / '_lab').mkdir()
    assert watch_settings.load(base) == S
    changed = watch_settings.change(S, 'disk.warning', '85')
    changed = dict(changed, **{'dns.upstream': '1.1.1.1'})
    watch_settings.save(base, changed)
    stored = json.loads(watch_settings.path(base).read_text())
    assert stored['values'] == {'disk.warning': 85}, 'only changed values, and not the upstream DNS (Pi-hole holds it)'
    assert watch_settings.load(base)['disk.warning'] == 85 and watch_settings.load(base)['disk.critical'] == 90
    watch_settings.path(base).write_text('{not json')
    try:
        watch_settings.load(base)
    except RuntimeError as error:
        assert 'damaged' in str(error)
    else:
        raise AssertionError('a damaged file is reported')
    watch_settings.path(base).write_text(json.dumps({'version': 99, 'values': {}}))
    try:
        watch_settings.load(base)
    except RuntimeError as error:
        assert 'another version' in str(error)
    else:
        raise AssertionError('another version is refused')
    watch_settings.path(base).write_text(json.dumps({'version': 1, 'values': {'disk.warning': 'abc'}}))
    try:
        watch_settings.load(base)
    except RuntimeError as error:
        assert 'disk.warning' in str(error)
    watch_settings.path(base).write_text(json.dumps({'version': 1, 'values': {'old.key': 3}}))
    assert watch_settings.load(base) == S, 'a key of an older version is ignored'

# --- 2. Thresholds with hysteresis ---------------------------------------------------------------------------------------------------------------
assert [watch.high_state(v, 80, 90, 75, 'ok') for v in (50, 79, 80, 89, 90, 99)] == ['ok', 'ok', 'warning', 'warning', 'critical', 'critical']
assert watch.high_state(77, 80, 90, 75, 'warning') == 'warning' and watch.high_state(77, 80, 90, 75, 'ok') == 'ok'
assert watch.high_state(74, 80, 90, 75, 'warning') == 'ok' and watch.high_state(78, 80, 90, 75, 'critical') == 'warning'
assert [watch.low_state(v, 15, 7, 20, 'ok') for v in (50, 15, 14, 7, 6)] == ['ok', 'ok', 'warning', 'warning', 'critical']
assert watch.low_state(18, 15, 7, 20, 'warning') == 'warning' and watch.low_state(21, 15, 7, 20, 'warning') == 'ok'


# --- 3. A fake host ----------------------------------------------------------------------------------------------------------------------------
class Fake(watch.Host):
    def __init__(self, root, channel='ntfy'):
        super().__init__(root, channel)
        self.root_user = True      # the real answer depends on who runs the test (CI runs as a normal user)
        self.now = NOW
        self.answers = {}          # command prefix (tuple) -> (code, output)
        self.files = {}
        self.disks = {'/': dict(dev=1, used_pct=40.0, free=60 * 1024 ** 3, inode_pct=10.0)}
        self.globbed = []
        self.sent = []
        self.failing = set()
        self.beats = 0
        self.token_ok = True
        self.pending = 2

    def clock(self):
        return self.now

    def uses(self, way):
        return way == 'tailscale'

    def is_root(self):
        return self.root_user

    def run(self, args, timeout=20):
        args = [str(a) for a in args]
        best = None
        for prefix, answer in self.answers.items():
            if args[:len(prefix)] == list(prefix) and (best is None or len(prefix) > len(best)):
                best = prefix
        return self.answers[best] if best else (127, '')

    def read(self, path):
        if str(path) in self.files:
            return self.files[str(path)]
        if str(path).startswith(str(self.root)):
            try:
                return Path(path).read_text()
            except OSError:
                return None
        return None

    def exists(self, path):
        return str(path) in self.files

    def glob(self, directory, pattern):
        return list(self.globbed)

    def fs(self, path):
        if str(path) in self.disks:
            return self.disks[str(path)]
        if str(path) == str(self.root):
            return self.disks['/']
        raise OSError('no such disk')

    def send(self, level, title, body, url, channel, command=None):
        self.sent.append((channel, level, title, body))
        return 'FAILED' if channel in self.failing else 'SENT'

    def ntfy_token_valid(self):
        return self.token_ok

    def updates_pending(self):
        return self.pending

    def heartbeat(self):
        self.beats += 1


def healthy(root):
    host = Fake(root)
    host.files['/proc/meminfo'] = 'MemTotal:  8000000 kB\nMemAvailable:  6000000 kB\n'
    host.files['/proc/uptime'] = '1209600.5 100.0\n'
    host.answers[('vcgencmd', 'measure_temp')] = (0, "temp=52.1'C\n")
    host.answers[('vcgencmd', 'get_throttled')] = (0, 'throttled=0x0\n')
    host.answers[('systemctl', '--failed')] = (0, '')
    host.answers[('docker', 'ps')] = (0, '')
    host.answers[('dmesg',)] = (0, '[    1.0] usb 1-1: new high-speed USB device\n')
    host.answers[('timedatectl',)] = (0, 'yes\n')
    host.answers[('tailscale', 'status')] = (0, json.dumps({'BackendState': 'Running'}))
    host.answers[('openssl',)] = (0, 'notAfter=' + datetime.datetime.fromtimestamp(NOW + 58 * 86400, datetime.timezone.utc).strftime('%b %d %H:%M:%S %Y GMT') + '\n')
    host.globbed = ['/x/npm-1/fullchain.pem']
    host.answers[('findmnt',)] = (0, '/dev/mmcblk0p2\n')
    return host


def readings_of(host, state=None, settings=None):
    state = state or watch.new_state()
    ctx = watch.Context(host, settings or S, state, host.clock())
    return {r.key: r for r in watch.collect(ctx)}, state


with tempfile.TemporaryDirectory(prefix='melsankel-watch-') as temp:
    root = Path(temp)
    (root / '_lab').mkdir()
    host = healthy(root)
    found, _ = readings_of(host)
    states = {k: r.state for k, r in found.items()}
    assert states['backup'] == 'skipped' and states['ntfy'] == 'ok' and states['certificate'] == 'ok' and 'tailscale' in states
    assert all(v in ('ok', 'skipped') for v in states.values()), states
    assert not [k for k in states if k.startswith('error-')], 'no check crashed'

    # 1 and 2: disk and inodes; a data disk of its own is a second reading.
    host.disks['/'].update(used_pct=83.0, inode_pct=91.0)
    found, _ = readings_of(host)
    assert found['disk-system'].state == 'warning' and '83% full' in found['disk-system'].detail
    assert found['inodes-system'].state == 'critical'
    host.disks[str(root)] = dict(dev=2, used_pct=95.0, free=2 * 1024 ** 3, inode_pct=None)
    found, _ = readings_of(host)
    assert found['disk-data'].state == 'critical' and found['inodes-data'].state == 'skipped' and 'data disk' in found['disk-data'].label
    del host.disks[str(root)]
    host.disks['/'].update(used_pct=40.0, inode_pct=10.0)
    # A disk of its own for the backups (found on the Raspberry Pi: nobody saw that one fill up).
    import backup_settings
    import server_status
    settings_file, folder = root / '_lab/backup-settings.json', '/mnt/server-backup/homeserver_3f9a1c07'
    settings_file.write_text(backup_settings.dump(backup_settings.new_settings(local={'path': folder, 'mount': {'target': '/mnt/server-backup'}})))
    assert 'disk-backup' not in readings_of(host)[0], 'the disk is not connected: the backup tells about it'
    host.disks[folder] = dict(dev=1, used_pct=40.0, free=60 * 1024 ** 3, inode_pct=10.0)
    assert 'disk-backup' not in readings_of(host)[0], 'the folder is on the system disk'
    host.disks[folder] = dict(dev=3, used_pct=82.0, free=5 * 1024 ** 3, inode_pct=1.0)
    grown = watch.new_state()
    today = datetime.date.fromtimestamp(NOW).toordinal()
    grown['trackers']['space-backup'] = {'days': [[today - 4 + day, (21 - 4 * day) * 1024 ** 3] for day in range(5)]}
    found, _ = readings_of(host, grown)
    assert found['disk-backup'].text == ('The backup disk /mnt/server-backup is 82% full, 5.0 GiB free.\n'
                                         'Keep fewer backups there or use a bigger disk: mlsk backup configure'), found['disk-backup'].text
    assert found['disk-backup'].state == 'warning' and found['disk-system'].state == 'ok' and 'disk-soon-backup' not in found
    assert [(entry['id'], entry['used_percent'], entry['full_in_days']) for entry in server_status.disks(host, grown)] == [('system', 40, None), ('backup', 82, None)]
    del host.disks[folder]
    settings_file.unlink()

    # 3 temperature: vcgencmd first, the kernel sensor next, nothing -> skipped.
    host.answers[('vcgencmd', 'measure_temp')] = (0, "temp=79.0'C\n")
    assert readings_of(host)[0]['temperature'].state == 'warning'
    host.answers[('vcgencmd', 'measure_temp')] = (0, "temp=84.5'C\n")
    assert readings_of(host)[0]['temperature'].state == 'critical'
    del host.answers[('vcgencmd', 'measure_temp')]
    host.files['/sys/class/thermal/thermal_zone0/temp'] = '46000\n'
    assert readings_of(host)[0]['temperature'].state == 'ok'
    del host.files['/sys/class/thermal/thermal_zone0/temp']
    assert readings_of(host)[0]['temperature'].state == 'skipped'
    host.answers[('vcgencmd', 'measure_temp')] = (0, "temp=52.1'C\n")

    # 4 memory.
    host.files['/proc/meminfo'] = 'MemTotal: 1000 kB\nMemAvailable: 120 kB\n'
    assert readings_of(host)[0]['memory'].state == 'warning'
    host.files['/proc/meminfo'] = 'MemTotal: 1000 kB\nMemAvailable: 40 kB\n'
    assert readings_of(host)[0]['memory'].state == 'critical'
    host.files['/proc/meminfo'] = 'MemTotal:  8000000 kB\nMemAvailable:  6000000 kB\n'

    # 5 power supply and heat are told apart: "now" bits are critical, "since the start" bits a warning, not a Pi -> skipped.
    def limits(value):
        host.answers[('vcgencmd', 'get_throttled')] = (0, f'throttled={value}\n') if value else (127, '')
        found = readings_of(host)[0]
        return found['power'], found['heat']
    power, heat = limits('0x80000')  # a Pi 4 without a heat sink: only the temperature limit, some time ago
    assert (power.state, heat.state) == ('ok', 'warning') and 'temperature limit' in heat.detail and 'cooling' in heat.advice
    assert 'power' not in heat.text.lower(), heat.text
    power, heat = limits('0x50005')  # under-voltage slows the processor down too: that is not heat
    assert (power.state, heat.state) == ('critical', 'ok') and 'under-voltage' in power.detail and 'throttled' in power.detail
    assert 'power supply' in power.advice and 'cooling' not in power.text and power.recovers_from_critical
    assert [r.state for r in limits('0x50000')] == ['warning', 'ok']
    assert [r.state for r in limits('0x80008')] == ['ok', 'critical']
    assert [r.state for r in limits('0x60000')] == ['ok', 'warning'], 'slowed down without under-voltage is heat'
    power, heat = limits('0xd0008')  # both: under-voltage earlier, the temperature limit now
    assert (power.state, heat.state) == ('warning', 'critical') and heat.detail.startswith('Right now: temperature limit')
    assert [r.state for r in limits('')] == ['skipped', 'skipped']
    assert [r.state for r in limits('0x0')] == ['ok', 'ok']

    # 6 failed units: any is a warning, docker or melsankel-* is critical.
    host.answers[('systemctl', '--failed')] = (0, 'apt-daily.service loaded failed failed Daily apt\n')
    assert readings_of(host)[0]['units'].state == 'warning'
    host.answers[('systemctl', '--failed')] = (0, 'melsankel-backup.service loaded failed failed Backup\n')
    assert readings_of(host)[0]['units'].state == 'critical'
    # The session of somebody who still has to choose a password is no service of the server (finding 123).
    host.answers[('systemctl', '--failed')] = (0, 'user@1002.service loaded failed failed User Manager for UID 1002\n')
    host.answers[('systemctl', 'show')] = (0, '224\n')
    assert readings_of(host)[0]['units'].state == 'ok'
    host.answers[('systemctl', 'show')] = (0, '1\n')
    assert readings_of(host)[0]['units'].state == 'warning'
    host.answers[('systemctl', '--failed')] = (0, '')

    # 7 restart loop: 3 restarts of one container within 10 minutes; over 30 minutes after the last one.
    host.answers[('docker', 'ps')] = (0, 'abc\n')
    track_state = watch.new_state()
    for minute, count in ((0, 0), (1, 1), (2, 2), (3, 4)):
        host.now = NOW + minute * 60
        host.answers[('docker', 'inspect')] = (0, f'/mlsk-ntfy {count}\n')
        found, track_state = readings_of(host, track_state)
        if minute == 3:
            assert found['restarts'].state == 'warning' and 'ntfy restarted 4 times' in found['restarts'].detail and found['restarts'].advice == 'See why: mlsk logs ntfy', found['restarts']
        else:
            assert found['restarts'].state == 'ok', (minute, found['restarts'])
        track_state['checks']['restarts'] = {'state': found['restarts'].state}
    host.now = NOW + 20 * 60
    found, track_state = readings_of(host, track_state)
    assert found['restarts'].state == 'warning', 'still calming down after 20 minutes'
    host.now = NOW + 45 * 60
    found, track_state = readings_of(host, track_state)
    assert found['restarts'].state == 'ok', 'no restart for 30 minutes'
    host.now = NOW
    host.answers[('docker', 'ps')] = (0, '')

    # 8 disk errors in the kernel log: new lines are critical for 24 hours.
    errors = '[ 5.0] blk_update_request: I/O error, dev mmcblk0, sector 123\n[ 5.1] Buffer I/O error on dev mmcblk0p2\n'
    host.answers[('dmesg',)] = (0, errors)
    io_state = watch.new_state()
    found, io_state = readings_of(host, io_state)
    assert found['io'].state == 'critical', 'the first run speaks because something is wrong'
    host.now = NOW + 3 * 86400
    found, io_state = readings_of(host, io_state)
    assert found['io'].state == 'ok', 'no new lines for 24 hours'
    host.answers[('dmesg',)] = (0, errors + '[ 9.0] blk_update_request: I/O error, dev mmcblk0, sector 999\n')
    found, io_state = readings_of(host, io_state)
    assert found['io'].state == 'critical', 'a new line is critical again'
    host.answers[('dmesg',)] = (0, '')
    found, io_state = readings_of(host, io_state)
    assert found['io'].state == 'critical', 'a smaller log (restart) is a new baseline, not a recovery'
    assert found['io'].detail == 'The system log shows 3 errors of the system disk (mmcblk0).', 'what it said before the restart stays'
    host.now = NOW
    # Which disk it is (found on the Raspberry Pi: two errors of the USB stick sounded like a broken system disk).
    folder = '/mnt/server-backup/homeserver_3f9a1c07'
    settings_file.write_text(backup_settings.dump(backup_settings.new_settings(local={'path': folder, 'mount': {'target': '/mnt/server-backup'}})))
    host.disks[folder] = dict(dev=3, used_pct=2.0, free=5 * 1024 ** 3, inode_pct=1.0)
    host.answers[('findmnt',)] = (0, '/dev/sda2\n')
    host.answers[('findmnt', '-no', 'SOURCE', '--target', folder)] = (0, '/dev/sdb1\n')
    for name, parent, model in (('sda2', 'sda', 'NVMe31'), ('sdb1', 'sdb', 'DataTraveler 3.0')):
        host.answers[('lsblk', '-no', 'PKNAME', '/dev/' + name)] = (0, parent + '\n')
        host.answers[('lsblk', '-dno', 'MODEL', '/dev/' + parent)] = (0, model + '\n')
    unplugged = ('[ 5.0] Buffer I/O error on dev sdb1, logical block 3702784, lost sync page write\n'
                 '[ 5.0] JBD2: I/O error when updating journal superblock for sdb1-8.\n')
    broken = '[ 6.0] EXT4-fs error (device sda2): ext4_find_entry:1683\n'
    host.answers[('dmesg',)] = (0, unplugged)
    found, io_state = readings_of(host, None)
    unplug_text = ('The system log shows 2 errors of the backup disk (sdb, DataTraveler 3.0).\n'
                   'They also appear when it is unplugged while in use. If there are more errors, replace it.')
    assert found['io'].text == unplug_text, found['io'].text
    kept = host.disks.pop(folder)
    assert readings_of(host, io_state)[0]['io'].text == unplug_text, 'also while it is not connected'
    host.answers[('dmesg',)] = (0, '')
    assert readings_of(host, io_state)[0]['io'].text == unplug_text, 'and after a restart'
    host.answers[('dmesg',)] = (0, unplugged + broken)
    assert readings_of(host, io_state)[0]['io'].text == ('The system log shows 2 errors of the backup disk (sdb, DataTraveler 3.0).\n'
        'The system log shows 1 error of the system disk (sda, NVMe31).\nCheck that you have a backup. If there are more errors, replace the disk.')
    host.answers[('dmesg',)] = (0, '[ 7.0] ata1.00: failed command: READ\n[ 7.1] Buffer I/O error on dev sdc1, block 1\n')
    assert readings_of(host)[0]['io'].detail == 'The system log shows 1 disk error.\nThe system log shows 1 error of the disk sdc.'
    settings_file.unlink()
    host.answers = {key: value for key, value in host.answers.items() if key[0] not in ('findmnt', 'lsblk')}
    host.answers[('findmnt',)] = (0, '/dev/mmcblk0p2\n')
    host.answers[('dmesg',)] = (1, '')
    assert readings_of(host)[0]['io'].state == 'skipped'
    host.answers[('dmesg',)] = (0, '')

    # 9 backup age against the interval.
    import backup_settings
    assert readings_of(host)[0]['backup'].state == 'skipped', 'no backup on purpose is not an error (10.2)'
    (root / '_lab/backup-settings.json').write_text(backup_settings.dump(backup_settings.new_settings(local={'path': '/b', 'mount': {}})))
    assert readings_of(host)[0]['backup'].state == 'warning', 'configured but no success recorded'
    # Set up here a moment ago (also by a restore): nothing was missed before the first planned backup had its time.
    marker = root / '_lab/backup-key-verified'
    marker.write_text('verified\n')
    os.utime(marker, (NOW, NOW))
    planned = backup_settings.first_run({'every': 'day', 'time': '03:00'}, NOW)
    kept = host.now
    for moment, state in ((NOW + 60, 'ok'), (planned + 1800, 'ok'), (planned + 3700, 'warning')):
        host.now = moment
        reading = readings_of(host)[0]['backup']
        assert reading.state == state, (moment, reading)
        assert state != 'ok' or reading.detail == 'none yet, the first one is planned for 03:00', reading
    host.now = kept
    marker.unlink()
    for age_days, expected in ((0.5, 'ok'), (1.9, 'ok'), (2.5, 'warning'), (4.5, 'critical')):
        host.files[str(root / '_lab/backup-result.json')] = json.dumps({'last_success': {'local': NOW - age_days * 86400}})
        reading = readings_of(host)[0]['backup']
        assert reading.state == expected, (age_days, reading)
    (root / '_lab/backup-settings.json').unlink()
    assert readings_of(host)[0]['backup'].state == 'skipped'
    host.files.pop(str(root / '_lab/backup-result.json'))

    # 10 certificate.
    for days, expected in ((58, 'ok'), (13, 'warning'), (6, 'critical')):
        host.answers[('openssl',)] = (0, 'notAfter=' + datetime.datetime.fromtimestamp(NOW + days * 86400 + 600, datetime.timezone.utc).strftime('%b %d %H:%M:%S %Y GMT') + '\n')
        assert readings_of(host)[0]['certificate'].state == expected, days
    host.globbed = []
    missing = readings_of(host)[0]['certificate']
    assert missing.state == 'warning' and 'mlsk cert-check' in missing.advice
    # Not root: the files are only readable by root, so they are not "missing" (found on a Pi: `mlsk watch` as the owner warned)
    host.root_user = False
    other = readings_of(host)[0]['certificate']
    assert other.state == 'skipped' and 'sudo mlsk watch' in other.detail
    host.root_user = True
    host.globbed = ['/x/npm-1/fullchain.pem']

    # 11 clock: a warning after 10 minutes without sync, not before.
    host.answers[('timedatectl',)] = (0, 'no\n')
    clock_state = watch.new_state()
    found, clock_state = readings_of(host, clock_state)
    assert found['time'].state == 'ok'
    host.now = NOW + 9 * 60
    assert readings_of(host, clock_state)[0]['time'].state == 'ok'
    host.now = NOW + 11 * 60
    assert readings_of(host, clock_state)[0]['time'].state == 'warning'
    host.answers[('timedatectl',)] = (0, 'yes\n')
    assert readings_of(host, clock_state)[0]['time'].state == 'ok' and clock_state['trackers']['time']['since'] is None
    host.now = NOW

    # 12 restart needed: an information, never an alarm.
    host.files['/var/run/reboot-required'] = ''
    assert readings_of(host)[0]['reboot'].state == 'info'
    del host.files['/var/run/reboot-required']

    # 13 Tailscale.
    host.answers[('tailscale', 'status')] = (0, json.dumps({'BackendState': 'NeedsLogin'}))
    reading = readings_of(host)[0]['tailscale']
    assert reading.state == 'critical' and 'is signed out' in reading.detail and 'sudo tailscale up' in reading.advice
    host.answers[('tailscale', 'status')] = (127, '')
    assert 'not installed' in readings_of(host)[0]['tailscale'].detail
    host.answers[('tailscale', 'status')] = (0, json.dumps({'BackendState': 'Running'}))

    # 14 ntfy publisher token: only when ntfy is a channel.
    host.token_ok = False
    reading = readings_of(host)[0]['ntfy']
    assert reading.state == 'critical' and 'mlsk internal ntfy-init' in reading.advice
    host.channel = 'telegram'
    assert readings_of(host)[0]['ntfy'].state == 'skipped'
    host.channel, host.token_ok = 'ntfy', True

    # 15 sign-up window: nothing without a window; a warning when it ended and is still open.
    assert readings_of(host)[0]['signups'].state == 'skipped'
    (root / '_lab/vault-signups.json').write_text(json.dumps({'opened': int(NOW) - 100, 'until': int(NOW) + 800}))
    assert readings_of(host)[0]['signups'].state == 'ok'
    (root / '_lab/vault-signups.json').write_text(json.dumps({'opened': int(NOW) - 2000, 'until': int(NOW) - 1100}))
    assert readings_of(host)[0]['signups'].state == 'warning'
    (root / '_lab/vault-signups.json').unlink()

    # 16 SMART: an SD card has none; a disk with SMART is read every six hours; USB bridges get -d sat; FAILED is critical.
    host.answers[('findmnt', '-no', 'SOURCE', '--target', '/')] = (0, '/dev/sda2\n')
    host.answers[('findmnt', '-no', 'SOURCE', '--target', str(root))] = (0, '/dev/sda2\n')
    host.answers[('lsblk',)] = (0, 'sda\n')
    ok_text = ('SMART overall-health self-assessment test result: PASSED\n  5 Reallocated_Sector_Ct 0x0033 100 100 010 Pre-fail Always - 0\n'
               '197 Current_Pending_Sector 0x0012 100 100 000 Old_age Always - 0\n')
    host.answers[('smartctl', '-H', '-A', '/dev/sda')] = (0, ok_text)
    smart_state = watch.new_state()
    found, smart_state = readings_of(host, smart_state)
    assert found['smart-sda'].state == 'ok' and list(k for k in found if k.startswith('smart')) == ['smart-sda']
    host.answers[('smartctl', '-H', '-A', '/dev/sda')] = (0, 'SMART overall-health self-assessment test result: FAILED!\n')
    assert readings_of(host, smart_state)[0]['smart-sda'].state == 'ok', 'not read again before six hours have passed'
    host.now = NOW + 6 * 3600 + 5
    found, smart_state = readings_of(host, smart_state)
    assert found['smart-sda'].state == 'critical' and 'failing' in found['smart-sda'].detail
    host.now += 6 * 3600 + 5
    host.answers[('smartctl', '-H', '-A', '/dev/sda')] = (0, ok_text.replace('Always - 0', 'Always - 3', 1))
    found, smart_state = readings_of(host, smart_state)
    assert found['smart-sda'].state == 'warning' and '3 reallocated sectors' in found['smart-sda'].detail
    host.now += 6 * 3600 + 5
    host.answers[('smartctl', '-H', '-A', '/dev/sda')] = (1, 'Unknown USB bridge [0x1234:0x5678]\n')
    host.answers[('smartctl', '-H', '-A', '-d', 'sat', '/dev/sda')] = (0, ok_text)
    assert readings_of(host, smart_state)[0]['smart-sda'].state == 'ok', 'the SAT mode is tried for a USB bridge'
    host.now += 6 * 3600 + 5
    host.answers[('smartctl', '-H', '-A', '-d', 'sat', '/dev/sda')] = (1, 'Unknown USB bridge\n')
    found, smart_state = readings_of(host, smart_state)
    assert found['smart-sda'].state == 'skipped' and 'does not report it' in found['smart-sda'].detail
    # A disk on a USB bridge is not asked for SMART unless the owner turned smart.usb on (found on a Pi 4 booting from a USB SSD:
    # a SMART command made the bridge stop answering and the system disk dropped out).
    asked = []
    original_run = host.run

    def recording(args, timeout=20):
        asked.append([str(a) for a in args])
        return original_run(args, timeout)
    host.run = recording
    host.answers[('lsblk', '-dno', 'TRAN', '/dev/sda')] = (0, 'usb\n')
    host.now += 6 * 3600 + 5
    found, usb_state = readings_of(host, smart_state)
    assert found['smart-sda'].state == 'skipped' and 'mlsk config set smart.usb on' in found['smart-sda'].detail
    assert not any(a[0] == 'smartctl' for a in asked), 'no SMART command may reach a USB disk by default'
    host.now += 6 * 3600 + 5
    host.answers[('smartctl', '-H', '-A', '/dev/sda')] = (0, ok_text)
    found, usb_state = readings_of(host, usb_state, dict(S, **{'smart.usb': 'on'}))
    assert found['smart-sda'].state == 'ok' and any(a[0] == 'smartctl' for a in asked), 'the owner can allow it'
    host.run = original_run
    del host.answers[('lsblk', '-dno', 'TRAN', '/dev/sda')]
    host.now = NOW
    host.answers[('findmnt',)] = (0, '/dev/mmcblk0p2\n')
    host.answers[('lsblk',)] = (0, 'mmcblk0\n')
    for key in list(host.answers):
        if key[:1] == ('findmnt',) and len(key) > 1:
            del host.answers[key]
    found, _ = readings_of(host)
    assert found['smart-mmcblk0'].state == 'skipped' and 'SD card' in found['smart-mmcblk0'].detail

    # A check that crashes is one skipped reading; the rest still run.
    broken = healthy(root)
    broken.files = None
    found, _ = readings_of(broken)
    assert any(k.startswith('error-') and r.state == 'skipped' for k, r in found.items()) and 'tailscale' in found

# --- 4. The rules against a flood of messages ----------------------------------------------------------------------------------------------------
Reading = watch.Reading
bad = Reading('disk-system', 'disk', 'Disk /', 'warning', '/ is 83% full, 12.0 GiB free.')
fine = Reading('disk-system', 'disk', 'Disk /', 'ok', '/ is 50% full, 30.0 GiB free.')
critical = Reading('disk-system', 'disk', 'Disk /', 'critical', '/ is 95% full, 2.0 GiB free.')
state = watch.new_state()
assert watch.apply([fine], state, 100) == [], 'the first run is quiet when all is well'
messages = watch.apply([bad], state, 200)
assert [(m['level'], m['title']) for m in messages] == [('warning', 'The disk is filling up')]
assert watch.apply([bad], state, 500) == [], 'no repeat of a warning'
messages = watch.apply([critical], state, 800)
assert [(m['level'], m['title']) for m in messages] == [('critical', 'The disk is almost full')], 'worse is a new message'
assert watch.apply([critical], state, 800 + 3600) == []
again = watch.apply([critical], state, 800 + 86400 + 5)
assert len(again) == 1 and again[0]['body'].startswith('Still the case: '), 'a critical one is repeated after 24 hours'
assert watch.apply([critical], state, 800 + 86400 + 10) == [], 'and not every run'
messages = watch.apply([bad], state, 900000)
assert messages == [], 'critical -> warning without the recovery flag is quiet'
messages = watch.apply([fine], state, 900100)
assert [(m['level'], m['title']) for m in messages] == [('recovery', 'Disk space is back to normal')]
assert watch.apply([fine], state, 900200) == []
# the first run speaks when something is wrong right away
state = watch.new_state()
assert [m['level'] for m in watch.apply([critical], state, 1)] == ['critical']
# an information appears once and clears silently
info = Reading('reboot', 'reboot', 'Restart', 'info', 'A restart is needed.')
done = Reading('reboot', 'reboot', 'Restart', 'ok', 'no restart needed')
state = watch.new_state()
assert [m['level'] for m in watch.apply([info], state, 1)] == ['info'] and watch.apply([info], state, 2) == []
assert watch.apply([done], state, 3) == []
# check 5: critical -> warning counts as back
state = watch.new_state()
now_bits = Reading('power', 'power', 'Power', 'critical', 'Active now: under-voltage.', recovers_from_critical=True)
past_bits = Reading('power', 'power', 'Power', 'warning', 'It happened before.', recovers_from_critical=True)
watch.apply([now_bits], state, 1)
assert [m['level'] for m in watch.apply([past_bits], state, 2)] == ['recovery']
# skipped readings are not remembered; keys that vanish are dropped
state = watch.new_state()
watch.apply([bad, Reading('x', 'units', 'X', 'skipped', 'n/a')], state, 1)
assert list(state['checks']) == ['disk-system']
watch.apply([], state, 2)
assert state['checks'] == {}
assert [a[:2] for a in watch.open_alerts({'checks': {'a': {'state': 'warning', 'detail': 'd', 'since': 1}, 'b': {'state': 'critical', 'detail': 'e', 'since': 2},
                                                      'c': {'state': 'info'}, 'd': {'state': 'ok'}}})] == [('b', 'critical'), ('a', 'warning')]

# Delivery: one send per channel; a failed one is tried again for about an hour, never doubled when it arrived.
with tempfile.TemporaryDirectory(prefix='melsankel-watch-') as temp:
    host = Fake(Path(temp), channel='both')
    state = watch.new_state()
    message = {'key': 'k', 'level': 'warning', 'title': 'T', 'body': 'B', 'url': None}
    host.failing = {'telegram'}
    watch.deliver(host, [message], state)
    assert [(c, t) for c, _, t, _ in host.sent] == [('ntfy', 'T'), ('telegram', 'T')]
    assert [(e['channel'], e['tries']) for e in state['queue']] == [('telegram', 1)]
    host.sent.clear()
    watch.deliver(host, [], state)
    assert [(c, t) for c, _, t, _ in host.sent] == [('telegram', 'T')] and state['queue'][0]['tries'] == 2
    host.failing = set()
    host.sent.clear()
    watch.deliver(host, [], state)
    assert state['queue'] == [] and len(host.sent) == 1
    watch.deliver(host, [], state)
    assert len(host.sent) == 1, 'delivered once, not again'
    host.failing = {'telegram'}
    state['queue'] = [{'channel': 'telegram', 'level': 'warning', 'title': 'T', 'body': 'B', 'url': None, 'tries': watch.QUEUE_TRIES}]
    watch.deliver(host, [], state)
    assert state['queue'] == [], 'given up after the last try'

# --- 5. The weekly summary -------------------------------------------------------------------------------------------------------------------
assert (S['summary.day'], S['summary.time']) == ('sun', '09:00'), 'Sunday 09:00 (5.5)'
SUNDAY = datetime.datetime(2026, 11, 15, 9, 10).timestamp()
state = watch.new_state()
assert watch.summary_due(SUNDAY, state, S) == '2026-W46'
state['last_summary'] = '2026-W46'
assert watch.summary_due(SUNDAY, state, S) is None
assert watch.summary_due(datetime.datetime(2026, 11, 15, 8, 50).timestamp(), watch.new_state(), S) is None, 'before 09:00'
assert watch.summary_due(datetime.datetime(2026, 11, 9, 9, 40).timestamp(), watch.new_state(), S) is None, 'not Sunday'
assert watch.summary_due(datetime.datetime(2026, 11, 10, 12, 0).timestamp(), watch.new_state(), dict(S, **{'summary.day': 'tue'})) == '2026-W46'

with tempfile.TemporaryDirectory(prefix='melsankel-watch-') as temp:
    root = Path(temp)
    (root / '_lab').mkdir()
    host = healthy(root)
    host.root = root
    (root / '_lab/backup-settings.json').write_text(backup_settings.dump(backup_settings.new_settings(local={'path': '/b', 'mount': {}})))
    host.files[str(root / '_lab/backup-result.json')] = json.dumps({'last_success': {'local': NOW - 3600}})
    host.disks['/'].update(used_pct=61.0)
    result = watch.run(host)
    summary = [m for m in result['messages'] if m['key'] == 'summary']
    assert len(summary) == 1 and summary[0]['level'] == 'info' and summary[0]['title'] == 'Weekly summary'
    assert summary[0]['body'] == 'Everything is fine\nRunning for 14 days\nDisk 61% full\nBackups are on schedule\n2 updates available\nCertificate good for 58 days', summary[0]['body']
    assert host.sent and all(c == 'ntfy' for c, *_ in host.sent) and host.beats == 1
    saved = json.loads((root / watch.STATE_FILE).read_text())
    assert saved['version'] == 1 and saved['last_run'] == NOW and saved['last_summary'] == '2026-W46'
    assert (root / watch.STATE_FILE).stat().st_mode & 0o777 == 0o644
    host.sent.clear()
    result = watch.run(host)
    assert result['messages'] == [] and host.sent == [] and host.beats == 2, 'the second run is quiet, the heartbeat goes on'
    # trouble shows up in the summary and in the open alerts
    host.disks['/'].update(used_pct=97.0)
    host.now = NOW + 7 * 86400
    host.files['/var/run/reboot-required'] = ''
    host.files[str(root / '_lab/backup-result.json')] = json.dumps({'last_success': {'local': host.now - 3600}})
    result = watch.run(host)
    text = [m for m in result['messages'] if m['key'] == 'summary'][0]['body']
    assert text.startswith('Needs attention: Disk /\nNeeds a restart, when it suits you\nRunning for '), text
    assert [m['title'] for m in result['messages'] if m['key'] == 'disk-system'] == ['The disk is almost full']
    assert watch.open_alerts(watch.load_state(root))[0][:2] == ('disk-system', 'critical')
    # another format version is not read: the first run starts again
    (root / watch.STATE_FILE).write_text(json.dumps({'version': 99}))
    assert watch.load_state(root)['checks'] == {}
    (root / watch.STATE_FILE).write_text('{broken')
    assert watch.load_state(root)['checks'] == {}

# --- 6. labctl: the run under the lock, the monitor, mlsk config, doctor, help ---------------------------------------------------------------------
from cli import base as cli_base
from cli import diagnostics as cli_diagnostics
from cli import kuma as cli_kuma
from cli import main as cli_main
from cli import services as cli_services
from cli import settings as cli_settings
from cli import vault as cli_vault
from cli import watching as cli_watching
import backup_manager
import notifications
import watch

with tempfile.TemporaryDirectory(prefix='melsankel-watch-') as temp:
    scratch = Path(temp)
    (scratch / '_lab').mkdir()
    (scratch / 'autokuma/monitors').mkdir(parents=True)
    (scratch / 'pihole').mkdir()
    (scratch / 'pihole/.env').write_text('FTLCONF_dns_upstreams="9.9.9.9;149.112.112.112"\n')
    with patch.object(cli_base, 'ROOT', scratch), patch.object(cli_base, 'require_root'), \
            patch.object(notifications, 'channel', return_value='ntfy'):
        host = cli_watching.WatchHost()
        host.ensure_monitor()
        monitor = json.loads((scratch / 'autokuma/monitors/watch.json').read_text())
        assert monitor['type'] == 'push' and monitor['interval'] == 1200 and len(monitor['push_token']) == 32
        assert monitor['name'] == 'Host checks (mlsk watch)' and monitor['active'] is True
        token = monitor['push_token']
        (scratch / 'autokuma/monitors/watch.json').unlink()
        assert host.token() != token, 'a new file gets a new token'
        host.ensure_monitor()
        again = json.loads((scratch / 'autokuma/monitors/watch.json').read_text())['push_token']
        host.ensure_monitor()
        assert json.loads((scratch / 'autokuma/monitors/watch.json').read_text())['push_token'] == again == host.token(), 'the token stays'
        assert (scratch / 'autokuma/monitors/watch.json').stat().st_mode & 0o777 == 0o644

        # heartbeat: through the Kuma container, quietly when Kuma is not running or the push fails
        pushed = []
        with patch.object(cli_services, 'is_running', return_value=True), patch.object(cli_kuma, '_kuma_push', side_effect=lambda t, m: pushed.append((t, m))):
            host.heartbeat()
        assert pushed == [(again, 'OK')]
        with patch.object(cli_services, 'is_running', return_value=False), patch.object(cli_kuma, '_kuma_push') as push:
            host.heartbeat()
        assert not push.called
        with patch.object(cli_services, 'is_running', return_value=True), patch.object(cli_kuma, '_kuma_push', side_effect=OSError('x')):
            host.heartbeat()

        # R10: while a backup holds the lock the run says so, exits normally and does nothing else.
        class Locked:
            def __enter__(self):
                raise RuntimeError('Another melSanKel maintenance operation is running.')

            def __exit__(self, *args):
                return False
        out = io.StringIO()
        with patch.object(backup_manager, 'operation_lock', return_value=Locked()), patch.object(watch, 'run') as ran, \
                patch.object(cli_vault, 'vault_admin_expire'), patch.object(cli_vault, 'vault_signups_expire') as expire, contextlib.redirect_stdout(out), \
                patch.object(checks_wait, 'FILE', scratch / 'waits'), patch.object(cli_watching, 'WatchHost') as made:
            cli_watching.watch_run()
            assert made.return_value.heartbeat.called and checks_wait.waiting(time.time()), 'the timer is alive'
            assert not checks_wait.waiting(time.time() + 21 * 60)
        assert 'Skipped' in out.getvalue() and not ran.called and not expire.called
        with patch.object(backup_manager, 'operation_lock', return_value=contextlib.nullcontext()), patch.object(watch, 'run') as ran, \
                patch.object(cli_vault, 'vault_admin_expire'), patch.object(cli_vault, 'vault_signups_expire') as expire:
            cli_watching.watch_run()
        assert ran.called and expire.called
        with patch.object(backup_manager, 'operation_lock', return_value=contextlib.nullcontext()), \
                patch.object(watch, 'run', side_effect=RuntimeError('real failure')), patch.object(cli_vault, 'vault_admin_expire'), patch.object(cli_vault, 'vault_signups_expire'):
            try:
                cli_watching.watch_run()
            except RuntimeError as error:
                assert str(error) == 'real failure'
            else:
                raise AssertionError('a real failure still fails the unit')

        # mlsk config
        shown = io.StringIO()
        with contextlib.redirect_stdout(shown):
            cli_settings.config_show()
        text = shown.getvalue()
        assert text.startswith('''
LIMITS
──────

  SETTING      WARNING   CRITICAL  RECOVER  WHAT IS CHECKED
  disk         80 %      90 %      75 %     Disk space used
  inodes       80 %      90 %      75 %     File entries used (inodes)
  temperature  75 °C     82 °C     70 °C    Processor temperature
  memory       15 %      7 %       20 %     Memory available
  certificate  14 days   7 days    -        Time left on the HTTPS certificate
  tailscale    30 days   7 days    -        Time left on the Tailscale key
  backup       2 missed  4 missed  -        Backups missed in a row

  WARNING      you get a message
  CRITICAL     you get an urgent message
  RECOVER      the problem counts as solved
'''.replace('──────', '──────' if '──' in text else '------')) and '80 %*' not in text, text
        assert '    dns.upstream        9.9.9.9          Servers Pi-hole asks\n                        149.112.112.112\n' in text, 'one value per line'
        assert [key for _, keys in watch_settings.GROUPS for key in keys] and set(watch_settings.SETTINGS) == {
            key for _, keys in watch_settings.GROUPS for key in keys} | {key for key in watch_settings.SETTINGS if key.split('.')[0] in watch_settings.LIMITS
                                                                         and key.split('.')[1] in ('warning', 'critical', 'recover')}
        assert 'you changed' not in text and all(len(line) < 80 for line in text.splitlines()), text
        wide = io.StringIO()
        with contextlib.redirect_stdout(wide), patch.dict('os.environ', {'COLUMNS': '200'}):
            cli_settings.config_show()
        assert wide.getvalue() == text, 'no line is broken at 80 columns'
        # the name of a setting is the row and the column, or it stands there whole: none is missing
        for key in watch_settings.SETTINGS:
            name, part = key.split('.')
            assert f'\n  {name} ' in text and part.upper() in text if name in watch_settings.LIMITS and part in ('warning', 'critical', 'recover') else f'\n    {key} ' in text, key
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli_settings.config_set('disk.warning', '85')
            cli_settings.config_set('disk.warning', '85')
        assert [line.split(' ', 3)[3] for line in out.getvalue().splitlines()] == ['disk.warning is 85 % now', 'disk.warning is 85 % already'], out.getvalue()
        assert json.loads(watch_settings.path(scratch).read_text())['values'] == {'disk.warning': 85}
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            try:
                cli_settings.config_set('disk.warnin', '85')
            except SystemExit:
                pass
        assert "There is no setting 'disk.warnin'. Did you mean disk.warning? All settings:" in ' '.join(err.getvalue().split()), err.getvalue()
        shown = io.StringIO()
        with contextlib.redirect_stdout(shown):
            cli_settings.config_show()
        assert '85 %*' in shown.getvalue() and '* is a value you changed.' in shown.getvalue()
        for key, value in (('disk.warning', '95'), ('disk.warning', 'abc'), ('bogus', '1')):
            try:
                with contextlib.redirect_stderr(io.StringIO()):
                    cli_settings.config_set(key, value)
            except SystemExit as error:
                assert error.code not in (0, None)
            else:
                raise AssertionError((key, value))
        assert json.loads(watch_settings.path(scratch).read_text())['values'] == {'disk.warning': 85}, 'a refused value changes nothing'
        with contextlib.redirect_stdout(io.StringIO()) as shown:
            cli_settings.config_set('disk.warning', 'default')
        assert '% now, the default' in shown.getvalue(), shown.getvalue()
        assert json.loads(watch_settings.path(scratch).read_text())['values'] == {}
        # the upstream DNS goes to Pi-hole's own settings and Pi-hole restarts; a failure puts the old servers back
        calls = []
        with patch.object(cli_base, 'compose', side_effect=lambda *a, **k: calls.append(a)), patch.object(backup_manager, 'operation_lock', return_value=contextlib.nullcontext()), \
                contextlib.redirect_stdout(io.StringIO()):
            cli_settings.config_set('dns.upstream', '1.1.1.1, 1.0.0.1')
        assert 'FTLCONF_dns_upstreams="1.1.1.1;1.0.0.1"' in (scratch / 'pihole/.env').read_text() and calls == [('pihole', 'up', '-d', '--pull', 'never')]
        assert not watch_settings.path(scratch).exists() or 'dns.upstream' not in watch_settings.path(scratch).read_text()
        import subprocess

        def fails(*args, **kwargs):
            raise subprocess.CalledProcessError(1, 'docker')
        with patch.object(cli_base, 'compose', side_effect=fails), patch.object(backup_manager, 'operation_lock', return_value=contextlib.nullcontext()):
            try:
                with contextlib.redirect_stderr(io.StringIO()):
                    cli_settings.config_set('dns.upstream', '8.8.8.8')
            except SystemExit:
                pass
            else:
                raise AssertionError('a Pi-hole that does not start is reported')
        assert 'FTLCONF_dns_upstreams="1.1.1.1;1.0.0.1"' in (scratch / 'pihole/.env').read_text(), 'the old servers are back'

        # mlsk watch shows and changes nothing
        quiet = healthy(scratch)
        with patch.object(cli_watching, 'WatchHost', return_value=quiet), contextlib.redirect_stdout(io.StringIO()) as shown:
            cli_watching.watch_show(True)
        everything = shown.getvalue()
        assert 'HOST CHECKS' in everything and 'none yet, it repeats every 5 minutes' in everything
        # every check has a row, below its subject; what was not checked stands at the end, with the reason
        for reading in watch.snapshot(quiet)[0]:
            name = cli_watching.NAMES.get(reading.key, reading.label)
            assert f'    {name} ' in everything if reading.state == 'skipped' else f' {name} ' in everything, (name, everything)
        assert {group for _, groups in cli_watching.SUBJECTS for group in groups} == set(watch.TEXT), 'no check without a subject'
        assert everything.index(' Certificate ') < everything.index(' Tailscale ') < everything.index(' Tailscale key ') < everything.index(' ntfy ') < everything.index(' melSanKel ')
        assert everything.index('  Hardware') < everything.index('  System') < everything.index('  Not checked') < everything.index('  Last run ')

        def short(host):
            with patch.object(cli_watching, 'WatchHost', return_value=host), contextlib.redirect_stdout(io.StringIO()) as out, \
                    patch.dict('os.environ', {'LC_ALL': 'C.UTF-8', 'COLUMNS': '80'}):
                cli_watching.watch_show()
            return out.getvalue()
        text = short(quiet)
        assert '  Disk         40% full, 60.0 GiB free\n' in text and '°C, warning at 75 °C' in text and '✓ All checks are fine' in text, text
        assert '  Last run     none yet, it repeats every 5 minutes\n  Details      mlsk watch --all\n' in text, text
        lines = text.splitlines()
        first = next(index for index, line in enumerate(lines) if line.startswith('  Not checked  '))
        assert lines[first + 1].startswith(' ' * 15) and lines[first + 1][15] != ' ', 'one value per line, below each other'
        state = watch.new_state()
        for moment, wanted in ((time.time(), time.strftime('%H:%M')), (time.time() - 3 * 86400, time.strftime('%Y-%m-%d', time.localtime(time.time() - 3 * 86400)))):
            state['last_run'] = moment
            watch.save_state(scratch, state)
            assert f'  Last run     {wanted}' in short(healthy(scratch)), short(healthy(scratch))
        (scratch / watch.STATE_FILE).unlink()
        # what needs a look comes first, and nothing else hides it
        full = healthy(scratch)
        full.disks['/'] = {**full.disks['/'], 'used_pct': 95.0}
        full.files['/var/run/reboot-required'] = ''
        text = short(full)
        assert text.index('✗ Disk /: The system disk is 95% full') < text.index('Restart: It finishes an update') < text.index('  Disk         95% full'), text
        assert '1 check needs a look.' in text and '✓ All other checks are fine' in text
        # the certificate without root: read from the proxy that serves it, not skipped
        user = healthy(scratch)
        user.root_user, user.globbed = False, []
        user.served_certificate_days = lambda: 89.2
        assert '  Certificate  89 days left\n' in short(user), short(user)
        user.served_certificate_days = lambda: 3.0
        assert '✗ Certificate: The certificate expires in 3 days.' in short(user)
        assert not (scratch / watch.STATE_FILE).exists() and quiet.sent == [] and quiet.beats == 0

        # mlsk doctor rows
        assert 'have not run yet' in str(cli_diagnostics._checks_part().rows)
        state = watch.new_state()
        state.update(last_run=time.time() - 120, checks={'disk-system': {'state': 'warning', 'detail': 'd', 'since': 1}},
                     trackers={'smart': {'results': {'/dev/mmcblk0': {'health': None, 'bad': [], 'note': 'an SD card has no SMART'}}}})
        watch.save_state(scratch, state)
        assert cli_diagnostics._checks_part().rows == [
            ('OK', 'Last run', '2 min ago'), ('WARNING', 'Open alert', 'd'),
            ('SKIPPED', 'Disk health /dev/mmcblk0', 'an SD card has no SMART', ('an SD card has no SMART',))]
        # After a start the timer waits ten minutes: an old last run is no fault then (found on the Raspberry Pi 26. 12. 2026).
        state.update(last_run=time.time() - 34 * 60, checks={})
        watch.save_state(scratch, state)
        for uptime, level in ((180, 'OK'), (3600, 'WARNING')):
            with patch.object(watch, '_uptime', lambda up=uptime: up):
                assert cli_diagnostics._checks_part().rows[0][0] == level, uptime
        with patch.object(watch, '_uptime', lambda: 180):
            assert cli_diagnostics._checks_part().rows[0][1:] == ('Last run', 'before the restart, the next one follows in a few minutes')

    helped = io.StringIO()
    with contextlib.redirect_stdout(helped):
        cli_main.help_all()
    for row in ('mlsk watch', 'mlsk config show', 'sudo mlsk config set KEY VALUE', 'NOTIFICATIONS AND CHECKS'):
        assert row in helped.getvalue(), row
    assert 'alerts-check' not in helped.getvalue() and 'watch-run' not in helped.getvalue()

# --- 7. selftest: area Host, one more try for the test message --------------------------------------------------------------------------------------
import selftest

with tempfile.TemporaryDirectory(prefix='melsankel-watch-') as temp:
    stacks = Path(temp)
    (stacks / '_lab').mkdir()
    ctx = selftest.Context(sample_config(), stacks, clock=lambda: NOW)
    assert selftest.host_check(ctx).status == 'SKIPPED'
    state = watch.new_state()
    state['last_run'] = NOW - 120
    watch.save_state(stacks, state)
    assert [(r.name, r.status) for r in selftest.host_check(ctx)] == [('timer', 'PASS'), ('checks', 'PASS')]
    state['last_run'] = NOW - 3600
    state['checks'] = {'disk-system': {'state': 'critical', 'detail': 'x', 'since': 1}}
    watch.save_state(stacks, state)
    with patch.object(watch, '_uptime', lambda: 180):
        assert [(r.name, r.status) for r in selftest.host_check(ctx)] == [('timer', 'PASS'), ('checks', 'FAIL')], 'an open alert still counts'
    assert not watch.waits_after_boot(NOW - 100, NOW, 180), 'they ran since the start'
    with patch.object(watch, '_uptime', lambda: 86400):
        results = selftest.host_check(ctx)
    assert [(r.name, r.status) for r in results] == [('timer', 'FAIL'), ('checks', 'FAIL')]
    assert '1 h ago' in results[0].detail and results[1].detail == 'the disk is almost full. See: mlsk watch', results

    tries = []

    def late(level, title, body, only):
        tries.append(only)
        return {only: 'SENT' if len([t for t in tries if t == only]) > 1 else 'FAILED'}
    config = sample_config()
    config['notifications'] = {'channel': 'telegram'}
    ctx = selftest.Context(config, stacks, notify=late, sleep=lambda s: None)
    ctx.notify_enabled = True
    results = selftest.notification_check(ctx)
    assert tries == ['telegram'] * 5 and [r.status for r in results] == ['PASS'] * 4, tries  # the first needed a second try, the others did not
    assert 'second try' in results[0].detail and results[1].detail == 'sent'
    assert [r.name for r in results] == ['telegram info', 'telegram recovery', 'telegram warning', 'telegram critical']
    tries.clear()
    ctx = selftest.Context(config, stacks, notify=lambda *a: {'telegram': 'FAILED'}, sleep=lambda s: None)
    ctx.notify_enabled = True
    results = selftest.notification_check(ctx)
    assert [r.status for r in results] == ['FAIL'] and 'two tries' in results[0].detail and 'slowly' in results[0].detail, 'a broken channel is tried once, not four times'

# --- 8. The timer and the renamed phase ----------------------------------------------------------------------------------------------------------
script = (ROOT / 'scripts/watch-timer.sh').read_text()
assert not (ROOT / 'scripts/alerts-timer.sh').exists()
assert 'ExecStart=/usr/local/bin/mlsk internal watch-run' in script and 'OnUnitActiveSec=5min' in script
assert 'melsankel-watch.timer' in script and 'complete watch-timer' in script and 'alerts' not in script
sources = ''.join(p.read_text() for p in [*(ROOT / 'src').glob('*.py'), *(ROOT / 'scripts').glob('*.sh')])
for old in ('alerts-timer', 'melsankel-alerts', "'alerts-check'", 'alert-state.json', 'notifications.check('):
    assert old not in sources, old
system = (ROOT / 'scripts/system.sh').read_text()
assert 'smartmontools' in system
# the packages are installed with services held back, and the hold is gone before Docker and the rest are installed
hold, install, release = (system.index(x) for x in ("printf '#!/bin/sh\\nexit 101\\n'", 'package_install "$package_label"', 'rm -f "$policy_rc"; trap - EXIT'))
assert hold < install < release < system.index("Docker's official repository"), 'policy-rc.d must wrap only the base packages'
assert '[[ ! -e $policy_rc ]]' in system, 'an existing policy-rc.d is never replaced'

print('WATCH OK: settings, sixteen checks with hysteresis, flood rules, queue, summary, R10, monitor, config, doctor, selftest')
