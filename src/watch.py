#!/usr/bin/env python3
"""`mlsk watch`: the host checks (33.4, 36.5). Services are Uptime Kuma's job; this is the device.

A systemd timer runs the checks every five minutes (`melsankel-watch.timer`). The sixteen checks of 33.4 (and the check of applications without a monitor) give
one reading each: ok, warning, critical or info (and `skipped` when a check does not apply to this device).
A message is sent only when the state changes for the worse, again after 24 hours for a critical one that
stays, and when the state is back to normal. The first run only writes the state down and speaks only if
something is wrong. Messages go straight through `notifications.notify`, not through Uptime Kuma, so alarms
work when Kuma does not.

Everything that touches the device goes through `Host`, so the rules are checked offline with a fake host.
The state is `_lab/watch-state.json` (own format version); the Telegram bot reads the open alerts from it.
"""
from __future__ import annotations

import datetime
import json
import os
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

import certificates
import channels
import disk_forecast
import mail_relay
import plugins
import raspberry_pi
import watch_settings
from terminal_format import format_age, format_time

STATE_FILE = '_lab/watch-state.json'
STATE_VERSION = 1
RANK = {'ok': 0, 'info': 1, 'warning': 2, 'critical': 3}
LEVEL = {'warning': 'warning', 'critical': 'critical', 'info': 'info'}
DAY = 86400
REMIND_AFTER = DAY               # a critical state that stays is mentioned again after this long
LOGINS_WAIT = 3600               # so long a new password may wait for its place in Vaultwarden
RESTART_CALM = 30 * 60           # no restart for this long: the loop is over
SMART_FORMAT = 2  # another number: the saved answers have an old text and are read again
SMART_EVERY = 6 * 3600           # the disk is not woken up every five minutes
QUEUE_TRIES = 12                 # a message that could not be delivered is tried again for about an hour
IO_ERROR = re.compile(r'i/o error|blk_update_request|ext4-fs error|mmc\w*: .*(error|timeout)|ata\d+(\.\d+)?: .*(failed|error)',
                      re.IGNORECASE)

# The disk in such a line, without the number of the partition.
DISK_NAME = re.compile(r'\b(sd[a-z]+|vd[a-z]+|nvme\d+n\d+|mmcblk\d+)(?:p?\d+)?\b')

# (warning, critical, recovery) titles per check; a missing warning title falls back to the critical one.
TEXT = {
    'disk': ('The disk is filling up', 'The disk is almost full', 'Disk space is back to normal'),
    'disk-soon': ('The disk will be full soon', 'The disk will be full soon', ''),
    'inodes': ('The disk is running out of file entries', 'The disk has almost no file entries left', 'File entries are back to normal'),
    'temperature': ('The server is running hot', 'The server is overheating', 'Temperature is back to normal'),
    'memory': ('Memory is running low', 'Memory is almost used up', 'Memory is back to normal'),
    'power': ('The power supply was too weak', 'The power supply is too weak', 'The power supply is sufficient again'),
    'heat': ('The server was slowed down by heat', 'The server is slowed down by heat', 'The server is no longer slowed down by heat'),
    'units': ('A system service failed', 'An important system service failed', 'The system services run again'),
    'restarts': ('A container keeps restarting', 'A container keeps restarting', 'Containers are stable again'),
    'io': ('Disk errors in the system log', 'Disk errors in the system log', 'No new disk errors'),
    'backup': ('A backup is overdue', 'A backup is long overdue', 'Backups are back on schedule'),
    'release': ('A new melSanKel release', 'A new melSanKel release', ''),
    'backup-copy': ('A backup copy is not whole', 'A backup copy is damaged', 'Backup copies are whole again'),
    'backup-test': ('A restore test is overdue', 'A restore test is overdue', 'Restore test done'),
    'certificate': ('The certificate expires soon', 'The certificate expires very soon', 'The certificate is valid again'),
    'time': ('The clock is not exact', 'The clock is not exact', 'The clock is exact again'),
    'reboot': ('The server needs a restart', 'The server needs a restart', 'The server was restarted'),
    'tailscale': ('Tailscale is not running', 'Tailscale is not running', 'Tailscale is running again'),
    'address': ('The server address is missing', 'The server address is missing', 'The server address is back'),
    'tailscale-key': ('The Tailscale key expires soon', 'The Tailscale key expires very soon', 'The Tailscale key is valid again'),
    'split-dns': ('Split DNS does not point to this server', 'Split DNS does not point to this server', 'Split DNS points to this server again'),
    'sleep': ('This desktop can go to sleep', 'This desktop can go to sleep', 'Sleep is turned off'),
    'ntfy': ('ntfy does not accept messages', 'ntfy does not accept messages', 'ntfy accepts messages again'),
    'signups': ('Vaultwarden still accepts new accounts', 'Vaultwarden still accepts new accounts', 'Vaultwarden registration is closed'),
    'smart': ('A disk reports first errors', 'A disk is failing', 'The disk reports no errors any more'),
    'wud': ("What's Up Docker was updated", "What's Up Docker was updated", ''),
    'vault-logins': ('New passwords are not in Vaultwarden yet', 'New passwords are not in Vaultwarden yet', 'The new passwords are in Vaultwarden'),
    'mail': ('Mail could not be sent', 'Mail could not be sent', 'No new mail errors'),
    'scans': ('A scan is waiting', 'A scan is waiting', 'No scan is waiting any more'),
    'computers': ('A computer has no new backup', 'A computer has no new backup', 'The computer has a new backup'),
    'computers-space': ('No space for the backups of the computers', 'No space for the backups of the computers', 'The backups of the computers have space again'),
    'people': ('Somebody waits for the shared passwords', 'Somebody waits for the shared passwords', 'Nobody waits for the shared passwords'),
    'apps': ('An application is not healthy', 'An application is not healthy', 'Applications are healthy again'),
}


# The Telegram command that deals with a message, said in the text on channels without buttons (5.7).
COMMAND_FOR = {
    'disk': '/disk', 'disk-soon': '/disk', 'inodes': '/disk', 'certificate': '/cert', 'backup': '/backup_now', 'backup-copy': '/backup', 'wud': '/updates', 'apps': '/apps',
    'units': '/services', 'restarts': '/services', 'tailscale': '/net', 'address': '/net', 'signups': '/signups_close',
    'ntfy': '/net', 'smart': '/watch', 'io': '/watch', 'time': '/watch', 'temperature': '/status', 'memory': '/status',
    'power': '/status', 'heat': '/status', 'reboot': '/status', 'tailscale-key': '/net', 'split-dns': '/net', 'sleep': '/watch',
}


@dataclass
class Reading:
    key: str
    group: str                 # a key of TEXT
    label: str                 # shown by `mlsk watch`
    state: str                 # ok, warning, critical, info or skipped
    detail: str
    url: str | None = None
    recovers_from_critical: bool = False   # critical -> warning already counts as "back" (check 5)
    headline: str | None = None            # a title of its own (the notice of a finished WUD update)
    figure: str | None = None              # the measured value in a few words, for `mlsk watch`
    lines: tuple = ()                      # the answer for `mlsk watch --all`, one value per line; empty: the figure or the detail
    who: tuple = ()                        # whom it is about: somebody new is said, also while the state stays
    advice: str = ''                       # what to do about a warning, on a line of its own below what is wrong

    @property
    def text(self):
        """What is wrong, and below it what to do."""
        return self.detail + ('\n' + self.advice if self.advice and self.state != 'ok' else '')

    @property
    def good(self):
        """The answer of a check that is fine again, as a sentence for a message."""
        return self.detail[:1].upper() + self.detail[1:] + ('' if self.detail.endswith('.') else '.')

    def title(self, kind):
        if self.headline and kind != 'recovery':
            return self.headline
        warning, critical, recovery = TEXT[self.group]
        return {'warning': warning, 'critical': critical, 'info': warning, 'recovery': recovery}[kind]


# --- the thresholds with their hysteresis ------------------------------------------------------------------------------------------------------

