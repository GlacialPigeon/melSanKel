"""The settings of the full backup: destinations, schedule, retention and limits (40, 10.2, 43).

`backup-settings.json` has its own format version (18.2). Everything here is pure: no prompts, no
subprocesses, so the rules are checked offline. Three destinations are independent of each other:
a local folder, a Samba share and an SFTP server. Any subset is allowed, also none.
"""
from __future__ import annotations

import datetime
import json
import os
import re
import socket
import plugins
from pathlib import Path, PurePosixPath

VERSION = 3
# Local is built in. The other destinations are the files of src/backup_targets/ (one file each).
_REMOTE_PLUGINS = plugins.load('backup_targets')
REMOTES = tuple(m.ID for m in _REMOTE_PLUGINS)
TARGETS = ('local',) + REMOTES
LABELS = {'local': 'Local folder', **{m.ID: m.LABEL for m in _REMOTE_PLUGINS}}
SHORT_LABELS = {'local': 'Local', **{m.ID: m.SHORT_LABEL for m in _REMOTE_PLUGINS}}
# In the question where the backups go; a name can say more there.
CHOICES = {'local': 'Local folder', **{m.ID: getattr(m, 'CHOICE', m.LABEL) for m in _REMOTE_PLUGINS}}
DEFAULT_RETAIN = {'local': 7, **{m.ID: m.DEFAULT_RETAIN for m in _REMOTE_PLUGINS}}
DEFAULT_TIME = '03:00'
WEEKDAYS = ('mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun')
WEEKDAY_NAMES = {'mon': 'Monday', 'tue': 'Tuesday', 'wed': 'Wednesday', 'thu': 'Thursday',
                 'fri': 'Friday', 'sat': 'Saturday', 'sun': 'Sunday'}
TIME_RE = re.compile(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]')
SIMPLE_CALENDAR = re.compile(r'(?:(Mon|Tue|Wed|Thu|Fri|Sat|Sun) )?\*-\*-\* ((?:[01][0-9]|2[0-3]):[0-5][0-9])(?::00)?')
CALENDAR_RE = re.compile(r'[A-Za-z0-9*,.:/~ \-]{1,80}')
GIB = 1024 ** 3
FOLDER_RE = re.compile(r'[a-z0-9-]+_[0-9a-f]{8}')
# A backup stops every service, Pi-hole included, so it never runs more often than once a day (40.2).
MINIMUM_INTERVAL = 23 * 3600
OLD_FORMAT = ('This installation was made with an older version of melSanKel. Remove it with '
              'bash install.sh uninstall and install again. To read an old backup, use the old version of melSanKel.')


def new_settings(*, local=None, remotes=(), schedule=None, retain=None, limits=None, revision=None) -> dict:
    """A complete settings record. `local` is {'path': ..., 'mount': {...}} or None."""
    chosen = [name for name in TARGETS if name == 'local' and local or name in remotes]
    return {
        'version': VERSION, 'scope': 'full',
        'revision': revision or os.urandom(16).hex(),
        'local': local, 'remotes': [name for name in REMOTES if name in remotes],
        'schedule': schedule or {'every': 'day', 'time': DEFAULT_TIME},
        'retain': {name: int((retain or {}).get(name, DEFAULT_RETAIN[name])) for name in chosen},
        'limits': {name: int((limits or {}).get(name, 0)) for name in chosen},
        'tested': [],
    }


def selected(settings: dict) -> list[str]:
    """The chosen destinations in a fixed order: local first, then the others by their ORDER."""
    names = (['local'] if settings.get('local') else []) + list(settings.get('remotes', []))
    return [name for name in TARGETS if name in names]


def untested(settings: dict) -> list[str]:
    return [name for name in selected(settings) if name not in settings.get('tested', [])]


def validate(data) -> dict:
    """Refuse an old or damaged record instead of guessing (18.2)."""
    if not isinstance(data, dict) or data.get('version') != VERSION:
        raise RuntimeError(OLD_FORMAT)
    if data.get('scope') != 'full' or not isinstance(data.get('remotes'), list):
        raise RuntimeError('The backup settings are damaged. Run: mlsk backup configure')
    unknown = [name for name in data['remotes'] if name not in REMOTES]
    if unknown:
        raise RuntimeError('The backup settings name a destination this version does not have: '
                           + ', '.join(str(name) for name in unknown) + '. Run: mlsk backup configure')
    local = data.get('local')
    if local is not None and not (isinstance(local, dict) and isinstance(local.get('path'), str)
                                  and isinstance(local.get('mount'), dict)):
        raise RuntimeError('The backup settings are damaged. Run: mlsk backup configure')
    schedule = data.get('schedule') or {}
    if schedule.get('every') not in ('day', 'week', 'custom'):
        raise RuntimeError('The backup schedule is damaged. Run: mlsk backup configure')
    for name in selected(data):
        if not isinstance(data.get('retain', {}).get(name), int) or data['retain'][name] < 1:
            raise RuntimeError('The backup retention is damaged. Run: mlsk backup configure')
        if not isinstance(data.get('limits', {}).get(name), int) or data['limits'][name] < 0:
            raise RuntimeError('The backup limit is damaged. Run: mlsk backup configure')
    return data


