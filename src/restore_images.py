"""The images of a backup, in the same versions, before anything is stopped or replaced.

A backup holds no images, only their digests. Compose starts with `--pull never`, so on a new device every image must be
fetched first. The digest of the backup is downloaded and gets the name that the Compose file uses: data and program fit
together, also for `latest`. When a registry no longer has the digest, the name itself is downloaded.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import compose_files
from terminal_format import Progress, done_text


def _run(args, **options):
    return subprocess.run([str(a) for a in args], capture_output=True, text=True, **options)


def needed(folder: Path, slug: str, recorded: dict) -> list[tuple[str, str]]:
    """[(image name in the Compose file, `repository@digest` of the backup or '')] of one application."""
    result = _run(['docker', 'compose', *compose_files.arguments(folder, include_managed=True), '--profile', '*', 'config', '--format', 'json'])
    if result.returncode:
        raise RuntimeError('its Compose file cannot be read')
    found = []
    for name, service in (json.loads(result.stdout).get('services') or {}).items():
        image = service.get('image')
        if image and not service.get('build'):
            item = (image, str(recorded.get(f'{slug}/{name}') or ''))
            if item not in found:
                found.append(item)
    return found


def present(image: str, digest: str) -> bool:
    """True when the name is here and, if the backup names a digest, is that version."""
    result = _run(['docker', 'image', 'inspect', '--format', '{{json .RepoDigests}}', image])
    if result.returncode:
        return False
    wanted = digest.partition('@')[2]
    return not wanted or any(item.endswith('@' + wanted) for item in json.loads(result.stdout or 'null') or [])


def fetch(image: str, digest: str, platform: str, run=_run) -> None:
    if present(image, digest):
        return
    label = 'Downloading ' + image.split('@')[0]
    with Progress(label) as progress:
        exact = digest if '@' in digest else ''
        done = bool(exact) and run(['docker', 'pull', '--quiet', '--platform', platform, exact]).returncode == 0
        if done and '@' not in image:
            done = run(['docker', 'tag', exact, image]).returncode == 0
        note = ''
        if not done:
            done = run(['docker', 'pull', '--quiet', '--platform', platform, image]).returncode == 0
            note = ' (the version of the backup is no longer offered, this is the current one)' if exact and done else ''
        progress.done(done, (done_text(label) if done else label + ' failed') + note)
    if not done:
        raise RuntimeError('its image cannot be downloaded: ' + image.split('@')[0])


def fetch_all(content: Path, slugs, recorded: dict, platform: str, core=(), notice=None) -> dict[str, str]:
    """Download what the applications need. {slug: reason} of user applications that cannot start; a core service raises.

    `notice` is called once before the first download, and not at all when everything is here."""
    failed = {}
    for slug in slugs:
        try:
            for image, digest in needed(Path(content) / slug, slug, recorded):
                if present(image, digest):
                    continue
                if notice:
                    notice()
                    notice = None
                fetch(image, digest, platform)
        except (OSError, ValueError, RuntimeError) as error:
            if slug in core:
                raise RuntimeError(f'{slug}: {error}. Check the internet connection, then try again.') from None
            failed[slug] = str(error)
    return failed