def high_state(value, warning, critical, recover, previous):
    if value >= critical:
        return 'critical'
    if value >= warning:
        return 'warning'
    if previous in ('warning', 'critical') and value >= recover:
        return 'warning'  # between "recover" and "warning": it does not flip back yet
    return 'ok'


def low_state(value, warning, critical, recover, previous):
    if value < critical:
        return 'critical'
    if value < warning:
        return 'warning'
    if previous in ('warning', 'critical') and value <= recover:
        return 'warning'
    return 'ok'


# --- the device -------------------------------------------------------------------------------------------------------------------------------

class Host:
    """Everything the checks read from the device. A fake replaces `run`, `read`, `exists`, `fs` and `clock` in tests."""

    def __init__(self, root, channel='ntfy', username=''):
        self.root = Path(root)
        self.channel = channel
        self.username = username

    def clock(self):
        return time.time()

    def server_ip(self):
        """The address of this server in the settings; empty when the device does not know it."""
        return ''

    def address_reserved(self):
        """The router keeps the address for this server; otherwise it is set on the server itself."""
        return False

    def domain(self):
        return ''

    def public_address(self):
        """True when the public DNS leads the domain to this server."""
        return False

    def uses(self, way):
        """True when the services are reached from outside in this way (src/access_ways/)."""
        return False

    def is_root(self):
        return os.geteuid() == 0

    def served_certificate_days(self):
        """How long the certificate that the proxy serves is valid; None when nobody answers."""
        return None

    def run(self, args, timeout=20):
        """(exit code, stdout); 127 when the command is missing, 124 when it took too long."""
        try:
            result = subprocess.run([str(a) for a in args], capture_output=True, text=True, timeout=timeout)
        except FileNotFoundError:
            return 127, ''
        except (OSError, subprocess.TimeoutExpired) as error:
            return (124 if isinstance(error, subprocess.TimeoutExpired) else 126), ''
        return result.returncode, result.stdout

    def read(self, path):
        try:
            return Path(path).read_text()
        except OSError:
            return None

    def exists(self, path):
        return os.path.exists(path)

    def glob(self, directory, pattern):
        try:
            return sorted(str(p) for p in Path(directory).glob(pattern))
        except OSError:
            return []

    def fs(self, path):
        """{'dev', 'used_pct', 'free', 'inode_pct'} of the file system under `path`; inode_pct is None when it has no inode table."""
        stat = os.statvfs(path)
        used = stat.f_blocks - stat.f_bfree
        total = used + stat.f_bavail
        inodes = stat.f_files - stat.f_ffree
        return {'dev': os.stat(path).st_dev, 'used_pct': 100.0 * used / total if total else 0.0,
                'free': stat.f_bavail * stat.f_frsize,
                'inode_pct': 100.0 * inodes / stat.f_files if stat.f_files else None}

    def send(self, level, title, body, url, channel, command=None):
        import notifications
        return notifications.notify(level, title, body, url=url, strict=False, only=channel, command=command).get(channel, 'FAILED')

    def channels(self):
        return [notifier.ID for notifier in channels.chosen(self.channel)]

    def ntfy_token_valid(self):
        import notifications
        return notifications.ntfy_token_valid(self.root)

    def wud_version(self):
        """The version What's Up Docker reports, or None when it does not answer."""
        return None

    def wud_helper(self):
        """None, or (id, running) of the helper container `wud-self-update`."""
        return None

    def updates_pending(self):
        """How many updates What's Up Docker has found, or None when that cannot be read."""
        return None

    def release_tags(self):
        """The text of `git ls-remote --tags` of the public repository, or None when it did not answer (7.3)."""
        import release
        code, out = self.run(['git', 'ls-remote', '--tags', '--refs', release.REPOSITORY], timeout=30)
        return out if code == 0 else None

    def start_backup_verify(self):
        """Read the newest backup copies back in a unit of its own, so a slow download never holds up this run (6.5).
        (started, text): a unit that is still running from the last time counts as started."""
        code, out = self.run(['systemd-run', '--unit=melsankel-backup-verify', '--description=melSanKel: read the backup copies back',
                              '--no-block', '/usr/local/bin/mlsk', 'internal', 'backup-verify'])
        if code == 0 or 'already' in (out or '').lower():
            return True, ''
        return False, '' if code == 127 else 'systemd-run failed'

    def heartbeat(self):
        """Tell the Uptime Kuma push monitor that this run finished (the timer is alive)."""


class Context:
    def __init__(self, host, settings, state, now, readonly=False):
        self.host, self.settings, self.state, self.now = host, settings, state, now
        self.readonly = readonly  # `mlsk watch` only shows: nothing is saved

    def previous(self, key):
        return self.state['checks'].get(key, {}).get('state', 'ok')

    def tracker(self, name):
        return self.state['trackers'].setdefault(name, {})


def new_state():
    return {'version': STATE_VERSION, 'last_run': None, 'last_sent': None, 'last_summary': '', 'checks': {}, 'trackers': {}, 'queue': []}


# --- the sixteen checks ---------------------------------------------------------------------------------------------------------------------

def _gib(size):
    return f'{size / 1024 ** 3:.1f} GiB'


def backup_folder(host) -> tuple[str, str]:
    """(the folder of the backups on this server, where its disk is mounted), or two empty texts."""
    import backup_settings
    try:
        local = backup_settings.load(host.root / '_lab/backup-settings.json').get('local') or {}
    except (OSError, RuntimeError, ValueError):
        return '', ''
    path = local.get('path') or ''
    return path, (local.get('mount') or {}).get('target') or path


def places(host) -> list[tuple[str, str, str]]:
    """(name, folder, where it is mounted) of every disk that can fill up. `data` and `backup` only when they have a disk of their own;
    a backup disk that is not connected is no disk now, the next backup tells about it."""
    folder, mounted = backup_folder(host)
    found, seen = [('system', '/', '/')], set()
    try:
        seen.add(host.fs('/')['dev'])
    except OSError:
        pass
    for name, path, shown in (('data', str(host.root), str(host.root)), ('backup', folder, mounted)):
        try:
            device = host.fs(path)['dev'] if path else None
        except OSError:
            continue
        if device is not None and device not in seen:
            seen.add(device)
            found.append((name, path, shown))
    return found


def check_disk_and_inodes(ctx):
    """1 and 2: the system disk, the data disk and the backup disk (one reading for those on the same file system)."""
    s, host = ctx.settings, ctx.host
    readings = []
    for name, path, shown in places(host):
        label = '/' if name == 'system' else f'{name} disk {shown}'
        advice = 'Keep fewer backups there or use a bigger disk: mlsk backup configure' if name == 'backup' else 'See what can be deleted: mlsk clean --dry-run'
        try:
            usage = host.fs(path)
        except OSError:
            readings.append(Reading('disk-' + name, 'disk', 'Disk ' + label, 'skipped', 'cannot be read'))
            continue
        key = 'disk-' + name
        state = high_state(usage['used_pct'], s['disk.warning'], s['disk.critical'], s['disk.recover'], ctx.previous(key))
        spoken = 'The system disk' if name == 'system' else f'The {name} disk {shown}'
        space = ctx.tracker('space-' + name)
        disk_forecast.note(space, ctx.now, usage['free'])
        # The first backups always grow. Later the old ones are deleted, so that says nothing about the day it is full.
        forecast = disk_forecast.look(space, usage['free']) if name != 'backup' else None
        full = f"{spoken} is {usage['used_pct']:.0f}% full, {_gib(usage['free'])} free."
        growing = disk_forecast.soon(forecast, ctx.previous('disk-soon-' + name) != 'ok')
        grows = f' It grew by about {disk_forecast.size(forecast.per_day)} a day and would be full in {disk_forecast.in_words(forecast.days)}.' if growing else ''
        readings.append(Reading(key, 'disk', 'Disk ' + label, state, full + (grows if state != 'ok' else ''),
                                advice=advice,
                                figure=f"{usage['used_pct']:.0f}% full, {_gib(usage['free'])} free"))
        if forecast:  # a disk that is too full already has its own message, with the same sentence
            readings.append(Reading('disk-soon-' + name, 'disk-soon', 'Growth of the ' + ('system disk' if name == 'system' else label), 'warning' if grows and state == 'ok' else 'ok',
                                    full + grows, advice='See what can be deleted: mlsk clean --dry-run',
                                    figure=f'about {disk_forecast.size(max(0, forecast.per_day))} a day' + (f', full in {disk_forecast.in_words(forecast.days)}' if growing else '')))
        key = 'inodes-' + name
        if usage['inode_pct'] is None:
            readings.append(Reading(key, 'inodes', 'Inodes ' + label, 'skipped', 'this file system has no inode table'))
            continue
        state = high_state(usage['inode_pct'], s['inodes.warning'], s['inodes.critical'], s['inodes.recover'], ctx.previous(key))
        readings.append(Reading(key, 'inodes', 'Inodes ' + label, state, f"{spoken} uses {usage['inode_pct']:.0f}% of its file entries, although it has space left.",
                                advice=advice if name == 'backup' else 'Many small files are the reason, often unused images: mlsk clean --dry-run', lines=(f"{usage['inode_pct']:.0f}% of the file entries used",)))
    return readings


