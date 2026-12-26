"""Pure helpers for `mlsk doctor` and `mlsk repair`: nothing here changes anything (26.4, C14, N14, N10, 5c.12)."""
from __future__ import annotations
import datetime
import json
import os
import re
from pathlib import Path

# Pi-hole FTL query_status values that mean "blocked" (read from FTL src/enums.h):
# gravity, regex, denylist, three external kinds, the three CNAME kinds and external EDE15.
BLOCKED_STATUSES = (1, 4, 5, 6, 7, 8, 9, 10, 11, 18)
BLOCKED_SQL = ("SELECT domain, COUNT(*) FROM queries WHERE status IN (" + ','.join(map(str, BLOCKED_STATUSES))
               + ") AND timestamp > strftime('%s','now') - 86400 GROUP BY domain ORDER BY COUNT(*) DESC LIMIT 5;")
KEY_WARNING_DAYS = 30


def tailscale_summary(text, now=None):
    """(state, detail) from `tailscale status --json`. state is OK, WARNING or ERROR."""
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        return 'ERROR', 'the status could not be read'
    backend = data.get('BackendState', '')
    if backend != 'Running':
        return 'ERROR', 'state ' + (backend or 'unknown') + (': sign in again with sudo tailscale up' if backend == 'NeedsLogin' else '')
    expiry = (data.get('Self') or {}).get('KeyExpiry')
    if not expiry:
        return 'OK', 'running, the key of this server does not expire'
    try:
        when = datetime.datetime.fromisoformat(expiry.replace('Z', '+00:00'))
    except ValueError:
        return 'OK', 'running'
    now = now or datetime.datetime.now(datetime.timezone.utc)
    days = (when - now).days
    if days < 0:
        return 'ERROR', 'the key of this server has expired: sign in again with sudo tailscale up'
    if days < KEY_WARNING_DAYS:
        return 'WARNING', 'the key of this server expires in ' + str(days) + ' days; turn off key expiry for it in Tailscale Admin'
    return 'WARNING', 'running, but the key expires on ' + when.date().isoformat() + '; turn off key expiry for this server in Tailscale Admin'


def blocked_domains(output):
    """[(domain, count)] from the rows of sqlite3 in list mode: `domain|count`."""
    rows = []
    for line in str(output).splitlines():
        domain, _, count = line.strip().rpartition('|')
        if domain and count.isdigit():
            rows.append((domain, int(count)))
    return rows


def ownership_problems(root, slugs):
    """Files of the services with another owner or mode than they had: a Compose file after an update by WUD, or a settings file.

    Returns [(path, owner, group, mode)]: what they must have. The owner is the one of the .env of the same service."""
    found = []
    for slug in slugs:
        folder = Path(root) / slug
        try:
            reference = (folder / '.env').stat()
        except OSError:
            continue
        for path, mode in _service_files(folder):
            status = path.stat()
            if (status.st_uid, status.st_gid) != (reference.st_uid, reference.st_gid) or (status.st_mode & 0o777) != mode:
                found.append((path, reference.st_uid, reference.st_gid, mode))
    return found


def _service_files(folder):
    """[(path, mode)] of the Compose files and of the settings beside them that hold secrets (`notifications.env` of WUD)."""
    files = [(path, 0o640) for path in folder.glob('compose.yaml*')] + [(path, 0o600) for path in folder.glob('*.env') if path.name != '.env']
    return sorted((path, mode) for path, mode in files if path.is_file() and not path.is_symlink())


def settings_closed(root, slug):
    """True when a file that `mlsk repair files` puts right stops this user: Docker Compose then says nothing about the service."""
    return any(not os.access(path, os.R_OK) for path, _ in _service_files(Path(root) / slug))


# --- image digests: WUD writes a new tag without the digest ---------------------------------------------------------

_IMAGE_LINE = re.compile(r'^(\s*image:\s*)(["\']?)([^\s"\']+)(["\']?)\s*$')


def _repository(image):
    """The repository of an image reference without tag and digest, as Docker names it in RepoDigests."""
    name = image.split('@', 1)[0]
    if ':' in name.rsplit('/', 1)[-1]:
        name = name.rsplit(':', 1)[0]
    for prefix in ('index.docker.io/', 'docker.io/'):
        if name.startswith(prefix):
            name = name[len(prefix):]
    return name[len('library/'):] if name.startswith('library/') else name


def unpinned_images(root, slugs):
    """[(path, image)] of the services whose compose.yaml names an image without a digest (the .back copies are left alone)."""
    found = []
    for slug in slugs:
        path = Path(root) / slug / 'compose.yaml'
        try:
            lines = path.read_text().splitlines()
        except OSError:
            continue
        for line in lines:
            match = _IMAGE_LINE.match(line)
            if match and '@sha256:' not in match.group(3):
                found.append((path, match.group(3)))
    return found


def local_digest(image, run=None):
    """The digest Docker recorded when it pulled this image by its tag, or '' when it is not known."""
    import subprocess
    run = run or subprocess.run
    try:
        result = run(['docker', 'image', 'inspect', '--format', '{{json .RepoDigests}}', image],
                     capture_output=True, text=True, timeout=30)
        digests = json.loads(result.stdout) if result.returncode == 0 else []
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return ''
    wanted = _repository(image)
    for entry in digests or []:
        name, _, digest = str(entry).partition('@')
        if digest.startswith('sha256:') and _repository(name) == wanted:
            return digest
    return ''


def pin_image(path, image, digest):
    """Write `image: <image>@<digest>` in place (the file keeps its owner and mode). True when a line changed."""
    changed = False
    lines = []
    for line in Path(path).read_text().splitlines(keepends=True):
        match = _IMAGE_LINE.match(line.rstrip('\n'))
        if match and match.group(3) == image:
            line = match.group(1) + match.group(2) + image + '@' + digest + match.group(4) + line[len(line.rstrip('\n')):]
            changed = True
        lines.append(line)
    if changed:
        Path(path).write_text(''.join(lines))
    return changed

