"""The backup copied group by group: stop one, copy it, start it, see it run, then the next (D21, 4.11).

The core comes first, as one group, exactly as the whole backup used to be. Then every user application (or the
applications that share a folder) in turn. Only one group is stopped at any moment, so a big application never
keeps the others away. If a group does not come back, the sequence stops there: the unfinished archive is
removed, the later applications are not touched, and the caller reports it as critical.

`host` is the same object as in backup_run (running, stop, restart). `session` is a backup_session.Session.
`down` is the dict the caller owns: it holds the services of the group that is stopped right now, so that
when this function is interrupted (Ctrl+C, an error) the caller can start exactly those again.
"""
from __future__ import annotations

import time

from terminal_format import blank_line


class SequenceStopped(RuntimeError):
    """A group did not come back. `slugs` are the services that are not running, `group` the name."""

    def __init__(self, group: str, slugs: list[str], known=None):
        self.group, self.slugs = group, list(slugs)
        super().__init__(f"These services did not start again: {', '.join((known or {}).get(slug, slug) for slug in slugs)}. The later apps were not backed up and the unfinished backup was thrown away. Run: sudo mlsk internal backup-recover")


def stop_order(slugs, first=()):
    return sorted(slugs, key=lambda slug: 0 if slug in first else 1)


def copy_groups(host, session, running: dict, down: dict, *, first=()):
    """Copy every group of the session. Returns [{name, slugs, size, stopped_s, copy_s}] for the archive and the record."""
    done = []
    for group in session.groups:
        blank_line()
        members = {slug: running[slug] for slug in group['slugs'] if slug in running}
        if getattr(session, 'changes', None):
            session.changes.ahead(group['slugs'])
        started = time.monotonic()
        if members:
            down.update(members)
            host.stop(stop_order(members, first))
        copying = time.monotonic()
        session.write_group(group['name'])
        copied = time.monotonic() - copying
        failures = host.restart(members, clear=False) if members else []
        if failures:
            down.clear()  # the restart was tried and its failures are reported: the caller does not try again
            raise SequenceStopped(group['name'], failures, dict(zip(group['slugs'], group.get('names') or group['slugs'])))
        for slug in members:
            down.pop(slug, None)
        done.append({'name': group['name'], 'slugs': list(group['slugs']), 'size': group['size'],
                     'stopped_s': round(time.monotonic() - started), 'copy_s': round(copied, 1)})
    blank_line()
    return done
