"""One backup run: notice, maintenance window, stop, archive, restart, upload, retention, report (40, 11.2, 20.1).

The Docker and Uptime Kuma side comes in as `host`, an object with these methods (cli/backup.py provides them, the
tests provide stand-ins):

    running()                 -> {slug: [service, ...]} of what runs now
    stop(slugs)               stops the services in the given order
    restart(running)          -> list of slugs that did not come back (and clears backup-resume.json)
    maintenance(start: bool)  mutes the monitors in Uptime Kuma, or ends that
    push(message)             reports a good backup to the push monitor
    notify(level, title, body)
    sleep(seconds)
"""
import configparser
import contextlib
import json
import shutil
import subprocess
import time
from pathlib import Path

import app_registry
import backup_changes
import backup_estimate
import backup_manager as manager
import backup_note
import backup_plan
import backup_sequence
import backup_service
import backup_session
import backup_settings as rules
import plugins
import redact
import watch_settings
from terminal_format import Progress, blank_line, format_age, format_duration, heading, status
from terminal_format import output as print

NOTICE_WAIT = 10  # seconds between the notice and the stop; ntfy runs on this device and stops with the rest
EXPECTED_SECONDS = 'unknown'


# Services that stop before the others (AutoKuma, so that it does not report the stop of the rest).
_STOP_FIRST = {m.ID for m in plugins.load('services') if getattr(m, 'STOP_FIRST', False)}


def result_path():
    return manager.root() / '_lab/backup-result.json'


def resume_path():
    return manager.root() / '_lab/backup-resume.json'


def previous_result():
    try:
        return json.loads(result_path().read_text())
    except (OSError, ValueError):
        return {}


def write_json(name, data, mode=0o644):
    manager.atomic_text(manager.root() / '_lab' / name, json.dumps(data, indent=2) + '\n', mode)


def last_good(previous):
    times = [value for value in previous.get('last_success', {}).values() if isinstance(value, (int, float))]
    return f'The last good backup was made {format_age(time.time() - max(times))}.' if times else 'There is no good backup yet.'


def pause_estimate(previous):
    """How long the core is away (T3, 40.7 e): the time measured last run, `unknown` before the first one."""
    groups = previous.get('groups') or []
    seconds = groups[0]['stopped_s'] if groups and groups[0].get('name') == 'core' else previous.get('stopped_s')
    if not isinstance(seconds, (int, float)) or seconds <= 0:
        return 'unknown'
    return 'about ' + format_duration(max(60, round(seconds / 60) * 60))


def _apps():
    try:
        return json.loads((manager.root() / '_lab/apps.json').read_text())
    except (OSError, ValueError):
        return []


def _whole(session):
    """A new recovery key deletes every old backup, so nothing may be missing in the new one."""
    for slug, why in session.left.items():
        raise RuntimeError(f'{_spoken([slug])} cannot be copied: {why}. Repair it or remove it first, a new recovery key needs a backup with everything.')


def left_lines(left):
    """One line for every application that is not in the backup."""
    return [f'Not in this backup: {_spoken([slug])}, {why}.' for slug, why in sorted(left.items())]


def still_in(left, stay):
    """[(service, archive)] of the older backups that have what this one does not, of those that are really there."""
    return [(slug, name) for slug in sorted(left) if (name := manager.last_with(slug)) in stay]


def saved_line(left, kept):
    """What the person has all the same."""
    names, lines = dict(kept), ['Everything else is saved.']
    if len(names) == 1:
        [(slug, name)] = kept
        lines.append(f'The backup from {manager.archive_time(name)} still has {_spoken([slug])} and is kept.')
    elif names:
        lines.append('The backups that still have them are kept: ' + ', '.join(f'{_spoken([slug])} {manager.archive_time(name)}' for slug, name in kept) + '.')
    never = [slug for slug in sorted(left) if slug not in names]
    if never:
        lines.append(f'There is no backup with {_spoken(never)}.')
    return ' '.join(lines)


def _known():
    try:
        return app_registry.names(manager.root())
    except (OSError, KeyError, ValueError):  # no installation to read: the identifiers are shown
        return {}


def _spoken(slugs):
    return app_registry.spoken(slugs, _known())


def downtimes(record):
    """[(what, `2 min`)] for `/backup`: how long each part was away in the last backup, the core first."""
    known = _known()
    return [('The core services' if group['name'] == 'core' else backup_estimate.label({**group, 'names': [known.get(slug, slug) for slug in group['slugs']]}),
             format_duration(max(1, group['stopped_s']))) for group in record.get('groups') or []]


