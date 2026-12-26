#!/usr/bin/env python3
"""Everything that only a Raspberry Pi needs: the memory count of the kernel, and what the firmware says about heat and power.

The firmware starts the kernel with `cgroup_disable=memory`. Beszel then shows nothing about the containers and writes an error for
each of them every minute, and `mem_limit` of an application has no effect. Two options in the boot line turn the count on; a later
option wins. They need a restart. The journal knows which options were added, so the removal takes out only those and keeps every
other change of the file, also a later one.

    sudo python3 raspberry_pi.py enable     # step 2: adds what is missing, asks for a restart
"""
import os
import re
import stat
import sys
import tempfile
from pathlib import Path

import change_journal
import os_support
from terminal_format import status

CMDLINE = Path('/boot/firmware/cmdline.txt')
RESTART = Path('/run/reboot-required')
DISABLED = 'cgroup_disable=memory'
BOARD = 'Raspberry Pi'
OPTIONS = ('cgroup_enable=memory', 'cgroup_memory=1')


def _read(path):
    try:
        return Path(path).read_text()
    except OSError:
        return ''


def cgroup_memory_available(controllers: str, proc_cgroups: str) -> bool:
    """True when the kernel can enforce memory limits (cgroup v2 controller, or an enabled v1 entry)."""
    if 'memory' in controllers.split():
        return True
    for line in proc_cgroups.splitlines():
        fields = line.split()
        if len(fields) >= 4 and fields[0] == 'memory':
            return fields[3] == '1'
    return False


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
    return cgroup_memory_available(_read('/sys/fs/cgroup/cgroup.controllers') if controllers is None else controllers,
                                   _read('/proc/cgroups') if cgroups is None else cgroups)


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
    options = missing(os_support.model(), text, _read('/proc/cmdline'), counts)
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
    return _usable() and BOARD in os_support.model() and not counting() \
        and all(option in _first_line(CMDLINE.read_text(encoding='utf-8'))[0].split() for option in OPTIONS)


# --- what the firmware reports (`vcgencmd`), for `mlsk watch` ---

def temperature(run):
    """The processor in °C, or None: another board, or no answer. `run(command)` gives (exit code, output)."""
    code, out = run(['vcgencmd', 'measure_temp'])
    match = re.search(r'temp=([0-9.]+)', out) if code == 0 else None
    return float(match.group(1)) if match else None


LIMITS = ('under-voltage', 'processor speed capped', 'throttled', 'temperature limit')


def limit_causes(bits):
    """(power, heat): the names of the set bits by their cause. A slower processor is a result of one or the other:
    of a weak power supply when under-voltage is reported, otherwise of heat."""
    names = [name for index, name in enumerate(LIMITS) if bits >> index & 1]
    slower = [name for name in names if name in LIMITS[1:3]]
    power = [LIMITS[0], *slower] if LIMITS[0] in names else []
    heat = [LIMITS[3], *slower] if LIMITS[3] in names else [] if power else slower
    return power, heat


def limits(run):
    """((power, heat) now, (power, heat) since the start), or None. Bits 0 to 3 are "now", bits 16 to 19 "since the start"."""
    code, out = run(['vcgencmd', 'get_throttled'])
    match = re.search(r'0x([0-9a-fA-F]+)', out) if code == 0 else None
    if not match:
        return None
    bits = int(match.group(1), 16)
    return limit_causes(bits & 0xF), limit_causes(bits >> 16 & 0xF)


def main(argv):
    if argv != ['enable']:
        raise SystemExit('Use: raspberry_pi.py enable')
    try:
        enable()
    except (OSError, RuntimeError, ValueError) as error:
        # The services work without it, so the installation goes on.
        status('', f'Beszel will not show the memory of your services: {CMDLINE} could not be changed ({error}).', 'warning')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