def check_temperature(ctx):
    host, s = ctx.host, ctx.settings
    value = raspberry_pi.temperature(host.run)
    if value is None:
        text = host.read('/sys/class/thermal/thermal_zone0/temp')
        if text and text.strip().isdigit():
            value = int(text.strip()) / 1000
    if value is None:
        return [Reading('temperature', 'temperature', 'CPU temperature', 'skipped', 'no sensor on this server')]
    state = high_state(value, s['temperature.warning'], s['temperature.critical'], s['temperature.recover'], ctx.previous('temperature'))
    return [Reading('temperature', 'temperature', 'CPU temperature', state, f'The processor is at {value:.0f} °C.', advice='Improve the cooling: a heat sink, a fan or an open case.',
                    figure=f"{value:.0f} °C, warning at {s['temperature.warning']} °C")]


def check_memory(ctx):
    text = ctx.host.read('/proc/meminfo') or ''
    values = {m.group(1): int(m.group(2)) for m in re.finditer(r'^(\w+):\s+(\d+)', text, re.M)}
    if not values.get('MemTotal') or 'MemAvailable' not in values:
        return [Reading('memory', 'memory', 'Memory', 'skipped', 'cannot be read')]
    percent = 100.0 * values['MemAvailable'] / values['MemTotal']
    s = ctx.settings
    state = low_state(percent, s['memory.warning'], s['memory.critical'], s['memory.recover'], ctx.previous('memory'))
    return [Reading('memory', 'memory', 'Memory', state,
                    f"{percent:.0f}% of the memory is available ({_gib(values['MemAvailable'] * 1024)} of {_gib(values['MemTotal'] * 1024)}).",
                    advice='See in Beszel which service uses it.',
                    figure=f"{percent:.0f}% available, {_gib(values['MemAvailable'] * 1024)} of {_gib(values['MemTotal'] * 1024)}")]


def check_limits(ctx):
    """5: a weak power supply and heat, Raspberry Pi only. Bits 0 to 3 are "now", bits 16 to 19 "since the start"."""
    rows = (('power', 'Power supply', 'Use the original power supply and a short, good cable.', 'no under-voltage since the last start'),
            ('heat', 'Heat limit', 'Improve the cooling: a heat sink, a fan or an open case.', 'not slowed down by heat since the last start'))
    limits = raspberry_pi.limits(ctx.host.run)
    if limits is None:
        return [Reading(key, key, label, 'skipped', 'this server does not report it') for key, label, _, _ in rows]
    found = []
    for (key, label, advice, fine), now, past in zip(rows, *limits):
        if now:
            state, detail = 'critical', f"Right now: {', '.join(now)}."
        elif past:
            state, detail = 'warning', f"It happened since the last start ({', '.join(past)}), not now."
        else:
            state, detail = 'ok', fine
        found.append(Reading(key, key, label, state, detail, recovers_from_critical=True, advice=advice))
    return found


def _somebody_signing_in(ctx, name):
    """`user@1002.service` is the session of a person. While that person still has to choose a password, the system refuses to start it
    (status 224, PAM), and the next sign-in puts it right. Nothing of the server is broken (finding 123)."""
    return bool(re.fullmatch(r'user@\d+\.service', name)) and ctx.host.run(['systemctl', 'show', '--property=ExecMainStatus', '--value', name])[1].strip() == '224'


def check_units(ctx):
    code, out = ctx.host.run(['systemctl', '--failed', '--no-legend', '--plain', '--no-pager'])
    if code != 0 and not out:
        return [Reading('units', 'units', 'System services', 'skipped', 'systemd does not answer')]
    failed = [name for name in (line.split()[0] for line in out.splitlines() if line.strip()) if not _somebody_signing_in(ctx, name)]
    if not failed:
        return [Reading('units', 'units', 'System services', 'ok', 'none has failed', lines=('none failed',))]
    important = [name for name in failed if name.startswith(('docker', 'containerd', 'melsankel-'))]
    return [Reading('units', 'units', 'System services', 'critical' if important else 'warning',
                    'Failed: ' + ', '.join(failed[:6]) + (' ...' if len(failed) > 6 else '') + '.', advice='See why: systemctl status ' + (important or failed)[0])]


NO_DOCKER = 'Docker does not answer. Right after an installation or a restore, log out of SSH and in again, or run: sudo mlsk watch'


def service_of(root, container):
    """(identifier, name) of the service behind a container: `mlsk-beszel-agent` belongs to Beszel."""
    import app_registry
    known = app_registry.names(root)
    slug = container.removeprefix('mlsk-')
    found = next((item for item in sorted(known, key=len, reverse=True) if slug == item or slug.startswith(item + '-')), slug)
    return found, known.get(found, found)


def check_restarts(ctx):
    """7: a container that restarts again and again. `RestartCount` only counts restarts by Docker's own policy."""
    host, s = ctx.host, ctx.settings
    code, ids = host.run(['docker', 'ps', '-aq', '--filter', 'label=io.melsankel.managed=true'])
    if code != 0:
        return [Reading('restarts', 'restarts', 'Container restarts', 'skipped', NO_DOCKER)]
    code, out = host.run(['docker', 'inspect', '--format', '{{.Name}} {{.RestartCount}}', *ids.split()]) if ids.split() else (0, '')
    counts = {}
    for line in out.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1].isdigit():
            counts[parts[0].lstrip('/')] = int(parts[1])
    track = ctx.tracker('restarts')
    seen = track.setdefault('counts', {})
    events = track.setdefault('events', {})
    now = ctx.now
    for name, count in counts.items():
        before = seen.get(name)
        delta = count - before if before is not None and count >= before else (count if before is not None else 0)
        if before is not None and delta > 0:
            events.setdefault(name, []).extend([now] * min(delta, 50))
        seen[name] = count
    for name in list(seen):
        if name not in counts:
            del seen[name]
    window = s['restarts.minutes'] * 60
    for name in list(events):
        events[name] = [t for t in events[name] if now - t < 3600]
        if not events[name]:
            del events[name]
    looping = {name: len([t for t in times if now - t < window]) for name, times in events.items()}
    looping = {name: n for name, n in looping.items() if n >= s['restarts.count']}
    if looping:
        slug, name = zip(*(service_of(host.root, container) for container in sorted(looping)))
        text = ', '.join(f'{shown} restarted {n} times in {s["restarts.minutes"]} min' for shown, (_, n) in zip(name, sorted(looping.items())))
        return [Reading('restarts', 'restarts', 'Container restarts', 'warning', text + '.', advice='See why: mlsk logs ' + slug[0])]
    recent = [name for name, times in events.items() if now - max(times) < RESTART_CALM]
    if recent and ctx.previous('restarts') == 'warning':
        return [Reading('restarts', 'restarts', 'Container restarts', 'warning',
                        ', '.join(dict.fromkeys(service_of(host.root, name)[1] for name in sorted(recent))) + ' restarted less than 30 minutes ago, it may be over.')]
    return [Reading('restarts', 'restarts', 'Container restarts', 'ok', 'no container restarts in a loop', lines=('none restarts again and again',))]