def notice_body(estimate):
    """What stops, for how long, and what that means until it is back (11.2)."""
    core, *apps = [item for item in estimate['groups'] if not item.get('idle')]
    lines = [('The core services stop' if apps else 'All services stop') + f" for {backup_estimate.rounded(core['seconds'])}, Pi-hole too."]
    if apps:
        lines.append('Then your applications stop one at a time: ' + ', '.join(f"{backup_estimate.label(item)} {backup_estimate.rounded(item['seconds'])}" for item in apps) + '.')
    lines.append('You get a message when it is done.')
    return '\n'.join(lines)


def preflight(host):
    """Everything that can be checked before a service is stopped (40.2 point 1, T24).
    Returns (settings, destinations, where the archive is made, why the local folder is left out or None)."""
    data = manager.settings()
    names = rules.selected(data)
    if not names:
        raise RuntimeError('No backup destination is set up. Add one with: mlsk backup configure')
    if rules.untested(data):
        raise RuntimeError('A destination was not tested yet. Finish the setup with: mlsk backup configure')
    if not manager.public_path().exists():
        raise RuntimeError('The recovery key is missing. Set up backups again with: mlsk backup configure')
    for name in data['remotes']:
        with contextlib.suppress(*manager.FAILS, configparser.Error):  # the copy itself says what is wrong with this destination
            getattr(manager.target(name), 'refresh', lambda root: None)(manager.root())
    directory, missing = manager.place_for_archive()
    needed = manager.estimate_size(place=directory) * 1.03 + 256 * 1024 ** 2
    full = None if missing else manager.no_room(directory, needed)
    if full:
        directory, missing = manager.private_staging(), full
    if shutil.disk_usage(directory).free < needed:
        if missing:
            raise RuntimeError(f"{str(missing).rstrip('.')}. This server has too little free space to make the backup without it.")
        raise RuntimeError('Not enough free space for the backup on the server. Free some space or move the local backup folder.')
    return data, names, directory, missing


def upload_pending(names, results, errors):
    """Copies that were made earlier but did not reach a destination yet (40.2 point 8)."""
    pending = manager.pending()
    left = {}
    for name, archive in pending.items():
        if name not in names:
            continue
        path = manager.waiting_archive(archive)
        if not path:
            continue
        try:
            with Progress(f'Copying an earlier backup to the {rules.spoken(name)}') as progress:
                manager.upload(path, name)
                manager.retain_remote(name, keep=archive)
                progress.done(True, f'{rules.LABELS[name]}: the earlier backup arrived')
            results[name] = 'VERIFIED'
        except manager.FAILS as exc:
            left[name] = archive
            results[name] = 'FAILED'
            errors[name] = str(exc)[:200]
    manager.save_pending(left)
    return left


def clean_staging(left):
    """An archive that was not made in the local folder is deleted once every other destination has it."""
    keep = set(left.values())
    for path in (manager.root() / '_lab/staging').glob('melsankel-*-full.tar.gz.age*'):
        base = path.name[:-7] if path.name.endswith('.sha256') else path.name
        if base not in keep:
            path.unlink(missing_ok=True)


def _said(exc):
    """What went wrong, for a message. A command says it in its last line."""
    if not isinstance(exc, subprocess.CalledProcessError):
        return str(exc)
    lines = [line.strip() for line in (exc.stderr if isinstance(exc.stderr, str) else '').splitlines() if line.strip()]
    return redact.redact_secrets(lines[-1]) if lines else f'The command {Path(str(exc.cmd[0])).name} failed.'


def _reason(name, errors):
    """Why a destination did not get the backup. The message already names it in most cases."""
    label, text = rules.LABELS[name], errors.get(name, 'unknown reason')
    return text if text.startswith(label) else f'{label}: {text}'


def _failed(name, errors):
    status('', _reason(name, errors), 'error')


