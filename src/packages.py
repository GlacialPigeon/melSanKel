"""The package system (apt and dpkg: Debian, Ubuntu, Raspberry Pi OS), in one place for the Python part.

Mostly the commands and how to read their answers: who runs them (as root, with sudo, with a log) differs. The Bash part is
scripts/packages.sh."""
import re
import subprocess

_WAIT = ['-o', 'DPkg::Lock::Timeout=300']  # another package program may be busy, for example the automatic updates

UPDATE = ['apt-get', *_WAIT, 'update']
LIST = ['dpkg-query', '-W', '-f=${Package} ${Version} ${db:Status-Status}\n']
MANUAL = ['apt-mark', 'showmanual']
ARCHITECTURE = ['dpkg', '--print-architecture']


def install(*names) -> list[str]:
    return ['apt-get', *_WAIT, 'install', '-y', '--no-install-recommends', *names]


def purge(*names) -> list[str]:
    return ['apt-get', *_WAIT, '-y', 'purge', *names]


def purge_by_hand(*names) -> str:
    """The command for a person."""
    return 'sudo apt-get purge ' + ' '.join(names)


def purge_plan(*names) -> list[str]:
    """Nothing is removed: `removed_by_plan` reads what would go."""
    return ['apt-get', '-s', 'purge', *names]


def removed_by_plan(output: str) -> set[str]:
    return set(re.findall(r'^(?:Remv|Purg)\s+(\S+)', output, re.M))


def mark_automatic(*names) -> list[str]:
    return ['apt-mark', 'auto', *names]


def state(name) -> list[str]:
    return ['dpkg-query', '-W', '-f=${db:Status-Status}', name]


def is_installed(name: str) -> bool:
    result = subprocess.run(state(name), capture_output=True, text=True, check=False)
    return result.returncode == 0 and result.stdout.strip() == 'installed'


def versions(output: str) -> dict[str, str]:
    """{package: version} of the installed ones, from the answer to LIST."""
    rows = (line.split() for line in output.splitlines())
    return {row[0]: row[1] for row in rows if len(row) == 3 and row[2] == 'installed'}