def _disk_words(track, host) -> dict[str, tuple[str, str]]:
    """{'sda': ('system', 'sda, NVMe31')}. A disk that was seen before keeps its words when it is not connected any more."""
    now = {}
    for role, path, _ in places(host):
        name = DISK_NAME.search(disk_of(host, path))
        if name and name[1] not in now:
            code, model = host.run(['lsblk', '-dno', 'MODEL', '/dev/' + name[1]])
            now[name[1]] = [role, ', '.join(filter(None, (name[1], model.strip() if code == 0 else '')))]
    track['disks'] = {**track.get('disks', {}), **now}
    return track['disks']


def io_error_text(lines, words) -> tuple[str, str]:
    """(what is wrong, what to do) for the lines of the log, one sentence for every disk."""
    counts = {}
    for line in lines:
        name = DISK_NAME.search(line)
        counts[name[1] if name else ''] = counts.get(name[1] if name else '', 0) + 1
    said, roles = [] if counts else ['The system log had disk errors.'], set()
    for name, count in counts.items():
        role, shown = words.get(name, ('', name))
        roles.add(role)
        errors = f"{count} error{'' if count == 1 else 's'}"
        said.append(f"The system log shows {errors} of the {role} disk ({shown})." if role else f'The system log shows {errors} of the disk {name}.' if name
                    else f"The system log shows {count} disk error{'' if count == 1 else 's'}.")
    advice = ('They also appear when it is unplugged while in use. If there are more errors, replace it.' if roles == {'backup'} else
              'Check that you have a backup. If there are more errors, replace the disk.')
    return '\n'.join(said), advice


def check_io_errors(ctx):
    """8: disk errors in the kernel log (SD card or SSD). New lines since the last run are critical for 24 hours."""
    code, out = ctx.host.run(['dmesg'])
    if code != 0:
        return [Reading('io', 'io', 'Disk errors', 'skipped', 'the kernel log cannot be read')]
    lines = [line for line in out.splitlines() if IO_ERROR.search(line)]
    count = len(lines)
    track = ctx.tracker('io')
    if 'count' not in track:
        track['last_new'] = ctx.now if count else None
    elif count > track['count']:
        track['last_new'] = ctx.now
    track['count'] = count
    last = track.get('last_new')
    words = _disk_words(track, ctx.host)
    if last and ctx.now - last < DAY:
        if lines or 'said' not in track:  # after a restart the log is empty, and what it said before is all there is
            track['said'] = io_error_text(lines, words)
        detail, advice = track['said']
        return [Reading('io', 'io', 'Disk errors', 'critical', detail, advice=advice)]
    return [Reading('io', 'io', 'Disk errors', 'ok', 'no new disk errors in the system log in the last 24 hours', lines=('none in the last 24 hours',))]


def _backup_files(host):
    import backup_settings
    try:
        data = backup_settings.load(host.root / '_lab/backup-settings.json')
    except (OSError, RuntimeError, ValueError):
        return None, {}
    try:
        record = json.loads(host.read(host.root / '_lab/backup-result.json') or '{}')
    except ValueError:
        record = {}
    return data, record


FIRST_BACKUP_GRACE = 3600  # seconds after the planned time: the backup itself takes some minutes


def _first_backup(ctx, data):
    """When the first backup of this installation is due: backups count from the moment they were set up here, which a restore does
    again. Until then nothing was missed (the alarm came right after a restore on the Raspberry Pi)."""
    import backup_settings
    try:
        return backup_settings.first_run(data['schedule'], (ctx.host.root / '_lab/backup-key-verified').stat().st_mtime)
    except (OSError, ValueError, KeyError):
        return None


def check_backup(ctx):
    """9: age of the last verified backup against the schedule. No backup on purpose is not an error (10.2)."""
    import backup_settings
    data, record = _backup_files(ctx.host)
    chosen = backup_settings.selected(data) if data else []
    if not chosen:
        return [Reading('backup', 'backup', 'Backup', 'skipped', 'backups are not set up')]
    times = [record.get('last_success', {}).get(name) for name in chosen]
    times = [t for t in times if isinstance(t, (int, float))]
    if not times:
        planned = _first_backup(ctx, data)
        if planned is not None and ctx.now < planned + FIRST_BACKUP_GRACE:
            when = datetime.datetime.fromtimestamp(planned)
            text = f"none yet, the first one is planned for {when.strftime('%H:%M') if planned - ctx.now < DAY else format_time(when)}"
            return [Reading('backup', 'backup', 'Backup', 'ok', text)]
        return [Reading('backup', 'backup', 'Backup', 'warning', 'There is no complete backup yet.', advice='Make one: sudo mlsk backup now')]
    interval = backup_settings.interval_seconds(data['schedule'])
    age = ctx.now - max(times)
    s = ctx.settings
    if age > interval * s['backup.critical']:
        state = 'critical'
    elif age > interval * s['backup.warning']:
        state = 'warning'
    else:
        state = 'ok'
    often = 'every day' if interval == DAY else f'every {interval / DAY:.0f} days'
    return [Reading('backup', 'backup', 'Backup', state, f'The last verified backup was made {format_age(age)} (planned {often}).',
                    advice='Make one now: sudo mlsk backup now',
                    figure=f'{format_age(age)}, planned {often}')]


def check_backup_copies(ctx):
    """6.5: the newest copy of every destination is read back and compared with its checksum every `backup.verify_days`
    (a unit of its own does the reading); every `backup.test_days` a restore test with the key is asked for."""
    import backup_settings, backup_verify
    host, s = ctx.host, ctx.settings
    data, result = _backup_files(host)
    if not (backup_settings.selected(data) if data else []):
        return [Reading('backup-copy', 'backup-copy', 'Backup copies', 'skipped', 'backups are not set up'),
                Reading('backup-test', 'backup-test', 'Restore test', 'skipped', 'backups are not set up')]
    if not any(isinstance(t, (int, float)) for t in result.get('last_success', {}).values()):
        # A new device, or one that was just restored: there is no copy to read back, and the row `Backup` says so already.
        return [Reading('backup-copy', 'backup-copy', 'Backup copies', 'skipped', 'there is no backup of this installation yet'),
                Reading('backup-test', 'backup-test', 'Restore test', 'skipped', 'there is no backup of this installation yet')]
    days = s['backup.verify_days']
    record = backup_verify.load(host.root)
    if days <= 0:
        copies = Reading('backup-copy', 'backup-copy', 'Backup copies', 'skipped', 'the regular check is off (backup.verify_days 0)')
    else:
        problem = ''
        if backup_verify.due(record, ctx.now, days) and not ctx.readonly and getattr(host, 'is_root', lambda: True)():
            started, problem = host.start_backup_verify()
        if problem:
            copies = Reading('backup-copy', 'backup-copy', 'Backup copies', 'warning', 'The copies could not be read back (' + problem + ').', advice='Try it by hand: sudo mlsk backup verify')
        elif not record:
            copies = Reading('backup-copy', 'backup-copy', 'Backup copies', 'ok', 'the first read-back of the copies has been started')
        else:
            state, text, advice = backup_verify.summary(record, ctx.now, days)
            copies = Reading('backup-copy', 'backup-copy', 'Backup copies', state, text, advice=advice, lines=backup_verify.good_lines(record, ctx.now) if state == 'ok' else (),
                             figure=backup_verify.good_short(record, ctx.now) if state == 'ok' else None)
    tested = backup_verify.last_restore_test(host.root)
    state, text, advice = backup_verify.restore_test_reminder(record, tested, ctx.now, s['backup.test_days'])
    return [copies, Reading('backup-test', 'backup-test', 'Restore test', state, text, advice=advice, lines=() if state != 'ok' else (format_age(ctx.now - tested) if tested else 'none yet, the first one is due later',))]