def load(path: Path) -> dict:
    try:
        return validate(json.loads(Path(path).read_text()))
    except ValueError:
        raise RuntimeError(OLD_FORMAT) from None


def dump(data: dict) -> str:
    return json.dumps(data, indent=2) + '\n'


# --- Destinations -------------------------------------------------------------------------------

def default_local_path(home: str) -> str:
    """The folder offered for the local destination (43.1)."""
    return str(Path(home) / 'melSanKel_backups')


def without_own_folders(path: str) -> str:
    """The folder a person typed, without the folders that melSanKel makes in it: they are added again behind it."""
    found = re.search(rf'(^|/)melSanKel_backups(/{FOLDER_RE.pattern})?/*$', path)
    return path[:found.start()] or found[1] if found else path


def device_folder(hostname: str) -> str:
    """A new name for the folder of this server on a shared destination, for example homeserver_3f9a1c07.

    Several servers can use the same share. Retention, a key rotation and the removal of a destination delete copies, so
    each server has a folder of its own; the random part keeps two servers (or installations) with one name apart.
    """
    name = re.sub(r'[^a-z0-9-]+', '-', hostname.split('.')[0].lower()).strip('-') or 'server'
    return name[:40] + '_' + os.urandom(4).hex()


def own_folder(root) -> str:
    """The folder name of this server, the same on every destination. Made once, then read from the saved settings."""
    lab = Path(root) / '_lab'
    names = []
    for file, read in (('backup-targets.json', lambda data: data.get('folder')),
                       ('backup-settings.json', lambda data: Path((data.get('local') or {}).get('path', '')).name)):
        try:
            names.append(str(read(json.loads((lab / file).read_text()))))
        except (OSError, ValueError, AttributeError, TypeError):
            pass
    return next((name for name in names if FOLDER_RE.fullmatch(name)), None) or device_folder(socket.gethostname())


def check_local_path(raw: str, *, stacks: Path, protected=(), clone_roots=()) -> Path:
    """Return the absolute local folder, or raise ValueError saying what was checked (R14, 10.2).

    `protected` are the paths of application data the folder must not overlap; `clone_roots` the
    checkout of melSanKel itself. A folder inside the stacks folder is allowed (10.2) as long as it
    does not hold application data.
    """
    value = raw.strip()
    if not value:
        raise ValueError('enter the folder on this server where the backups are kept.')
    if '\\' in value or value.startswith('//'):
        raise ValueError('this looks like a network path. A local folder starts with / on this server. '
                         'For a network share choose "Samba share or NAS".')
    if value.startswith('~/') or value == '~':
        value = os.path.expanduser(value)
    if not value.startswith('/'):
        raise ValueError('use the full path of a folder on this server, starting with /, for example /home/you/melSanKel_backups.')
    if '\0' in value or '..' in PurePosixPath(value).parts:
        raise ValueError('the path must not contain .. or special characters.')
    path = Path(os.path.normpath(value))
    stacks = Path(stacks)
    if path.resolve() != path:
        raise ValueError('use a folder without symbolic links.')
    if path == stacks or path in stacks.parents or path == Path('/'):
        raise ValueError('this folder holds the melSanKel data itself. Use a separate folder.')
    for clone in clone_roots:
        clone = Path(clone).resolve()
        if path == clone or clone in path.parents or path in clone.parents:
            raise ValueError('this folder is inside the melSanKel download. Use a folder outside it.')
    for item in protected:
        item = Path(item)
        if path == item or item in path.parents or path in item.parents:
            raise ValueError('this folder overlaps the data of a service. Use a separate folder.')
    return path


def check_samba_share(address: str) -> tuple[str, str, str]:
    """Split //server/share[/folder] into (server, share, folder) or raise ValueError."""
    match = re.fullmatch(r'//([^/\s]+)/([^/]+)(/.*)?', address.strip().replace('\\', '/'))
    if not match or '..' in Path(match.group(2) + (match.group(3) or '')).parts:
        raise ValueError('use //server/share or //server/share/folder, for example //192.168.1.10/backups.')
    return match.group(1), match.group(2), (match.group(3) or '').strip('/')


# --- Schedule -----------------------------------------------------------------------------------

def check_time(value: str) -> str | None:
    return None if TIME_RE.fullmatch(value) else 'use HH:MM, for example 03:00.'