def run(host, *, reason='manual', public=None, retain=True, keep=False):
    """The whole run. Returns the record that was written; raises RuntimeError if the backup failed."""
    previous = previous_result()
    last_success = dict(previous.get('last_success', {}))
    resume = resume_path()
    try:
        still = host.restart(json.loads(resume.read_text())) if resume.exists() else []
        if set(still) - backup_plan.optional(_apps()):
            raise RuntimeError('Services from an interrupted backup are not running. Run: sudo mlsk internal backup-recover')
        data, names, directory, missing = preflight(host)
        if missing and public:
            raise missing  # a new recovery key needs every destination
        session = backup_session.Session(manager.root(), directory, recipient_key=public)
        if public:
            _whole(session)
        if getattr(session, 'inventory', {}).get('changes'):
            session.changes = backup_changes.Run([name for name in names if not missing or name != 'local'], session.stamp)
        limit = watch_settings.load(manager.root())['backup.downtime']
        running = host.running()
    except Exception as exc:  # whatever it is, the person has to know that there is no backup
        write_json('backup-result.json', {**previous, 'time': time.time(), 'failed': _said(exc)[:200]})
        host.notify('critical', 'Backup failed', f'{_said(exc)[:160]}\nNo service was stopped. {last_good(previous)}')
        raise
    remotes = [name for name in names if name != 'local']
    results = {name: 'PENDING' for name in names}
    errors = {}
    heading('BACKUP' if last_success else 'FIRST BACKUP')
    left = upload_pending(names, results, errors)
    for name, state in list(results.items()):
        if state == 'VERIFIED':
            last_success[name] = time.time()
    results = {name: 'PENDING' for name in names}
    if missing:
        results['local'], errors['local'] = 'FAILED', missing.short
        _failed('local', errors)
    for line in left_lines(session.left):
        status('!', line, 'warning')
    if missing or session.left:
        blank_line()

    estimate = backup_estimate.mark_idle(backup_estimate.estimate(session.groups, previous), running)
    for line in backup_estimate.preview_lines(estimate, limit):
        print(line)
    sent = host.notify('info', 'Backup starting', notice_body(estimate))
    if any(state == 'SENT' for state in (sent or {}).values()):
        with Progress('Sending a notice') as progress:
            host.sleep(NOTICE_WAIT)
            progress.clear()

    manager.atomic_text(resume, json.dumps(running, indent=2) + '\n', 0o644)
    archive = None
    failure = None
    groups = []
    down = {}
    restart_failures = []
    told = set(session.left)
    started = time.monotonic()
    try:
        host.maintenance(True)
        groups = backup_sequence.copy_groups(host, session, running, down, first=_STOP_FIRST, lost=restart_failures)
        if public:
            _whole(session)
        archive = session.finish(groups)
        manager.verify_checksum(archive)
    except backup_sequence.SequenceStopped as exc:
        failure = exc
        restart_failures = exc.slugs
        session.abort()
    except BaseException as exc:
        failure = exc
        session.abort()
        if not isinstance(exc, Exception):
            raise
    finally:
        if down:
            restart_failures = sorted({*restart_failures, *host.restart(down)})
        elif restart_failures:
            manager.atomic_text(resume, json.dumps({slug: running[slug] for slug in restart_failures if slug in running}, indent=2) + '\n', 0o644)
        else:
            host.restart({})  # nothing is stopped: this only removes the resume file
        try:
            host.maintenance(False)
        except Exception:
            pass
    paused_for = groups[0]['stopped_s'] if groups else 0
    size = archive.stat().st_size if archive else 0

    if archive is not None:
        for line in left_lines({slug: why for slug, why in session.left.items() if slug not in told}):
            status('!', line, 'warning')
        stay = set()
        manager.note_holds(archive, [slug for group in session.groups for slug in group['slugs'] if slug not in session.left], session.left)
        if 'local' in names and not missing:
            try:
                if retain:
                    stay |= set(manager.retain_local(keep=archive))
                results['local'] = 'VERIFIED'
                last_success['local'] = time.time()
                status('', f"{rules.LABELS['local']}: backup verified", 'success')
            except (OSError, RuntimeError) as exc:
                results['local'] = 'FAILED'
                errors['local'] = str(exc)[:200]
                _failed('local', errors)
        for name in remotes:
            try:
                with Progress(f'Copying to the {rules.spoken(name)}') as progress:
                    manager.upload(archive, name)
                    if retain:
                        stay |= set(manager.retain_remote(name, keep=archive))
                    progress.done(True, f'{rules.LABELS[name]}: backup verified')
                results[name] = 'VERIFIED'
                last_success[name] = time.time()
            except manager.FAILS as exc:
                results[name] = 'FAILED'
                errors[name] = str(exc)[:200]
                _failed(name, errors)
        if getattr(session, 'changes', None):
            finish_changes(session.changes, names, results, errors, last_success, previous, retain)
        known = _known()
        backup_service.forget_undo()
        backup_note.write([name for name in names if results[name] == 'VERIFIED'], archive.name,
                          [known.get(slug, slug) for group in session.groups for slug in group['slugs'] if slug not in session.left],
                          [(_spoken([slug]), name) for slug, name in still_in(session.left, stay)])
        left = {name: archive.name for name in remotes if results[name] != 'VERIFIED' and name not in getattr(getattr(session, 'changes', None), 'errors', {})}
        manager.save_pending(left)
        if not keep:
            clean_staging(left)
    else:
        for name in names:
            results[name] = 'FAILED'
            errors[name] = str(failure)[:200] if failure else 'The archive was not made.'

    record = {'time': time.time(), 'targets': results, 'errors': errors, 'archive': archive.name if archive else '',
              'size': size, 'duration_s': round(time.monotonic() - started), 'stopped_s': paused_for, 'groups': groups,
              'restart_failures': restart_failures, 'last_success': last_success, 'reason': reason}
    if archive and session.left:
        record['left_out'], record['kept'] = dict(session.left), still_in(session.left, stay)
        blank_line()
        print('  ' + saved_line(record['left_out'], record['kept']))
    write_json('backup-result.json', record)
    report(host, previous, record, data, failure)
    if failure is not None:
        raise failure
    if restart_failures:
        raise RuntimeError('Services did not start again: ' + _spoken(restart_failures) + '. Run: sudo mlsk internal backup-recover')
    if any(state != 'VERIFIED' for state in results.values()):
        raise RuntimeError('The backup did not reach every destination. The next run tries again.')
    return record


