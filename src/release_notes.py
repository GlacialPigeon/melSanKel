"""The notes of a release and the check before one is made (7.4).

`python3 src/release_notes.py notes [VERSION]` prints the section of CHANGELOG.md for the release (the text of the
GitHub release). `python3 src/release_notes.py check` says whether the repository is ready to be tagged. The process is
in dev/release.md."""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import release

ROOT = Path(__file__).resolve().parent.parent
HEADING = re.compile(r'^## \[?(\d+\.\d+\.\d+)\]?(?:\s*[-(]\s*(.*?)\)?)?\s*$', re.M)


def section(text: str, version: str):
    """(date text, body) of `## [VERSION] - DATE` in the changelog, or None when there is no such section."""
    for match in HEADING.finditer(text):
        if match.group(1) == version:
            rest = text[match.end():]
            following = HEADING.search(rest) or re.search(r'^## ', rest, re.M)
            body = rest[:following.start()] if following else rest
            return (match.group(2) or '').strip(), body.strip()
    return None


def problems(root: Path = ROOT, runner=None) -> list:
    """What stops a release: a list of short sentences (empty: ready)."""
    found = []
    version = release.VERSION
    if release.parse(version) is None:
        return [f'{version} is not a release number.']
    changelog = (root / 'CHANGELOG.md').read_text(encoding='utf-8')
    entry = section(changelog, version)
    if entry is None:
        found.append(f'CHANGELOG.md has no section "## [{version}] - DATE".')
    else:
        date, body = entry
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', date):
            found.append(f'The section of {version} in CHANGELOG.md needs a date (YYYY-MM-DD), not "{date}".')
        if len(body) < 20:
            found.append(f'The section of {version} in CHANGELOG.md is empty.')
    recorded = json.loads((root / 'dev/tests/released_formats.json').read_text(encoding='utf-8'))
    import formats
    if recorded.get('formats') != formats.numbers():
        found.append('dev/tests/released_formats.json is not the numbers of the formats in this code. Update it in the release commit.')
    run = runner or (lambda args: subprocess.run(args, cwd=root, capture_output=True, text=True))
    status = run(['git', 'status', '--porcelain', '--untracked-files=no'])
    if status.returncode == 0 and status.stdout.strip():
        found.append('There are changes that are not committed.')
    tags = run(['git', 'tag', '--list', release.tag(version)])
    if tags.returncode == 0 and tags.stdout.strip():
        found.append(f'The tag {release.tag(version)} exists already.')
    return found


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    command = argv[0] if argv else 'notes'
    if command == 'notes':
        version = argv[1].lstrip('v') if len(argv) > 1 else release.VERSION
        entry = section((ROOT / 'CHANGELOG.md').read_text(encoding='utf-8'), version)
        if entry is None:
            print(f'CHANGELOG.md has no section for {version}.', file=sys.stderr)
            return 1
        print(entry[1])
        return 0
    if command == 'check':
        found = problems()
        for line in found:
            print('NOT READY: ' + line)
        if not found:
            print(f'READY: {release.tag()} can be tagged. Next: git tag -a {release.tag()} -m "melSanKel {release.VERSION}" && git push origin {release.tag()}')
        return 1 if found else 0
    print('Use: release_notes.py notes [VERSION] | check', file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main())
