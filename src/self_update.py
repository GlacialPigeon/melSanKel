"""`mlsk self-update`: from the clone of melSanKel to a newer release (7.3).

The installation is updated from a release tag of the clone (`git fetch --tags`, then a checkout of the tag), then
the installed copy of `mlsk` is refreshed and the stored formats are migrated. Before anything is changed the
formats of the target release are read from the tag itself and compared with what is stored: when a format would
change and there is no migration, the update is refused (always from 1.0.0; before that only with `--allow-incompatible`,
because test releases keep no compatibility, D18). Every git and system call goes through `run`, so a test needs no network."""
from __future__ import annotations

import io
import json
import subprocess
import tarfile
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import migrations
import release


class UpdateError(RuntimeError):
    pass


def run(args, cwd=None, timeout=120, data=False):
    """(code, output) of a command; `data` returns bytes."""
    try:
        result = subprocess.run([str(a) for a in args], cwd=cwd, capture_output=True, text=not data, timeout=timeout)
    except FileNotFoundError:
        return 127, b'' if data else ''
    except (OSError, subprocess.TimeoutExpired):
        return 124, b'' if data else ''
    return result.returncode, result.stdout if data else (result.stdout or '') + (result.stderr or '')


def remote_releases(runner=run, repository=release.REPOSITORY):
    """The release tags of the public repository (no clone needed)."""
    code, out = runner(['git', 'ls-remote', '--tags', '--refs', repository], timeout=30)
    if code != 0:
        raise UpdateError('The list of releases could not be read. Check the internet connection.')
    return [line.rsplit('refs/tags/', 1)[1].strip() for line in out.splitlines() if 'refs/tags/' in line]


def formats_of_tag(clone, tag, runner=run):
    """({key: number}, {(key, from)} of the migrations) that the release `tag` has, read from the tag itself."""
    code, archive = runner(['git', '-C', clone, 'archive', '--format=tar', tag, 'src'], timeout=60, data=True)
    if code != 0:
        raise UpdateError(f'There is no release {tag}. See the newest one with: mlsk self-update --check')
    with tempfile.TemporaryDirectory(prefix='melsankel-release-') as temp:
        with tarfile.open(fileobj=io.BytesIO(archive)) as bundle:
            bundle.extractall(temp, filter='data')
        script = ('import json, sys; sys.path.insert(0, sys.argv[1]); import formats, migrations; '
                  'print(json.dumps({"formats": formats.numbers(), "migrations": [list(k) for k in migrations.MIGRATIONS]}))')
        code, out = runner(['python3', '-I', '-c', script, str(Path(temp) / 'src')], cwd=temp, timeout=60)
    try:
        value = json.loads(out.strip().splitlines()[-1])
        return {k: int(v) for k, v in value['formats'].items()}, {tuple(item) for item in value['migrations']}
    except (ValueError, KeyError, IndexError, TypeError):
        raise UpdateError(f'The formats of {tag} could not be read.') from None


@dataclass
class Plan:
    current: str
    target: str | None
    gaps: list = field(default_factory=list)
    allowed: bool = False
    reason: str = ''


def decide(current, target, disk, target_formats, target_migrations, *, allow_incompatible=False) -> Plan:
    """What an update to `target` means for the stored formats. `allowed` is the answer; `reason` says why not."""
    plan = Plan(current, target)
    if target is None:
        plan.reason = 'You have the newest release.'
        return plan
    have, want = release.parse(current), release.parse(target)
    if want is None:
        plan.reason = f'{target} is not a release.'
        return plan
    if have is not None and want <= have:
        plan.reason = 'You have this release or a newer one. Going back is not supported.' if want < have else 'You have this release.'
        return plan
    plan.gaps = migrations.missing(disk, target_formats, available={key: None for key in target_migrations})
    if not plan.gaps:
        plan.allowed = True
        return plan
    text = ', '.join(f'{key} {a} to {b}' for key, a, b in plan.gaps)
    stable = release.is_compatible_series(current) and release.is_compatible_series(target)
    if stable:
        plan.reason = f'{target} changes stored formats without a migration ({text}). It is not installed.'
    elif allow_incompatible:
        plan.allowed = True
    else:
        plan.reason = (f'{target} changes stored formats ({text}) and test releases (before 1.0.0) keep no compatibility. '
                       'Back up first. To go on anyway: mlsk self-update --allow-incompatible')
    return plan


def clone_problem(clone, runner=run):
    """Why the clone cannot be updated, or ''."""
    if not clone or not (Path(clone) / '.git').exists():
        return 'The folder of melSanKel was not found. Update by hand in it: git pull, then bash install.sh refresh-cli'
    code, out = runner(['git', '-C', clone, 'status', '--porcelain', '--untracked-files=no'])
    if code != 0:
        return 'git cannot read the folder of melSanKel.'
    if out.strip():
        return 'Files in the folder of melSanKel were changed by hand, so it is not updated. See them there with: git status'
    return ''


def fetch(clone, runner=run):
    code, out = runner(['git', '-C', clone, 'fetch', '--tags', '--force', '--quiet', release.REPOSITORY, '+refs/tags/*:refs/tags/*'], timeout=180)
    if code != 0:
        raise UpdateError('The new releases could not be downloaded. Check the internet connection.')


def checkout(clone, tag, runner=run):
    code, out = runner(['git', '-C', clone, 'checkout', '--quiet', tag])
    if code != 0:
        raise UpdateError('The new release could not be put in place: ' + ' '.join(out.split())[-200:])
