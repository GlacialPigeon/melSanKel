"""A regular check that the newest copy of every backup destination is still whole (6.5).

Without the recovery key a copy can be proven whole, not opened: the newest copy of each destination is read
back completely and compared with its checksum (a remote one is downloaded for this). Opening it, the test
export, needs the key, which is never kept on the device, so `mlsk backup test` stays a manual job and
`mlsk watch` only reminds about it. The result is a small file; `mlsk watch` reports it and starts the next
check when one is due."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

import backup_settings
from terminal_format import format_age

FILE = '_lab/backup-verify.json'
TEST_FILE = '_lab/backup-test.json'
DAY = 86400.0
RETRY_DAYS = 1          # a copy that was not fine is looked at again after a day, not after a week
RECORD_KEYS = ('time', 'first_seen', 'results')


def load(root) -> dict:
    """The saved result: {'time', 'first_seen', 'results': {destination: [state, detail]}}; empty when there is none."""
    try:
        path = Path(root) / FILE
        if path.is_symlink():
            return {}
        record = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    if not isinstance(record, dict) or not isinstance(record.get('time'), (int, float)) or not isinstance(record.get('results'), dict):
        return {}
    return record


def save(root, record: dict) -> None:
    path = Path(root) / FILE
    fd, temp = tempfile.mkstemp(prefix='.backup-verify-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump({key: record[key] for key in RECORD_KEYS if key in record}, stream, indent=2)
            stream.write('\n')
        os.chmod(temp, 0o644)
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)


def due(record: dict, now: float, days: int) -> bool:
    """True when a check is overdue. `days` 0 switches the regular check off."""
    if days <= 0:
        return False
    if not record:
        return True
    age = now - record['time']
    worst = [state for state, _ in record['results'].values() if state != 'ok']
    return age >= (RETRY_DAYS if worst else days) * DAY


def run(root, now: float, check=None) -> dict:
    """Check every destination now and save the result. `check()` returns {name: (state, detail)}."""
    if check is None:
        import backup_manager
        check = backup_manager.check_destinations
    previous = load(root)
    results = {name: [state, detail] for name, (state, detail) in check().items()}
    record = {'time': now, 'first_seen': previous.get('first_seen', now), 'results': results}
    save(root, record)
    return record


def last_restore_test(root) -> float | None:
    """When `mlsk backup test` last succeeded."""
    try:
        value = json.loads((Path(root) / TEST_FILE).read_text(encoding='utf-8')).get('time')
    except (OSError, ValueError, AttributeError):
        return None
    return float(value) if isinstance(value, (int, float)) else None


def summary(record: dict, now: float, days: int):
    """(state, what is so, what to do) for a saved result: ok, warning or critical."""
    if not record:
        return 'ok', 'The copies have not been read back yet. The first check starts soon.', ''
    results = record['results']
    passed = now - record['time']
    age = passed / DAY
    if not results:
        return 'warning', 'No backup destination was checked.', 'Look at them: mlsk backup configure'
    for state in ('critical', 'warning'):
        bad = [detail for level, detail in results.values() if level == state]
        if bad:
            return state, '; '.join(bad) + f' (checked {format_age(passed)}).', 'Make a new backup: sudo mlsk backup now'
    if days > 0 and age > days * 2 + 1:
        return 'warning', f'The copies were last read back {format_age(passed)} (planned every {days} days).', 'Read them now: sudo mlsk backup verify'
    # Not `the newest copy`: a backup made after this check was not read back yet.
    names = ', '.join(backup_settings.LABELS.get(name, name) for name in sorted(results))
    return 'ok', f'The copies were whole when they were last read back, {format_age(passed)} ({names}).', ''


def good_lines(record: dict, now: float) -> tuple:
    """The same as `summary` for copies that were whole, one value per line. Empty while nothing was read yet."""
    if not record:
        return ()
    return (f"whole when last read back, {format_age(now - record['time'])}",
            *(backup_settings.LABELS.get(name, name) for name in sorted(record['results'])))


def good_short(record: dict, now: float) -> str | None:
    """The same in one line: `Local folder and Samba share, whole 3 h ago`."""
    names = [backup_settings.LABELS.get(name, name) for name in sorted((record or {}).get('results') or {})]
    return f"{' and '.join(names)}, whole {format_age(now - record['time'])}" if names else None


def restore_test_reminder(record: dict, tested: float | None, now: float, days: int):
    """(state, what is so, what to do): ok, or a warning when a restore test is overdue. The test needs the key, so it is only asked for."""
    if days <= 0:
        return 'skipped', 'the reminder is off', ''
    since = tested if tested is not None else record.get('first_seen')
    if since is None:
        return 'skipped', 'no backup was seen yet', ''
    age = (now - since) / DAY
    if age <= days:
        return 'ok', f'The last restore test was {format_age(now - since)}.' if tested is not None else 'No restore test yet, the first one is due later.', ''
    what = f'The last restore test was {format_age(now - since)}.' if tested is not None else f'No backup was ever opened with your key. The first check of the copies was {format_age(now - since)}.'
    return 'warning', what, 'Try one, nothing is changed: sudo mlsk backup test'
