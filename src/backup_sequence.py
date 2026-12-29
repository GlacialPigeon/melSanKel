"""The backup copied group by group: stop one, copy it, start it, see it run, then the next (D21, 4.11).

The core comes first, as one group, exactly as the whole backup used to be. Then every user application (or the
applications that share a folder) in turn. Only one group is stopped at any moment, so a big application never
keeps the others away.

If the core does not come back, the sequence stops there: the unfinished archive is removed, the applications are not
touched, and the caller reports it as critical. An application is no reason for that. When it cannot be copied, it is
left out (`session.left`). When it is copied but does not start again, its copy is good; after the second one that does
not start, something else is wrong with this server, and the rest is left out without being stopped.

`host` is the same object as in backup_run (running, stop, restart). `session` is a backup_session.Session.
`down` is the dict the caller owns: it holds the services of the group that is stopped right now, so that
when this function is interrupted (Ctrl+C, an error) the caller can start exactly those again.
"""
from __future__ import annotations

import time

import backup_inventory
import backup_manager as manager
from terminal_format import blank_line

GIVE_UP = 2  # applications that do not start again
NOT_STOPPED = 'other applications did not start again after their copy'


class SequenceStopped(RuntimeError):
    """A group did not come back. `slugs` are the services that are not running, `group` the name."""

    def __init__(self, group: str, slugs: list[str], known=None):
        self.group, self.slugs = group, list(slugs)
        super().__init__(f"These services did not start again: {', '.join((known or {}).get(slug, slug) for slug in slugs)}. The unfinished backup was thrown away. Run: sudo mlsk internal backup-recover")


def stop_order(slugs, first=()):
    return sorted(slugs, key=lambda slug: 0 if slug in first else 1)


def copy_groups(host, session, running: dict, down: dict, *, first=(), lost=None):
    """Copy every group of the session. Returns [{name, slugs, size, stopped_s, copy_s}] for the archive and the record.
    `lost` gets the applications that did not start again."""
    done, lost = [], [] if lost is None else lost
    broken = 0
    for group in session.groups:
        blank_line()
        members = {slug: running[slug] for slug in group['slugs'] if slug in running}
        if broken >= GIVE_UP and members and session.skip_group(group['name'], NOT_STOPPED):
            continue
        if getattr(session, 'changes', None):
            session.changes.ahead(group['slugs'], bool(members))
        started, skipped = time.monotonic(), False
        copying = started
        try:
            if members:
                down.update(members)
                host.stop(stop_order(members, first))
            copying = time.monotonic()
            session.write_group(group['name'])
        except manager.FAILS as error:
            if group['core'] or not session.skip_group(group['name'], backup_inventory.reason(error)):
                raise
            skipped = True
        copied = time.monotonic() - copying
        failures = host.restart(members, clear=False) if members else []
        if failures and group['core']:
            down.clear()  # the restart was tried and its failures are reported: the caller does not try again
            raise SequenceStopped(group['name'], failures, dict(zip(group['slugs'], group.get('names') or group['slugs'])))
        lost += failures
        broken += bool(failures)
        for slug in members:
            down.pop(slug, None)
        if skipped:
            continue
        done.append({'name': group['name'], 'slugs': list(group['slugs']), 'size': group['size'],
                     'stopped_s': round(time.monotonic() - started), 'copy_s': round(copied, 1)})
    blank_line()
    return done