def finish_changes(changes, names, results, errors, last_success, previous, retain):
    """A destination has the whole backup only when it has the big services too."""
    for name in names:
        try:
            if results[name] == 'VERIFIED' and retain:
                changes.clean(name, manager.finished_archives() if name == 'local' else manager.remote_archives(name))
        except manager.FAILS as exc:
            changes.errors.setdefault(name, str(exc)[:200])
        if name in changes.errors and results[name] == 'VERIFIED':
            results[name] = 'FAILED'
            errors[name] = changes.errors[name]
            last_success.pop(name, None)
            if name in previous.get('last_success', {}):
                last_success[name] = previous['last_success'][name]
            _failed(name, errors)


def report(host, previous, record, data, failure):
    """The message after the run: critical when no copy exists, warning for a partial one, recovery after a failure (40.2 point 8)."""
    results = record['targets']
    good = [name for name, state in results.items() if state == 'VERIFIED']
    bad = [name for name, state in results.items() if state != 'VERIFIED']
    last = last_good(previous)
    if record['restart_failures']:
        host.notify('critical', 'Services did not start', 'After the backup these do not run: ' + _spoken(record['restart_failures']) + '.\nStart them: sudo mlsk internal backup-recover')
    if not good:
        reasons = [record['errors'].get(name, 'unknown reason') for name in bad[:1]] or ['unknown reason']
        if record['archive'] and 'local' in bad:  # made, but it reached no place: every place has its own reason
            reasons = [_reason(name, record['errors']) for name in bad]
        host.notify('critical', 'Backup failed', '\n'.join([*(reason[:160] for reason in reasons), last]))
        return
    left = left_lines(record['left_out']) + [saved_line(record['left_out'], record['kept'])] if record.get('left_out') else []
    if bad:
        missing = [f"Not copied to the {rules.spoken(name)}: {(record['errors'].get(name) or 'unknown reason').removeprefix(rules.LABELS[name] + ': ').rstrip('.')}." for name in bad]
        there = ' and '.join('the ' + rules.spoken(name) for name in good)
        host.notify('warning', 'Backup incomplete', '\n'.join([*missing, *left, f'The copy in {there} is good. The next backup tries again.']))
    elif left:
        host.notify('warning', 'Backup incomplete', '\n'.join(left))
    else:
        was_bad = bool(previous) and (previous.get('failed') or previous.get('left_out') or any(state != 'VERIFIED' for state in previous.get('targets', {}).values()))
        again = [f'the {rules.spoken(name)}' for name in good if previous and previous.get('targets', {}).get(name, 'VERIFIED') != 'VERIFIED']
        text = ' and '.join(again) + (' works' if len(again) == 1 else ' work') + ' again.\n' if again else ''
        body = text[:1].upper() + text[1:] + f"{backup_estimate.size_text(record['size'])}, took {format_duration(record['duration_s'])}.\n{rules.sentence(data['schedule'])}."
        host.notify('recovery' if was_bad else 'info', 'Backup finished', body)
    try:
        host.push(f"{len(good)} of {len(results)} destinations, {backup_estimate.size_text(record['size'])}")
    except Exception:
        pass