def check_release(ctx):
    """7.3: a newer release of melSanKel exists. Told once per release (the key carries the release); never a warning."""
    import release, release_check
    host, days = ctx.host, ctx.settings['release.check_days']
    if days <= 0:
        return [Reading('release', 'release', 'New release', 'skipped', 'the check is off (release.check_days 0)')]
    record = release_check.load(host.root)
    if release_check.due(record, ctx.now, days) and not ctx.readonly and getattr(host, 'is_root', lambda: True)():
        try:
            record = release_check.refresh(host.root, ctx.now, host.release_tags)
        except OSError:
            pass
    tag = release_check.newer(record)
    if tag is None:
        return [Reading('release', 'release', 'New release', 'ok', f'melSanKel {release.VERSION} is the newest release that is known', lines=(f'{release.VERSION} is the newest known version',))]
    return [Reading('release-' + tag, 'release', 'New release', 'info', release_check.message(tag), url=f'{release.REPOSITORY}/releases/tag/{tag}')]


def check_certificate(ctx):
    host, s = ctx.host, ctx.settings
    paths = certificates.files(host.root, host.glob)
    days = []
    for path in paths:
        code, out = host.run(['openssl', 'x509', '-in', path, '-noout', '-enddate'])
        if code == 0 and '=' in out:
            try:
                expiry = datetime.datetime.strptime(out.strip().split('=', 1)[1], '%b %d %H:%M:%S %Y %Z').replace(tzinfo=datetime.timezone.utc)
            except ValueError:
                continue
            days.append((expiry.timestamp() - ctx.now) / DAY)
    if not days and not getattr(host, 'is_root', lambda: True)():
        # The certificate files belong to root: for any other user they are "missing", which is not true. The proxy shows the
        # certificate it serves to everybody, so it is read there.
        served = host.served_certificate_days()
        if served is None:
            return [Reading('certificate', 'certificate', 'Certificate', 'skipped',
                            'the proxy does not answer, and only root can read the files. Run: sudo mlsk watch')]
        days = [served]
    if not days:
        return [Reading('certificate', 'certificate', 'Certificate', 'warning',
                        'The certificate is missing or cannot be read.', advice='Check it: mlsk cert-check')]
    left = min(days)
    if left <= s['certificate.critical']:
        state = 'critical'
    elif left <= s['certificate.warning']:
        state = 'warning'
    else:
        state = 'ok'
    return [Reading('certificate', 'certificate', 'Certificate', state, f'The certificate expires in {left:.0f} days.', advice='It should have renewed by itself. See why not: mlsk logs nginx-proxy-manager', figure=f'{left:.0f} days left')]


def check_time(ctx):
    code, out = ctx.host.run(['timedatectl', 'show', '-p', 'NTPSynchronized', '--value'])
    answer = out.strip()
    if code != 0 or answer not in ('yes', 'no'):
        return [Reading('time', 'time', 'Clock', 'skipped', 'timedatectl does not answer')]
    track = ctx.tracker('time')
    if answer == 'yes':
        track['since'] = None
        return [Reading('time', 'time', 'Clock', 'ok', 'it is compared with the internet', lines=('in sync',))]
    track['since'] = track.get('since') or ctx.now
    minutes = (ctx.now - track['since']) / 60
    if minutes >= ctx.settings['time.minutes']:
        return [Reading('time', 'time', 'Clock', 'warning', f'The clock has not been compared with the internet for {minutes:.0f} minutes. Certificates and backups depend on it.',
                        advice='Check the internet connection, then: timedatectl status')]
    return [Reading('time', 'time', 'Clock', 'ok', f'not in sync for {minutes:.0f} minutes (a warning follows after {ctx.settings["time.minutes"]})')]


def check_reboot(ctx):
    if ctx.host.exists('/var/run/reboot-required'):
        return [Reading('reboot', 'reboot', 'Restart', 'info', 'It finishes an update of the system.', advice='Do it when it suits you: sudo reboot')]
    return [Reading('reboot', 'reboot', 'Restart', 'ok', 'no restart needed', lines=('not needed',))]


TAILSCALE_STATES = {'NeedsLogin': 'is signed out', 'Stopped': 'is turned off', 'Starting': 'is still starting', 'NeedsMachineAuth': 'waits for your approval'}


def check_tailscale(ctx):
    if not ctx.host.uses('tailscale'):
        return []
    code, out = ctx.host.run(['tailscale', 'status', '--json'])
    if code == 127:
        return [Reading('tailscale', 'tailscale', 'Tailscale', 'critical', 'Tailscale is not installed.', advice='Set it up again: bash install.sh continue')]
    try:
        backend = json.loads(out).get('BackendState', '')
    except ValueError:
        backend = ''
    if backend == 'Running':
        return [Reading('tailscale', 'tailscale', 'Tailscale', 'ok', 'Tailscale is running', lines=('running',))]
    return [Reading('tailscale', 'tailscale', 'Tailscale', 'critical',
                    f'Tailscale {TAILSCALE_STATES.get(backend, "does not answer")}. Away from home you cannot reach your services.', advice='Turn it on: sudo tailscale up')]


ADDRESS_MINUTES = 5  # the time between two runs


def check_address(ctx):
    """3.5: the address saved in the settings is still an address of this server. A cable that is pulled for a moment or a router that
    starts again takes the address away and gives it back, so only the second check in a row is a warning."""
    ip = ctx.host.server_ip()
    if not ip:
        return [Reading('address', 'address', 'Server address', 'skipped', 'the saved address is not known here')]
    code, out = ctx.host.run(['ip', '-4', '-o', 'addr', 'show'])
    if code != 0:
        return [Reading('address', 'address', 'Server address', 'skipped', 'the addresses of this server could not be listed')]
    track = ctx.tracker('address')
    if any(part.startswith(ip + '/') for part in out.split()):
        track['since'] = None
        return [Reading('address', 'address', 'Server address', 'ok', f'{ip} is configured on this server', lines=(ip,))]
    track['since'] = track.get('since') or ctx.now
    minutes = (ctx.now - track['since']) / 60
    if minutes < ADDRESS_MINUTES - 1:  # a timer is never exact
        return [Reading('address', 'address', 'Server address', 'ok', f'{ip} is not there right now (a warning follows after {ADDRESS_MINUTES} minutes)')]
    reserved = ctx.host.address_reserved()
    return [Reading('address', 'address', 'Server address', 'warning',
                    f'This server has not had the address {ip} for {max(minutes, ADDRESS_MINUTES):.0f} minutes, so nothing finds your services.',
                    advice='Check the address reservation in your router, then: sudo reboot' if reserved else
                    'Check the network cable and the router. If they are fine: sudo reboot')]


def key_days(status_json, now):
    """Days until the Tailscale key of this device expires; None when it does not expire or is not known."""
    try:
        expiry = (json.loads(status_json).get('Self') or {}).get('KeyExpiry')
    except ValueError:
        return None
    if not expiry:
        return None
    try:
        when = datetime.datetime.fromisoformat(expiry.replace('Z', '+00:00'))
    except ValueError:
        return None
    return (when.timestamp() - now) / DAY


def check_tailscale_key(ctx):
    """3.6: the key of this device expires (0.6: `tailscale status --json` has Self.KeyExpiry; it is empty when expiry is off)."""
    if not ctx.host.uses('tailscale'):
        return []
    code, out = ctx.host.run(['tailscale', 'status', '--json'])
    if code != 0:
        return [Reading('tailscale-key', 'tailscale-key', 'Tailscale key', 'skipped', 'the Tailscale status could not be read')]
    left = key_days(out, ctx.now)
    if left is None:
        return [Reading('tailscale-key', 'tailscale-key', 'Tailscale key', 'ok', 'the key of this server does not expire', lines=('does not expire',))]
    fix = 'Turn off its key expiry in Tailscale Admin, or sign in again: sudo tailscale up'
    if left <= 0:
        return [Reading('tailscale-key', 'tailscale-key', 'Tailscale key', 'critical', 'The Tailscale key of this server has expired. Away from home you cannot reach your services.', advice=fix)]
    state = 'critical' if left <= ctx.settings['tailscale.critical'] else 'warning' if left <= ctx.settings['tailscale.warning'] else 'ok'
    return [Reading('tailscale-key', 'tailscale-key', 'Tailscale key', state,
                    f'The Tailscale key of this server expires in {left:.0f} days.', advice=fix)]


