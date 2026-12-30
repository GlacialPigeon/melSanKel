"""How long each part of the backup keeps its services stopped, estimated before anything stops (4.4, D21).

The estimate is the size of a group divided by the copy speed that the last backup measured, plus the time that the
same group needed to stop and start. What was not measured yet (no earlier backup, a new application, too little data
for a speed) uses cautious fixed values, and the text says so. Nothing here reads files or talks to Docker: it works on numbers, so the rules are tested offline.
"""
from __future__ import annotations

from terminal_format import format_duration

MIB = 1024 ** 2
GIB = 1024 ** 3
DEFAULT_SPEED = 20 * MIB  # bytes per second, a slow SD card or USB disk with compression and encryption
CORE_OVERHEAD = 180  # seconds to stop and start all core services and see them healthy again (measured on a test VM: 160)
APP_OVERHEAD = 30  # the same for one application
MIN_MEASURE = 100 * MIB  # less data than this says nothing about the speed of a big copy


def _measured_groups(previous: dict) -> list[dict]:
    """The groups of the last backup that recorded the copy (`copy_s`) apart from the whole stop (`stopped_s`)."""
    return [group for group in (previous or {}).get('groups') or []
            if isinstance(group.get('size'), int) and isinstance(group.get('stopped_s'), (int, float)) and isinstance(group.get('copy_s'), (int, float))]


def speed(previous: dict) -> tuple[float, bool]:
    """(bytes per second, measured). Only the copy counts, never the stop and the start of the services."""
    groups = _measured_groups(previous)
    size = sum(group['size'] for group in groups)
    if size < MIN_MEASURE:
        return DEFAULT_SPEED, False
    return max(MIB, size / max(1.0, sum(group['copy_s'] for group in groups))), True


def overhead(group: dict, previous: dict) -> float:
    """Seconds to stop and start this group: what the last backup needed for it, else a fixed value."""
    for earlier in _measured_groups(previous):
        if earlier.get('name') == group['name']:
            return max(0.0, earlier['stopped_s'] - earlier['copy_s'])
    return CORE_OVERHEAD if group['name'] == 'core' else APP_OVERHEAD


def estimate(groups: list[dict], previous: dict) -> dict:
    """{'groups': [{name, slugs, size, seconds}], 'speed': B/s, 'measured': bool, 'small': bool}. `groups` come from backup_groups."""
    rate, measured = speed(previous)
    items = [{'name': group['name'], 'slugs': list(group['slugs']), 'names': list(group.get('names') or group['slugs']), 'size': group['size'],
              'apart': bool(group.get('apart')), 'seconds': round(overhead(group, previous) + group['size'] / rate)} for group in groups]
    return {'groups': items, 'speed': rate, 'measured': measured, 'small': not measured and bool(_measured_groups(previous))}


def mark_idle(result: dict, running) -> dict:
    """An application that does not run is copied, but nothing of it stops: no time away is shown for it."""
    for item in result['groups']:
        item['idle'] = item['name'] != 'core' and not any(slug in running for slug in item['slugs'])
    return result


def slow(result: dict, limit_minutes: int) -> list[dict]:
    """The groups that would be stopped longer than the limit. Information for the person, never a stop."""
    return [item for item in result['groups'] if item['seconds'] > limit_minutes * 60 and not item.get('idle')]


def rounded(seconds: float) -> str:
    return 'about ' + format_duration(max(60, round(seconds / 60) * 60))


def spoken(seconds: float) -> str:
    """The same in a sentence: `about 3 minutes`; from an hour on as everywhere else."""
    minutes = max(1, round(seconds / 60))
    return rounded(seconds) if minutes >= 60 else f"about {minutes} minute{'' if minutes == 1 else 's'}"


def label(item: dict) -> str:
    """`blog` for one app, `blog and wiki` for apps that share a folder, `the core` for the core."""
    if item['name'] == 'core':
        return 'the core'
    names = item.get('names') or item['slugs']
    return ' and '.join(names) if names else item['name']


def size_text(size: int) -> str:
    """The one way a size is shown: `18 MiB` below 1 GiB, `2.05 GiB` from there on. Something is never shown as 0."""
    mebibytes = max(1, round(size / MIB)) if size else 0
    return f'{size / GIB:.2f} GiB' if mebibytes >= 1024 else f'{mebibytes} MiB'


def preview_lines(result: dict, limit_minutes: int) -> list[str]:
    """What the person reads before the services stop: how long they are away, and each application when there are any."""
    core = next((item for item in result['groups'] if item['name'] == 'core'), None)
    apps = [item for item in result['groups'] if item is not core]
    lines = []
    if core:
        lines.append(f"  {'The core' if apps else 'All'} services stop for {spoken(core['seconds'])}, Pi-hole included.")
    if apps:
        lines.append('  Your apps stop one at a time, only while they are copied:')
        lines += [f"    {label(item)}: " + ('' if item.get('apart') else size_text(item['size']) + ', ') + ('does not run, only copied' if item.get('idle') else rounded(item['seconds'])) for item in apps]
    for item in slow(result, limit_minutes):
        name = 'The core' if item is core else label(item)
        lines.append(f"  ! {name} would be stopped {rounded(item['seconds'])}, more than {limit_minutes} min. "
                     'The backup goes on. To change the limit: sudo mlsk config set backup.downtime MINUTES')
    return lines
