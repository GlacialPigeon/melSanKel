"""One major version up for Nextcloud (`mlsk nextcloud upgrade`), with the way back.

Nextcloud changes its database and its own files during an upgrade and cannot go back. So everything it can change is copied aside first, while it
stands still: the program, the settings, the apps and the database as real copies, the files of the people as hard links, which take no space
and no time. When the new version does not run, or without the app for the shared folders, that copy takes the place of everything."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import core_images
import pin_images

SERVICE = 'nextcloud'
IMAGE = re.compile(r'(?m)^(\s*image:\s*["\']?)nextcloud:[^\s"\']+')
ONLY = re.compile(r'\^\d+(?=\$\$|\\\.)')


class Failed(RuntimeError):
    """The new version did not work; the old one is back."""


def next_version(current: int, resolve=pin_images.resolve) -> dict | None:
    """The image of the next major version, or None when there is none yet."""
    try:
        return resolve(f'{SERVICE}/next', SERVICE, str(current + 1))
    except pin_images.RegistryError as error:
        if 'HTTP 404' in str(error):
            return None
        raise RuntimeError('The list of versions cannot be read. Check the internet connection, then try again.') from None


def reference(image: dict, major: int, mode: str) -> str:
    return f'{SERVICE}:{major}' if mode == 'latest' else core_images.reference(image, 'verified')


def new_compose(text: str, image: str, major: int) -> str:
    """The same file with the new image for both containers, and What's Up Docker follows the new series."""
    lines, block = [], ''
    for line in IMAGE.sub(lambda match: match[1] + image, text).splitlines(keepends=True):
        named = re.match(r'  (\w+):\s*$', line)
        block = named[1] if named else block
        lines.append(ONLY.sub(f'^{major}', line) if 'wud.tag.include' in line and block in ('app', 'cron') else line)
    return ''.join(lines)


def _tree(source: Path, target: Path, link) -> None:
    """A copy with owners, modes and times. `link(relative)`: this folder only as hard links."""
    def walk(here: Path, there: Path, relative: str, linked: bool):
        there.mkdir()
        for child in here.iterdir():
            inside = f'{relative}/{child.name}' if relative else child.name
            if child.is_symlink():
                os.symlink(os.readlink(child), there / child.name)
                os.chown(there / child.name, child.lstat().st_uid, child.lstat().st_gid, follow_symlinks=False)
            elif child.is_dir():
                walk(child, there / child.name, inside, linked or link(inside))
            elif child.is_file():
                if linked:
                    os.link(child, there / child.name)
                else:
                    shutil.copy2(child, there / child.name)
                    os.chown(there / child.name, child.stat().st_uid, child.stat().st_gid)
        shutil.copystat(here, there)
        os.chown(there, here.stat().st_uid, here.stat().st_gid)
    walk(source, target, '', False)


def _only_linked(relative: str) -> bool:
    """The files of the people and the previews. Nextcloud replaces a file, it does not write into it."""
    parts = Path(relative).parts
    if parts[:2] != ('html', 'data') or len(parts) < 3:
        return False
    return not parts[2].startswith('appdata_') or parts[3:4] == ('preview',)


def size_aside(folder: Path) -> int:
    total = 0
    for here, folders, files in os.walk(folder):
        relative = str(Path(here).relative_to(folder))
        folders[:] = [name for name in folders if not _only_linked(name if relative == '.' else f'{relative}/{name}')]
        total += sum((Path(here) / name).lstat().st_size for name in files)
    return total


def set_aside(folder: Path, aside: Path) -> None:
    shutil.rmtree(aside, ignore_errors=True)
    try:
        _tree(folder, aside, _only_linked)
    except BaseException:
        shutil.rmtree(aside, ignore_errors=True)
        raise


def bring_back(folder: Path, aside: Path) -> None:
    """The folder itself stays, so the uninstall still knows it."""
    for child in list(folder.iterdir()):
        shutil.rmtree(child) if child.is_dir() and not child.is_symlink() else child.unlink()
    for child in list(aside.iterdir()):
        shutil.move(str(child), str(folder / child.name))
    shutil.rmtree(aside)


def write_compose(folder: Path, image: str, major: int) -> None:
    file = folder / 'compose.yaml'
    before, new = file.stat(), folder / '.compose.new'
    new.write_text(new_compose(file.read_text(encoding='utf-8'), image, major), encoding='utf-8')
    os.chown(new, before.st_uid, before.st_gid)
    new.chmod(before.st_mode & 0o777)
    new.replace(file)


def forget_restored_image(root: Path) -> None:
    """After a restore the image of the backup is named in a file of its own, and that one would win."""
    listed = root / '_lab/restored-images.json'
    if listed.exists():
        images = {name: image for name, image in json.loads(listed.read_text()).items() if name.partition('/')[0] != SERVICE}
        listed.write_text(json.dumps(images, indent=2) + '\n')
    (root / SERVICE / 'compose.restore.yaml').unlink(missing_ok=True)


def run(root: Path, image: str, major: int, host) -> None:
    """`host`: stop(), start(), works(major) -> '' or what is wrong. The caller has asked, and the image is here."""
    folder, aside = root / SERVICE, root / '_lab/nextcloud-before-upgrade'
    host.stop()
    try:
        set_aside(folder, aside)
    except BaseException:
        host.start()
        raise
    try:
        forget_restored_image(root)
        write_compose(folder, image, major)
        host.start()
        wrong = host.works(major)
        if wrong:
            raise RuntimeError(wrong)
    except BaseException as error:
        host.stop()
        bring_back(folder, aside)
        host.start()
        if isinstance(error, (OSError, RuntimeError, subprocess.SubprocessError, SystemExit)):
            raise Failed(str(error)) from None
        raise
    shutil.rmtree(aside)