AFTER_BOOT_SECONDS = 15 * 60  # the timer waits ten minutes after a start of the server (watch-timer.sh)
JUST_STARTED_SECONDS = 5 * 60  # so long the services may still be starting (boot.py starts them one after the other)
BEFORE_RESTART = 'before the restart, the next one follows in a few minutes'


def _uptime() -> float:
    try:
        return float(Path('/proc/uptime').read_text().split()[0])
    except (OSError, ValueError, IndexError):
        return float('inf')


def just_started() -> bool:
    return _uptime() < JUST_STARTED_SECONDS


def waits_after_boot(last: float, now: float, uptime=None) -> bool:
    """The server started a moment ago and the checks have not run since, so an old last run is no fault."""
    up = _uptime() if uptime is None else uptime
    return up < AFTER_BOOT_SECONDS and last < now - up


def minutes_ago(minutes: float) -> str:
    return format_age(minutes * 60)


def split_dns_state(text, domain, ip):
    """'ok', 'wrong' or None (cannot be told) from the text of `tailscale dns status`."""
    section = re.search(r'Split DNS Routes?:(.*?)(?:\n\s*\n|\Z)', text, re.S | re.I)
    if not section or not domain:
        return None
    body = section.group(1)
    if 'none' in body.lower() and domain not in body:
        return 'wrong'
    # Every nameserver of a domain has a line of its own.
    return 'ok' if any(domain in line and ip in re.split(r'[\s,;]+', line) for line in body.splitlines()) else 'wrong'


def check_split_dns(ctx):
    """3.6, 0.4: Split DNS sends your domain to this server. Possible only where `tailscale dns status` lists the routes."""
    if not ctx.host.uses('tailscale'):
        return []
    domain, ip = ctx.host.domain(), ctx.host.server_ip()
    if not domain or not ip:
        return [Reading('split-dns', 'split-dns', 'Split DNS', 'skipped', 'the domain is not known here')]
    if ctx.host.public_address():
        return []  # the domain itself leads to this server, so no device needs it
    code, out = ctx.host.run(['tailscale', 'dns', 'status'])
    if code != 0:
        return [Reading('split-dns', 'split-dns', 'Split DNS', 'skipped', 'this Tailscale version cannot list the Split DNS routes')]
    state = split_dns_state(out, domain, ip)
    if state is None:
        return [Reading('split-dns', 'split-dns', 'Split DNS', 'skipped', 'the Split DNS routes are not shown on this server')]
    if state == 'ok':
        return [Reading('split-dns', 'split-dns', 'Split DNS', 'ok', f'{domain} goes to {ip}')]
    return [Reading('split-dns', 'split-dns', 'Split DNS', 'warning',
                    f'{domain} does not lead to {ip} through Tailscale. Away from home your phone cannot open your services.',
                    advice=f'In Tailscale Admin, under DNS, add the nameserver {ip} for {domain} (Split DNS).')]


def check_sleep(ctx):
    """3.7: a desktop edition that may go to sleep when idle."""
    import host_checks
    message = host_checks.desktop_sleep_warning(ctx.host.run)
    if message is None:
        return [Reading('sleep', 'sleep', 'Sleep', 'ok', 'this is a server edition, or sleep is turned off', lines=('off, or a server edition',))]
    return [Reading('sleep', 'sleep', 'Sleep', 'warning', message, advice=host_checks.SLEEP_ADVICE)]


def check_ntfy(ctx):
    if 'ntfy' not in ctx.host.channels():
        return [Reading('ntfy', 'ntfy', 'ntfy publisher', 'skipped', 'ntfy is not used')]
    if ctx.host.run(['docker', 'ps', '-aq', '--filter', 'label=io.melsankel.managed=true'])[0] != 0:
        return [Reading('ntfy', 'ntfy', 'ntfy publisher', 'skipped', NO_DOCKER)]
    if ctx.host.ntfy_token_valid():
        return [Reading('ntfy', 'ntfy', 'ntfy publisher', 'ok', 'ntfy accepts the publisher token', lines=('accepts messages from melSanKel',))]
    return [Reading('ntfy', 'ntfy', 'ntfy publisher', 'critical',
                    'ntfy refuses the messages of melSanKel, so your phones get none through it.', advice='Repair it: mlsk internal ntfy-init')]


def check_signups(ctx):
    import vault_admin
    until = vault_admin.read_window(ctx.host.root)
    if until is None:
        return [Reading('signups', 'signups', 'Vaultwarden sign-ups', 'skipped', 'no sign-up window is open')]
    if ctx.now >= until:
        return [Reading('signups', 'signups', 'Vaultwarden sign-ups', 'warning',
                        'The time for new accounts is over, but anyone in your network can still create one.', advice='Close it: mlsk vault signups close')]
    return [Reading('signups', 'signups', 'Vaultwarden sign-ups', 'ok',
                    'new accounts are allowed until ' + datetime.datetime.fromtimestamp(until).strftime('%H:%M') + '; the window closes by itself')]


def check_vault_logins(ctx):
    """melSanKel made a new password, and nobody signed in to Vaultwarden to save it there (130)."""
    import app_registry
    import vault_sync
    waiting = vault_sync.not_saved(ctx.host.root, app_registry.names(ctx.host.root))
    late = [name for name, since in waiting.items() if ctx.now - since > LOGINS_WAIT]
    if not late:
        return [Reading('vault-logins', 'vault-logins', 'New passwords', 'ok', 'all are in Vaultwarden' if not waiting else 'made just now: ' + ', '.join(waiting))]
    return [Reading('vault-logins', 'vault-logins', 'New passwords', 'warning', ', '.join(late) + '.', advice='Save them: mlsk vault sync')]


def disk_of(host, path) -> str:
    """The whole disk that holds a folder, such as /dev/sda, or ''."""
    code, out = host.run(['findmnt', '-no', 'SOURCE', '--target', path])
    source = out.strip().splitlines()[0] if code == 0 and out.strip() else ''
    if not source.startswith('/dev/'):
        return ''
    code, parent = host.run(['lsblk', '-no', 'PKNAME', source])
    return '/dev/' + parent.strip().splitlines()[0] if code == 0 and parent.strip() else source


def smart_devices(host):
    """The disks that hold the system and the data: whole-disk device names, SD cards left out."""
    return list(dict.fromkeys(device for device in (disk_of(host, path) for path in ('/', str(host.root))) if device))


def is_usb(host, device):
    """True for a disk on a USB bridge (lsblk TRAN)."""
    code, out = host.run(['lsblk', '-dno', 'TRAN', device])
    return code == 0 and out.strip().lower() == 'usb'


USB_SMART_NOTE = 'off, because it can disconnect some USB disks. Turn it on: sudo mlsk config set smart.usb on'


