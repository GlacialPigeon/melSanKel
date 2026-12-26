"""Install event log and details log (38.2).

`install-events.jsonl` (0600, in the clone): one JSON object per step with its
ID (S01, S02, ...), phase, label, command (secrets removed), start, duration,
exit code and result (OK, FAILED, SKIPPED).

`install-details.log` (0600): the raw output of every step, without colour
codes, each under a header `== S07 label (command) ==` and followed by a footer
with the exit code. User input and prompts are never written here, because no
terminal transcript is recorded.

Both files live in the clone and are local diagnostics: `reset` removes them
(see `local_artifacts`).
"""
import datetime
import json
import os
import re
import shlex
from pathlib import Path

from redact import redact_secrets

EVENTS_NAME = 'install-events.jsonl'
DETAILS_NAME = 'install-details.log'
REPORT_GLOB = 'melsankel-report-*.txt'

_ANSI = re.compile(r'\x1b\[[0-9;?]*[A-Za-z]|\r')


def events_path(root):
    return Path(root) / EVENTS_NAME


def details_path(root):
    return Path(root) / DETAILS_NAME


def local_artifacts(root):
    """Every diagnostic file this feature leaves in the clone.

    `reset` removes them; the uninstall journal check lists them so that none
    is missed.
    """
    root = Path(root)
    found = [events_path(root), details_path(root)]
    found.extend(sorted(root.glob(REPORT_GLOB)))
    for name in (EVENTS_NAME, DETAILS_NAME):  # copies made by the rotation of the logs (7.6)
        found.extend(sorted(root.glob(name + '.[0-9]')))
    return found


def clone_root():
    """The clone that holds the diagnostic files, or None when it cannot be found.

    Searched in order: MLSK_ROOT (set by the installer), the checkout this file
    belongs to, and the `clone-root` pointer that generate.sh writes next to the
    installed `mlsk` (so `mlsk report` works after installation).
    """
    candidates = []
    if os.environ.get('MLSK_ROOT'):
        candidates.append(Path(os.environ['MLSK_ROOT']))
    here = Path(__file__).resolve().parent
    candidates.append(here.parent)
    try:
        candidates.append(Path((here / 'clone-root').read_text().strip()))
    except OSError:
        pass
    for candidate in candidates:
        try:
            if (candidate / 'install.sh').is_file() and (candidate / 'src').is_dir():
                return candidate
        except OSError:
            continue
    return None


def strip_ansi(text):
    return _ANSI.sub('', text)


def now():
    return datetime.datetime.now(datetime.timezone.utc)


def _owner_of(root):
    """Who should own the files: the invoking user when run through sudo."""
    uid = os.environ.get('SUDO_UID')
    gid = os.environ.get('SUDO_GID')
    if uid and gid and uid.isdigit() and gid.isdigit():
        return int(uid), int(gid)
    info = Path(root).stat()
    return info.st_uid, info.st_gid


def _secure(path, root):
    """Private to the owner; created through sudo, still owned by the user."""
    path.chmod(0o600)
    if os.geteuid() == 0:
        uid, gid = _owner_of(root)
        os.chown(path, uid, gid)


def _open_append(path, root):
    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT
    if hasattr(os, 'O_NOFOLLOW'):
        flags |= os.O_NOFOLLOW
    old_umask = os.umask(0o077)
    try:
        fd = os.open(path, flags, 0o600)
    finally:
        os.umask(old_umask)
    stream = os.fdopen(fd, 'a', encoding='utf-8')
    _secure(path, root)
    return stream


def read_events(root):
    """All events in order; a damaged line is skipped, never fatal."""
    path = events_path(root)
    if not path.is_file() or path.is_symlink():
        return []
    events = []
    for line in path.read_text(encoding='utf-8', errors='replace').splitlines():
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(item, dict):
            events.append(item)
    return events


def next_step_id(root):
    """S01, S02, ... continuing after the highest ID already used."""
    highest = 0
    for item in read_events(root):
        match = re.fullmatch(r'S(\d+)', str(item.get('id', '')))
        if match:
            highest = max(highest, int(match.group(1)))
    return f'S{highest + 1:02d}'


def printable_command(args):
    """The command as one line with secrets removed."""
    text = ' '.join(shlex.quote(str(argument)) for argument in args)
    return redact_secrets(text)


def append_event(root, event):
    """Append one event; failures to log never stop the installation."""
    try:
        record = {'time': now().isoformat(timespec='seconds'), **event}
        record['command'] = redact_secrets(str(record.get('command', '')))
        with _open_append(events_path(root), root) as stream:
            stream.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + '\n')
    except OSError:
        pass


def write_details(root, step_id, label, command, output_lines, exit_code, seconds):
    """Raw step output under a header and a footer, without colour codes."""
    try:
        with _open_append(details_path(root), root) as stream:
            stream.write(strip_ansi(f'== {step_id} {label} ({redact_secrets(command)}) ==') + '\n')
            for line in output_lines:
                stream.write(strip_ansi(line).rstrip('\n') + '\n')
            stream.write(f'== {step_id} exit code {exit_code}, {seconds:.1f} s ==\n\n')
    except OSError:
        pass


def step_output(root, step_id):
    """The lines recorded for one step (between its header and footer)."""
    path = details_path(root)
    if not path.is_file() or path.is_symlink():
        return []
    lines, inside = [], False
    for line in path.read_text(encoding='utf-8', errors='replace').splitlines():
        if line.startswith(f'== {step_id} ') and not inside and 'exit code' not in line:
            inside = True
            continue
        if inside and line.startswith(f'== {step_id} exit code'):
            break
        if inside:
            lines.append(line)
    return lines
