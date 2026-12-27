#!/usr/bin/env python3
"""The settings of `mlsk watch`: thresholds, the weekly summary and the upstream DNS (33.4, 35.5 point 5).

`mlsk config show` lists them, `mlsk config set KEY VALUE` changes one. The file `_lab/watch-settings.json`
holds only the values that differ from the defaults and has its own format version (18.2). Everything here
is pure: no prompts and no subprocesses, so the rules are checked offline.

A threshold set always has the same shape. For a value that is bad when it is high (disk, inodes, temperature)
`warning < critical` and `recover < warning`; for a value that is bad when it is low (memory available)
`critical < warning < recover`. The gap between `recover` and `warning` is the hysteresis: a check that went
bad comes back to normal only after it passed `recover`, so a value that hovers around a limit does not
send a message every five minutes.
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
from pathlib import Path

import history_settings

VERSION = 1
FILE = '_lab/watch-settings.json'

WEEKDAYS = ('mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun')
TIME_RE = re.compile(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]')

# key: (default, kind, low, high, what it is)
SETTINGS = {
    'disk.warning': (80, 'int', 1, 100, 'Disk: warn at this percentage used'),
    'disk.critical': (90, 'int', 1, 100, 'Disk: critical at this percentage used'),
    'disk.recover': (75, 'int', 1, 100, 'Disk: back to normal below this percentage'),
    'inodes.warning': (80, 'int', 1, 100, 'Inodes: warn at this percentage used'),
    'inodes.critical': (90, 'int', 1, 100, 'Inodes: critical at this percentage used'),
    'inodes.recover': (75, 'int', 1, 100, 'Inodes: back to normal below this percentage'),
    'temperature.warning': (75, 'int', 30, 120, 'CPU temperature: warn at this many degrees C'),
    'temperature.critical': (82, 'int', 30, 120, 'CPU temperature: critical at this many degrees C'),
    'temperature.recover': (70, 'int', 30, 120, 'CPU temperature: back to normal below this'),
    'memory.warning': (15, 'int', 1, 99, 'Memory: warn below this percentage available'),
    'memory.critical': (7, 'int', 1, 99, 'Memory: critical below this percentage available'),
    'memory.recover': (20, 'int', 1, 99, 'Memory: back to normal above this percentage'),
    'backup.warning': (2, 'int', 1, 60, 'Backup: warn when the last good one is older than this many intervals'),
    'backup.critical': (4, 'int', 1, 60, 'Backup: critical when older than this many intervals'),
    'backup.verify_days': (7, 'int', 0, 60, 'Days between checks of the copies (0 = off)'),
    'backup.test_days': (90, 'int', 0, 720, 'Days until a restore test reminder (0 = off)'),
    'backup.downtime': (15, 'int', 1, 1440, 'Minutes an app may stand still for a backup'),
    'release.check_days': (1, 'int', 0, 30, 'Days between looks for a new version (0 = off)'),
    'certificate.warning': (14, 'int', 1, 90, 'Certificate: warn at this many days left'),
    'certificate.critical': (7, 'int', 1, 90, 'Certificate: critical at this many days left'),
    'tailscale.warning': (30, 'int', 1, 365, 'Tailscale key: warn at this many days left'),
    'tailscale.critical': (7, 'int', 1, 365, 'Tailscale key: critical at this many days left'),
    'time.minutes': (10, 'int', 1, 1440, 'Minutes the clock may be out of sync'),
    'restarts.count': (3, 'int', 2, 50, 'Restarts of one container that are too many ...'),
    'restarts.minutes': (10, 'int', 1, 240, '... within this many minutes'),
    'summary.day': ('sun', 'day', None, None, 'Day (mon, tue, ...)'),
    'summary.time': ('09:00', 'time', None, None, 'Time'),
    'smart.usb': ('off', 'onoff', None, None, 'USB disk health (can disconnect some disks)'),
    'dns.upstream': ('9.9.9.9,149.112.112.112', 'dns', None, None, 'Servers Pi-hole asks'),
}

# The settings that belong together, as `mlsk config show` lists them: the unit and what is measured.
LIMITS = {
    'disk': ('%', 'Disk space used'),
    'inodes': ('%', 'File entries used (inodes)'),
    'temperature': ('°C', 'Processor temperature'),
    'memory': ('%', 'Memory available'),
    'certificate': ('days', 'Time left on the HTTPS certificate'),
    'tailscale': ('days', 'Time left on the Tailscale key'),
    'backup': ('missed', 'Backups missed in a row'),
}

# The other settings, by subject.
GROUPS = (
    ('Backup', ('backup.verify_days', 'backup.test_days', 'backup.downtime')),
    ('Weekly summary', ('summary.day', 'summary.time')),
    ('Server', ('time.minutes', 'restarts.count', 'restarts.minutes', 'smart.usb', 'release.check_days')),
    ('DNS', ('dns.upstream',)),
)

# Sets that must keep their order (checked together, so one `set` cannot leave a set broken).
HIGH_IS_BAD = ('disk', 'inodes', 'temperature')
LOW_IS_BAD = ('memory',)
FALLING_IS_BAD = ('certificate',)  # fewer days left is worse
ASCENDING = ('backup',)


class SettingError(ValueError):
    """A readable reason why a value was refused."""


def defaults() -> dict:
    return {key: spec[0] for key, spec in SETTINGS.items()}


def parse(key: str, text: str):
    """The value for `key` from what the person typed, or SettingError."""
    if key not in SETTINGS:
        raise SettingError(f'Unknown setting: {key}. See them with: mlsk config show')
    default, kind, low, high, _ = SETTINGS[key]
    text = str(text).strip()
    if kind == 'int':
        if not re.fullmatch(r'[0-9]{1,5}', text):
            raise SettingError(f'{key} needs a whole number between {low} and {high}.')
        value = int(text)
        if not low <= value <= high:
            raise SettingError(f'{key} needs a whole number between {low} and {high}.')
        return value
    if kind == 'day':
        names = {'monday': 'mon', 'tuesday': 'tue', 'wednesday': 'wed', 'thursday': 'thu', 'friday': 'fri',
                 'saturday': 'sat', 'sunday': 'sun'}
        day = names.get(text.lower(), text.lower())
        if day not in WEEKDAYS:
            raise SettingError(f'{key} needs a day: ' + ', '.join(WEEKDAYS) + '.')
        return day
    if kind == 'onoff':
        word = {'on': 'on', 'yes': 'on', 'true': 'on', '1': 'on', 'off': 'off', 'no': 'off', 'false': 'off', '0': 'off'}.get(text.lower())
        if word is None:
            raise SettingError(f'{key} needs on or off.')
        return word
    if kind == 'time':
        if not TIME_RE.fullmatch(text):
            raise SettingError(f'{key} needs a time such as 09:30.')
        return text
    if kind == 'dns':
        parts = [part.strip() for part in text.replace(';', ',').split(',') if part.strip()]
        if not 1 <= len(parts) <= 4:
            raise SettingError(f'{key} needs one to four addresses, for example 9.9.9.9,149.112.112.112.')
        try:
            addresses = [str(ipaddress.ip_address(part)) for part in parts]
        except ValueError:
            raise SettingError(f'{key} needs IP addresses, for example 9.9.9.9,149.112.112.112.') from None
        if any(ipaddress.ip_address(a).is_loopback or ipaddress.ip_address(a).is_unspecified for a in addresses):
            raise SettingError(f'{key} must not point to this server itself.')
        return ','.join(addresses)
    raise SettingError('Unknown kind of setting.')  # pragma: no cover


def order_problem(values: dict) -> str | None:
    """Why this set of values would not work, or None. `values` is the complete set."""
    for name in HIGH_IS_BAD:
        warning, critical, recover = (values[f'{name}.{part}'] for part in ('warning', 'critical', 'recover'))
        if not recover < warning < critical:
            return f'{name}: recover ({recover}) must be below warning ({warning}), and warning below critical ({critical}).'
    for name in LOW_IS_BAD:
        warning, critical, recover = (values[f'{name}.{part}'] for part in ('warning', 'critical', 'recover'))
        if not critical < warning < recover:
            return f'{name}: critical ({critical}) must be below warning ({warning}), and warning below recover ({recover}).'
    if not values['certificate.critical'] < values['certificate.warning']:
        return f"certificate: critical ({values['certificate.critical']} days) must be below warning ({values['certificate.warning']} days)."
    if not values['tailscale.critical'] < values['tailscale.warning']:
        return f"tailscale: critical ({values['tailscale.critical']} days) must be below warning ({values['tailscale.warning']} days)."
    if not values['backup.warning'] < values['backup.critical']:
        return f"backup: warning ({values['backup.warning']}) must be below critical ({values['backup.critical']})."
    return None


def path(root) -> Path:
    return Path(root) / FILE


def load(root) -> dict:
    """The complete set: defaults plus what the file changes. A damaged file is reported, never guessed."""
    values = defaults()
    try:
        data = json.loads(path(root).read_text())
    except FileNotFoundError:
        return values
    except (OSError, ValueError):
        raise RuntimeError('The watch settings are damaged. Delete the file and set them again: ' + str(path(root))) from None
    if not isinstance(data, dict) or data.get('version') != VERSION or not isinstance(data.get('values'), dict):
        raise RuntimeError('The watch settings are from another version. Delete the file and set them again: ' + str(path(root)))
    for key, text in data['values'].items():
        if key in SETTINGS:  # a key an older version had is ignored, not carried on
            try:
                values[key] = parse(key, text)
            except SettingError:
                raise RuntimeError(f'The watch setting {key} is damaged. Reset it with: sudo mlsk config set {key} default') from None
    return values


def save(root, values: dict) -> None:
    """Write only the values that differ from the defaults (so a new default reaches everybody who never changed it)."""
    # The upstream DNS lives in Pi-hole's own settings (pihole/.env), which are the truth; it is not stored here.
    changed = {key: value for key, value in values.items()
               if key in SETTINGS and SETTINGS[key][1] != 'dns' and value != SETTINGS[key][0]}
    target, before = path(root), load(root)
    text = json.dumps({'version': VERSION, 'values': changed}, indent=2, sort_keys=True) + '\n'
    temporary = target.with_name('.' + target.name + '.tmp')
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o644)
    with os.fdopen(fd, 'w') as stream:
        stream.write(text)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, target)
    history_settings.checks(root, *({key: item[key] for key in item if SETTINGS[key][1] != 'dns'} for item in (before, {**before, **values})))


def change(values: dict, key: str, text: str) -> dict:
    """The set with one value changed; SettingError when the value or the order of its set is wrong."""
    updated = dict(values)
    updated[key] = parse(key, text)
    problem = order_problem(updated)
    if problem:
        raise SettingError(problem)
    return updated


def rows(values: dict) -> list[tuple[str, str, str, bool]]:
    """(key, value, description, differs from the default) for `mlsk config show`."""
    return [(key, str(values[key]), spec[4], values[key] != spec[0]) for key, spec in SETTINGS.items()]