def calendar_for(schedule: dict) -> str:
    """The systemd OnCalendar expression of a schedule."""
    kind = schedule.get('every')
    if kind == 'day':
        if not TIME_RE.fullmatch(schedule.get('time', '')):
            raise ValueError('Invalid backup time')
        return f"*-*-* {schedule['time']}:00"
    if kind == 'week':
        if schedule.get('day') not in WEEKDAYS or not TIME_RE.fullmatch(schedule.get('time', '')):
            raise ValueError('Invalid backup day or time')
        return f"{schedule['day'].capitalize()} *-*-* {schedule['time']}:00"
    if kind == 'custom':
        calendar = schedule.get('calendar', '')
        if not CALENDAR_RE.fullmatch(calendar):
            raise ValueError('Invalid backup schedule')
        return calendar
    raise ValueError('Invalid backup schedule')


def interval_seconds(schedule: dict) -> int:
    """How long between two backups. A custom schedule stores it when it was checked."""
    kind = schedule.get('every')
    if kind == 'day':
        return 86400
    if kind == 'week':
        return 7 * 86400
    value = schedule.get('interval_s')
    if kind == 'custom' and isinstance(value, int) and value >= MINIMUM_INTERVAL:
        return value
    raise ValueError('Invalid backup schedule')


def first_run(schedule: dict, since: float) -> float:
    """When the schedule runs for the first time after `since`, in the time zone of the server."""
    if schedule.get('every') == 'custom':
        return since + interval_seconds(schedule)
    start = datetime.datetime.fromtimestamp(since)
    hour, minute = (int(part) for part in schedule['time'].split(':'))
    step = 7 if schedule['every'] == 'week' else 1
    moment = start.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if step == 7:
        moment += datetime.timedelta(days=(WEEKDAYS.index(schedule['day']) - start.weekday()) % 7)
    if moment <= start:
        moment += datetime.timedelta(days=step)
    return moment.timestamp()


def monitor_seconds(schedule: dict) -> int:
    """The time after which the Uptime Kuma push monitor reports a missing backup: 1.5 intervals (40.2)."""
    return interval_seconds(schedule) * 3 // 2


def spoken(name: str) -> str:
    """The name in the middle of a sentence, after `the`: `local folder`, `Samba share`."""
    return 'local folder' if name == 'local' else LABELS[name]


def _plain(schedule: dict) -> dict:
    """An own expression that means every day or one day a week, as such a schedule: `*-*-* 03:00:00` is every day at 03:00."""
    match = SIMPLE_CALENDAR.fullmatch(schedule.get('calendar', '')) if schedule.get('every') == 'custom' else None
    if not match:
        return schedule
    day, time = match.groups()
    return {'every': 'week', 'day': day.lower(), 'time': time} if day else {'every': 'day', 'time': time}


def short(schedule: dict) -> str:
    """The schedule beside its name: `every day at 03:00`, or the expression of an own one."""
    schedule = _plain(schedule)
    if schedule.get('every') == 'day':
        return f"every day at {schedule['time']}"
    if schedule.get('every') == 'week':
        return f"every {WEEKDAY_NAMES[schedule['day']]} at {schedule['time']}"
    return schedule.get('calendar', '')


def when(schedule: dict) -> str:
    """The schedule inside a sentence: `every day at 03:00`."""
    return ('on the schedule ' if _plain(schedule).get('every') == 'custom' else '') + short(schedule)


def sentence(schedule: dict) -> str:
    """When the backups run, for the end of step 9."""
    return 'Backups run ' + when(schedule)


def custom_interval(output: str) -> int:
    """The shortest gap between runs from `systemd-analyze calendar --iterations=N` (the UTC lines)."""
    import datetime as dt
    found = re.findall(r'\(in UTC\):\s+\S+\s+(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) UTC', output)
    if not found:  # systemd prints no UTC line when the device is on UTC already
        found = re.findall(r'(?:Next elapse|Iter\. #\d+):\s+\S+\s+(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d) UTC', output)
    times = [dt.datetime.strptime(item, '%Y-%m-%d %H:%M:%S') for item in found]
    if len(times) < 2:
        raise ValueError('this schedule runs only once or could not be read. Use a repeating schedule.')
    gaps = [int((b - a).total_seconds()) for a, b in zip(times, times[1:])]
    shortest = min(gaps)
    if shortest < MINIMUM_INTERVAL:
        raise ValueError('a backup stops every service, Pi-hole included, so it can run once a day at most.')
    return shortest


# --- Retention and limits -----------------------------------------------------------------------

def check_copies(value: str) -> str | None:
    try:
        return None if int(value) >= 1 else 'keep at least 1 copy.'
    except ValueError:
        return 'enter a whole number.'


LIMIT_RULE = 'enter a whole number of GiB, 0 means no limit.'


def check_limit(value: str) -> str | None:
    """A limit in GiB; 0 means no limit, like an empty answer when none is set."""
    try:
        return None if int(value) >= 0 else LIMIT_RULE
    except ValueError:
        return LIMIT_RULE


def limit_text(limit_bytes: int) -> str:
    return 'no size limit' if not limit_bytes else f'at most {limit_bytes // GIB} GiB'