def read_smart(host, device, usb_allowed=False):
    """('PASSED'|'FAILED'|None, [warning attribute], note). None means this disk has no SMART."""
    if re.match(r'/dev/mmcblk', device):
        return None, [], 'an SD card has no SMART'
    if not usb_allowed and is_usb(host, device):
        return None, [], USB_SMART_NOTE
    for extra in ([], ['-d', 'sat']):
        code, out = host.run(['smartctl', '-H', '-A', *extra, device], timeout=60)
        if code == 127:
            return None, [], 'smartctl is not installed'
        if 'Unknown USB bridge' in out or 'Unavailable' in out and 'SMART support is' in out:
            continue  # a USB bridge: try the SAT mode
        health = re.search(r'overall-health self-assessment test result:\s*(\w+)', out)
        if health:
            bad = []
            for name, label in (('Reallocated_Sector_Ct', 'reallocated sectors'), ('Current_Pending_Sector', 'pending sectors'),
                                ('Offline_Uncorrectable', 'uncorrectable sectors')):
                for line in out.splitlines():
                    if name in line:
                        raw = line.split()[-1] if line.split() else '0'
                        if raw.isdigit() and int(raw) > 0:
                            bad.append(f'{raw} {label}')
            return health.group(1).upper(), bad, ''
    return None, [], 'this disk does not report it'


def check_smart(ctx):
    """16: every six hours; a disk without SMART is skipped quietly (36.5)."""
    track = ctx.tracker('smart')
    if ctx.now - track.get('last', 0) >= SMART_EVERY or 'results' not in track or track.get('format') != SMART_FORMAT:
        results = {}
        for device in smart_devices(ctx.host):
            health, bad, note = read_smart(ctx.host, device, ctx.settings.get('smart.usb') == 'on')
            results[device] = {'health': health, 'bad': bad, 'note': note}
        track['results'], track['last'], track['format'] = results, ctx.now, SMART_FORMAT
    readings = []
    for device, result in track['results'].items():
        key = 'smart-' + device.rsplit('/', 1)[-1]
        label = 'Disk health ' + device
        if result['health'] is None:
            readings.append(Reading(key, 'smart', label, 'skipped', result['note'], lines=tuple(result['note'].split('. '))))
        elif result['health'] == 'FAILED':
            readings.append(Reading(key, 'smart', label, 'critical', f'{device} reports that it is failing.', advice='Make a backup and replace it: sudo mlsk backup now'))
        elif result['bad']:
            readings.append(Reading(key, 'smart', label, 'warning', f"{device} reports {', '.join(result['bad'])}.", advice='It still works. Keep a backup, and replace it when there are more.'))
        else:
            readings.append(Reading(key, 'smart', label, 'ok', f'{device}: the disk reports that it is healthy', lines=('healthy',)))
    return readings or [Reading('smart', 'smart', 'Disk health', 'skipped', 'this disk does not report it')]


def check_wud_update(ctx):
    """WUD updated itself (44.3): one notice, from here when the update was started in the WUD page."""
    import wud_selfupdate
    host = ctx.host
    record = wud_selfupdate.load(host.root)
    new, message = wud_selfupdate.evaluate(record, host.wud_version(), host.wud_helper())
    if message is None:
        if new != record and not ctx.readonly:
            wud_selfupdate.save(host.root, new)
        return [Reading('wud-update', 'wud', 'WUD update', 'ok', 'no update of What\'s Up Docker itself since the last check', lines=('not updated since the last check',))]
    if not ctx.readonly:
        wud_selfupdate.save(host.root, new)
    return [Reading('wud-update', 'wud', 'WUD update', 'info' if message['level'] == 'info' else 'warning', message['body'], headline=message['title'])]


def check_apps(ctx):
    """17: applications from the App Manager that Uptime Kuma does not watch, because they have no web address.

    Those with an address have a monitor that sends the alert. Only applications that were started on purpose count."""
    import app_intent, app_registry
    host = ctx.host
    raw = host.read(host.root / '_lab/apps.json')
    try:
        listed = json.loads(raw) if raw else []
    except ValueError:
        return [Reading('apps', 'apps', 'Applications', 'skipped', 'the list of applications cannot be read')]
    targets = [a for a in listed if app_registry.is_user_app(a) and a.get('deployment') == 'deployed'
               and not (a.get('url') and a.get('integrations', {}).get('kuma'))
               and app_intent.wanted(host.root, a['slug'])]
    if not targets:
        return [Reading('apps', 'apps', 'Applications', 'skipped', 'no application without a monitor is running')]
    import app_health
    problems = []
    for app in targets:
        failure, found = app_health.problems(host.run, app['slug'])
        if failure:
            return [Reading('apps', 'apps', 'Applications', 'skipped', failure)]
        problems.extend(f"{app['name']}: {item}" for item in found)
    if problems:
        named = [a for a in targets if any(p.startswith(a['name'] + ':') for p in problems)]
        link = named[0].get('url') if len(named) == 1 else None  # one app is at fault: the tap opens its address
        return [Reading('apps', 'apps', 'Applications', 'warning', '; '.join(sorted(set(problems))) + '.', advice='See why: mlsk logs ' + named[0]['slug'], url=link or None)]
    return [Reading('apps', 'apps', 'Applications', 'ok', f'{len(targets)} application{"" if len(targets) == 1 else "s"} without a monitor running normally')]


def check_mail(ctx):
    """A service is not told when the mail provider refuses a message (src/mail_relay.py), so it is read from the log of Mailpit."""
    if not mail_relay.saved(ctx.host.root):
        return []
    code, log = ctx.host.run(['sh', '-c', 'docker logs --since 1h mlsk-mailpit 2>&1'])
    if code:
        return [Reading('mail', 'mail', 'Mail', 'skipped', 'Mailpit is not running')]
    why = mail_relay.last_error(log)
    if why == mail_relay.UNCONFIRMED:
        return [Reading('mail', 'mail', 'Mail', 'warning', 'Your mail provider sends only to confirmed addresses, and one of the people has not confirmed theirs yet. '
                        'The message is still in Mailpit.', advice='See who it is: sudo mlsk mail test, then Everybody')]
    if why:
        return [Reading('mail', 'mail', 'Mail', 'warning', f'The mail server did not take a message, {why}. The message is still in Mailpit.', advice='Try it: sudo mlsk mail test')]
    return [Reading('mail', 'mail', 'Mail', 'ok', 'no mail was refused in the last hour', lines=('no mail was refused',))]


def check_services(ctx):
    """What only one service can go wrong with (`watch` in its file)."""
    installed = {entry['slug'] for entry in json.loads(ctx.host.read(ctx.host.root / '_lab/apps.json') or '[]')}
    return [reading for module in plugins.load('services') if hasattr(module, 'watch') and module.ID in installed for reading in module.watch(ctx.host.root, ctx.now, Reading)]


CHECKS = (check_disk_and_inodes, check_temperature, check_memory, check_limits, check_units, check_restarts, check_io_errors,
          check_backup, check_backup_copies, check_release, check_certificate, check_time, check_reboot, check_tailscale, check_address, check_tailscale_key, check_split_dns, check_sleep, check_ntfy, check_signups, check_vault_logins, check_smart, check_wud_update, check_mail, check_services, check_apps)


def collect(ctx):
    """All readings. A check that crashes is one skipped reading, never the end of the run."""
    readings = []
    for function in CHECKS:
        try:
            readings.extend(function(ctx))
        except Exception as error:  # a broken check must not hide the others
            name = function.__name__.replace('check_', '')
            readings.append(Reading('error-' + name, 'units', name, 'skipped', f'the check failed ({error.__class__.__name__})'))
    return readings


# --- the rules against a flood of messages ----------------------------------------------------------------------------------------------------

def step(reading, old, now):
    """(new entry, message or None) for one reading: speak on a change for the worse, remind a critical one, say "back"."""
    previous = old.get('state', 'ok') if old else 'ok'
    new = reading.state
    entry = {'state': new, 'detail': reading.text, 'since': old.get('since', now) if old and previous == new else now,
             'reminded': old.get('reminded', now) if old and previous == new else now}
    if reading.who:
        entry['who'] = list(reading.who)
    message = None
    if new == previous and new != 'ok' and set(reading.who) - set(old.get('who', reading.who)):
        message = (reading.title(new), reading.text, LEVEL[new])
    if new != previous:
        if new == 'ok':
            if previous != 'info' and reading.title('recovery'):
                message = (reading.title('recovery'), reading.good, 'recovery')
        elif RANK[new] > RANK[previous]:
            message = (reading.title(new), reading.text, LEVEL[new])
        elif previous == 'critical' and reading.recovers_from_critical:
            message = (reading.title('recovery'), reading.text, 'recovery')
    elif new == 'critical' and now - entry['reminded'] >= REMIND_AFTER:
        entry['reminded'] = now
        message = (reading.title('critical'), 'Still the case: ' + reading.text, 'critical')
    return entry, message


