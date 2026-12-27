"""The state of this server on one page (`mlsk status`), and the same as data for another program (docs/status.md).

The data hold no domain, no address and no name of the server or of a person: only identifiers, numbers and times."""
from __future__ import annotations

import datetime
import json
from pathlib import Path

import backup_settings
import backup_verify
import disk_forecast
import release
import watch

VERSION = 1
STATES = {'RUNNING': 'running', 'STOPPED': 'stopped', 'NOT READY': 'starting', 'UNHEALTHY': 'unhealthy'}


def _time(seconds) -> str | None:
    return datetime.datetime.fromtimestamp(seconds, datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ') if isinstance(seconds, (int, float)) else None


def _read(path) -> dict:
    try:
        found = json.loads(Path(path).read_text(encoding='utf-8'))
        return found if isinstance(found, dict) else {}
    except (OSError, ValueError):
        return {}


def disks(host, state) -> list[dict]:
    """The system disk, and the disk of the data when it is another one."""
    found, places = [], [('system', '/'), ('data', str(host.root))]
    for name, path in places:
        try:
            usage = host.fs(path)
        except OSError:
            continue
        if name == 'data' and found and usage['dev'] == found[0]['dev']:
            continue
        forecast = disk_forecast.look(state.get('trackers', {}).get('space-' + name, {}), usage['free'])
        found.append({'id': name, 'dev': usage['dev'], 'used_percent': round(usage['used_pct']), 'free_bytes': usage['free'],
                      'full_in_days': round(forecast.days) if forecast and forecast.days is not None else None,
                      'soon': disk_forecast.soon(forecast, False)})
    return found


def backup(root) -> dict:
    """Three different things: a backup was made, it was read back, and it was opened with the recovery key."""
    lab = Path(root) / '_lab'
    try:
        chosen = backup_settings.selected(backup_settings.load(lab / 'backup-settings.json'))
    except (OSError, RuntimeError, ValueError):
        chosen = []
    result, read = _read(lab / 'backup-result.json'), backup_verify.load(root)
    made = {name: time for name in chosen if isinstance(time := result.get('last_success', {}).get(name), (int, float))}
    last = {name: {'VERIFIED': 'done', 'FAILED': 'failed'}.get(state) for name, state in result.get('targets', {}).items()}
    return {'destinations': [{'id': name, 'made': made.get(name), 'result': last.get(name)} for name in chosen],
            'made': max(made.values(), default=None), 'checked': read.get('time'),
            'whole': all(state == 'ok' for state, _ in read['results'].values()) if read else None,
            'opened': backup_verify.last_restore_test(root), 'left_out': result.get('left_out') or {}}


def data(services: dict, places: list, saved: dict, updates, alerts, looked, now: float) -> dict:
    """What `--json` gives. `services`: {id: state of final_summary}; `alerts`: watch.open_alerts; `looked`: when the checks last ran."""
    return {'version': VERSION, 'time': _time(now), 'melsankel': release.VERSION,
            'services': [{'id': slug, 'state': STATES.get(state, 'unknown')} for slug, state in services.items()],
            'disks': [{key: place[key] for key in ('id', 'used_percent', 'free_bytes', 'full_in_days')} for place in places],
            'backup': {'made': _time(saved['made']), 'checked': _time(saved['checked']), 'whole': saved['whole'], 'opened': _time(saved['opened']),
                       'destinations': [{**place, 'made': _time(place['made'])} for place in saved['destinations']], 'left_out': sorted(saved['left_out'])},
            'updates': updates, 'checks': _time(looked), 'alerts': [{'id': key, 'level': level, 'since': _time(since)} for key, level, since, _ in alerts]}


def checks_run(state, now: float) -> bool:
    """The checks run every five minutes; after a start of the server they wait a little."""
    last = state.get('last_run')
    return bool(last) and (now - last <= 20 * 60 or watch.waits_after_boot(last, now))


def open_alerts(state) -> list:
    """Without the applications that do not run: those are among the services already."""
    return [alert for alert in watch.open_alerts(state) if not alert[0].startswith('app')]
