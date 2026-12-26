#!/usr/bin/env python3
"""Raspberry Pi: let the kernel count the memory of every container.

The firmware starts the kernel with `cgroup_disable=memory`. Beszel then shows nothing about the containers and writes an error for
each of them every minute, and `mem_limit` of an application has no effect. Two options in the boot line turn the count on; a later
option wins. They need a restart. The journal knows which options were added, so the removal takes out only those and keeps every
other change of the file, also a later one.

    sudo python3 kernel_memory.py enable     # step 2: adds what is missing, asks for a restart
"""
import os
import stat
import sys
import tempfile
from pathlib import Path

import change_journal
import host_checks
from terminal_format import status

CMDLINE = Path('/boot/firmware/cmdline.txt')
RESTART = Path('/run/reboot-required')
DISABLED = 'cgroup_disable=memory'
BOARD = 'Raspberry Pi'
OPTIONS = ('cgroup_enable=memory', 'cgroup_memory=1')


def _first_line(text):
    first, _, rest = text.partition('\n')
    return first, text[len(first):] if rest or text.endswith('\n') else ''


def added(text, options):
    """The boot line with `options` at its end. Everything stays on the first line: the firmware reads no other."""
    first, rest = _first_line(text)
    return ' '.join([first.rstrip(), *options]) + rest


def removed(text, options):
    """The boot line without `options`, each taken out once; the rest of the file stays as it is."""
    first, rest = _first_line(text)
    for option in options:
        words = first.split(' ')
        if option in words:
            words.reverse()
            words.remove(option)  # the last one: melSanKel adds at the end
            first = ' '.join(reversed(words))
    return first + rest


def counting(controllers=None, cgroups=None):
    read = host_checks._read
    return host_checks.cgroup_memory_available(read('/sys/fs/cgroup/cgroup.controllers') if controllers is None else controllers,
                                               read('/proc/cgroups') if cgroups is None else cgroups)


def missing(model, text, running, counts):
    """The options that the boot line needs. `running`: the line the kernel was started with, `counts`: it counts the memory now."""
    if BOARD not in model or counts and DISABLED not in running.split():
        return []
    words = _first_line(text)[0].split()
    return [option for option in OPTIONS if option not in words]


def _usable():
    return CMDLINE.is_file() and not CMDLINE.is_symlink()


def _write(text):
    """Replace the file in one step. The boot partition is FAT: it keeps no owner and no mode."""
    descriptor, name = tempfile.mkstemp(prefix='.melsankel-', dir=CMDLINE.parent)
    try:
        with os.fdopen(descriptor, 'w', encoding='utf-8') as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(name, stat.S_IMODE(CMDLINE.stat().st_mode))
        os.replace(name, CMDLINE)
    finally:
        if os.path.exists(name):
            os.unlink(name)
    if CMDLINE.read_text(encoding='utf-8') != text:
        raise RuntimeError(f'{CMDLINE} was not written completely.')


def enable():
    """Add the missing options. True when something was changed."""
    if not _usable():
        return False
    text = CMDLINE.read_text(encoding='utf-8')
    counts = counting()
    options = missing(host_checks._model(), text, host_checks._read('/proc/cmdline'), counts)
    if not options or not text.strip():
        return False
    change_journal.record_kernel_options(str(CMDLINE), options, 'planned')
    try:
        _write(added(text, options))
    except (OSError, RuntimeError):
        if CMDLINE.read_text(encoding='utf-8') != text:
            CMDLINE.write_text(text, encoding='utf-8')
        raise
    change_journal.record_kernel_options(str(CMDLINE), options, 'applied')
    if not counts and not RESTART.exists():
        RESTART.write_text('*** System restart required ***\n')
    return True


def undo(events):
    """Take out the options that melSanKel added. Returns the results for the removal."""
    recorded = [e for e in events if e.get('kind') == 'kernel_options']
    if not recorded:
        return []
    options = [option for option in OPTIONS if any(option in e['added'] for e in recorded)]
    try:
        text = CMDLINE.read_text(encoding='utf-8')
        clean = removed(text, options)
        if clean != text:
            _write(clean)
    except (OSError, RuntimeError, UnicodeDecodeError):
        return [{'path': str(CMDLINE), 'status': 'MANUAL_REVIEW', 'detail': 'Take out by hand: ' + ' '.join(options)}]
    return [{'path': str(CMDLINE), 'status': 'REVERTED'}]


def waiting():
    """The options are in place, only the restart is missing."""
    return _usable() and BOARD in host_checks._model() and not counting() \
        and all(option in _first_line(CMDLINE.read_text(encoding='utf-8'))[0].split() for option in OPTIONS)


def main(argv):
    if argv != ['enable']:
        raise SystemExit('Use: kernel_memory.py enable')
    try:
        enable()
    except (OSError, RuntimeError, ValueError) as error:
        # The services work without it, so the installation goes on.
        status('', f'Beszel will not show the memory of your services: {CMDLINE} could not be changed ({error}).', 'warning')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