def apply(readings, state, now):
    """Update the state of every reading; the messages to send. Keys that are gone are dropped; skipped ones are not kept."""
    checks, messages = {}, []
    for reading in readings:
        if reading.state == 'skipped':
            continue
        entry, message = step(reading, state['checks'].get(reading.key), now)
        checks[reading.key] = entry
        if message:
            title, body, level = message
            messages.append({'key': reading.key, 'level': level, 'title': title, 'body': body, 'url': reading.url,
                             'command': COMMAND_FOR.get(reading.group)})
    state['checks'] = checks
    return messages


def deliver(host, messages, state):
    """Send to every selected channel. A message that did not arrive is tried again at the next runs, about an hour."""
    queue = []
    for entry in state.get('queue', []):
        result = host.send(entry['level'], entry['title'], entry['body'], entry.get('url'), entry['channel'], entry.get('command'))
        if result == 'SENT':
            state['last_sent'] = host.clock()
        elif result == 'MUTED':
            continue  # the person asked for quiet; the alert stays visible in /alerts
        elif entry.get('tries', 1) + 1 <= QUEUE_TRIES:
            queue.append(dict(entry, tries=entry.get('tries', 1) + 1))
    for message in messages:
        for channel in host.channels():
            result = host.send(message['level'], message['title'], message['body'], message['url'], channel, message.get('command'))
            if result == 'SENT':
                state['last_sent'] = host.clock()
            elif result != 'MUTED':
                queue.append({'channel': channel, 'level': message['level'], 'title': message['title'], 'body': message['body'],
                              'url': message['url'], 'command': message.get('command'), 'tries': 1})
    state['queue'] = queue


def open_alerts(state):
    """[(key, state, since, detail)] of what is wrong now, worst first (for `/alerts` and the weekly summary)."""
    found = [(key, entry['state'], entry.get('since'), entry.get('detail', ''))
             for key, entry in state.get('checks', {}).items() if entry.get('state') in ('warning', 'critical')]
    return sorted(found, key=lambda item: (-RANK[item[1]], item[0]))


def alert_heading(key, kind):
    """The title of an open alert. The key of one disk or destination begins with its group (`disk-data`)."""
    group = max((name for name in TEXT if key == name or key.startswith(name + '-')), key=len, default=None)
    return TEXT[group][1 if kind == 'critical' else 0] if group else 'A check needs attention'


def alert_title(key, kind):
    """The same inside a sentence."""
    title = alert_heading(key, kind)
    return title if title.split()[0] in ('Vaultwarden', 'Tailscale', 'Split', 'WUD', 'ntfy') else title[0].lower() + title[1:]


# --- the weekly summary -----------------------------------------------------------------------------------------------------------------------

def summary_due(now, state, settings):
    moment = datetime.datetime.fromtimestamp(now)
    week = '%d-W%02d' % moment.isocalendar()[:2]
    if state.get('last_summary') == week:
        return None
    if watch_settings.WEEKDAYS[moment.weekday()] != settings['summary.day']:
        return None
    if moment.strftime('%H:%M') < settings['summary.time']:
        return None
    return week


def summary_text(ctx, readings):
    """What is wrong first, then one value per line: `Disk 61% full`, `Certificate good for 58 days` (31.5 N9)."""
    host, lines = ctx.host, []
    problems = [r for r in readings if r.state in ('warning', 'critical')]
    if problems:
        lines.append('Needs attention: ' + ', '.join(r.label for r in problems[:4]) + (f' and {len(problems) - 4} more' if len(problems) > 4 else ''))
    if any(r.key == 'reboot' and r.state == 'info' for r in readings):
        lines.append('Needs a restart, when it suits you')
    if not lines:
        lines.append('Everything is fine')
    text = host.read('/proc/uptime') or ''
    if text.split():
        try:
            days = float(text.split()[0]) / DAY
            lines.append(f"Running for {days:.0f} day{'' if round(days) == 1 else 's'}")
        except ValueError:
            pass
    disk = next((r for r in readings if r.key == 'disk-data'), None) or next((r for r in readings if r.key == 'disk-system'), None)
    match = re.search(r'(\d+)% full', disk.detail) if disk and disk.state != 'skipped' else None
    if match:
        lines.append(f'Disk {match.group(1)}% full')
    backup = next((r for r in readings if r.key == 'backup'), None)
    lines.append('Backups are not set up' if backup is None or backup.state == 'skipped' else 'Backups are on schedule' if backup.state == 'ok' else 'Backups are overdue')
    pending = host.updates_pending()
    if pending is not None:
        lines.append(f"{pending or 'No'} update{'' if pending == 1 else 's'} available")
    cert = next((r for r in readings if r.key == 'certificate'), None)
    match = re.search(r'in (-?\d+) days', cert.detail) if cert and cert.state != 'skipped' else None
    if match:
        lines.append(f'Certificate good for {match.group(1)} days')
    return '\n'.join(lines)


def facts(readings):
    """Numbers for the Telegram bot's /status, read from the details of the readings."""
    found = {r.key: r for r in readings}
    out = {'disk_pct': None, 'disk_free': '', 'memory_pct': None, 'temperature': None, 'certificate_days': None}
    disk = found.get('disk-data') or found.get('disk-system')
    match = disk and re.search(r'(\d+)% full, ([\d.]+ GiB) free', disk.detail)
    if match:
        out['disk_pct'], out['disk_free'] = float(match.group(1)), match.group(2)
    match = found.get('memory') and re.search(r'^(\d+)% of the memory', found['memory'].detail)
    if match:
        out['memory_pct'] = float(match.group(1))
    match = found.get('temperature') and re.search(r'at (\d+) °C', found['temperature'].detail)
    if match:
        out['temperature'] = float(match.group(1))
    match = found.get('certificate') and re.search(r'in (-?\d+) days', found['certificate'].detail)
    if match:
        out['certificate_days'] = int(match.group(1))
    return out


# --- state file and the run -------------------------------------------------------------------------------------------------------------------

def load_state(root):
    try:
        data = json.loads((Path(root) / STATE_FILE).read_text())
    except (OSError, ValueError):
        return new_state()
    if not isinstance(data, dict) or data.get('version') != STATE_VERSION:
        return new_state()  # no compatibility: the first run writes the state down again
    base = new_state()
    base.update({k: v for k, v in data.items() if k in base})
    return base


def save_state(root, state):
    target = Path(root) / STATE_FILE
    temporary = target.with_name('.' + target.name + '.tmp')
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o644)
    with os.fdopen(fd, 'w') as stream:
        json.dump(state, stream, indent=1, sort_keys=True)
        stream.write('\n')
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, target)


def snapshot(host):
    """(readings, state) for now without saving or sending anything: what `mlsk watch` shows."""
    settings = watch_settings.load(host.root)
    state = load_state(host.root)
    ctx = Context(host, settings, state, host.clock(), readonly=True)
    return collect(ctx), state


def run(host):
    """One timer run: read, speak where the rules say so, remember, tell Kuma that the timer is alive."""
    settings = watch_settings.load(host.root)
    state = load_state(host.root)
    now = host.clock()
    ctx = Context(host, settings, state, now)
    readings = collect(ctx)
    messages = apply(readings, state, now)
    due = summary_due(now, state, settings)
    if due:
        messages.append({'key': 'summary', 'level': 'info', 'title': 'Weekly summary', 'body': summary_text(ctx, readings), 'url': None, 'command': '/status'})
        state['last_summary'] = due
    deliver(host, messages, state)
    state['last_run'] = now
    save_state(host.root, state)
    host.heartbeat()
    return {'readings': readings, 'messages': messages}
