#!/usr/bin/env python3
"""Run one installation step: progress on screen, raw output in the log, an event.

    python3 steps.py run --root CLONE --phase PHASE --label LABEL -- COMMAND...
    python3 steps.py phase-done --root CLONE --phase PHASE --seconds N

What the user sees: the label, a spinner with elapsed time on a long step (one
line per step without a terminal), then `✓ done (12 s)` or `✗ label failed`
followed by the last lines of output and the path of the details log. The raw
output goes to `install-details.log` under a `== S07 ... ==` header and the
step is appended to `install-events.jsonl` with its duration and exit code.
"""
import argparse
import collections
import subprocess
import sys
import time
from pathlib import Path

import events
import pull_problem
from redact import redact_secrets
from terminal_format import Progress, color, format_duration, note, output

TAIL_LINES = 20


def _details_pointer(root, step_id, stream):
    path = color(str(events.details_path(root)), 'cyan', file=stream)
    output(f'  Details: {path} (step {step_id})', file=stream)


def execute(root, phase, label, command, *, done=None, hidden=False, indent='  ', env=None):
    """Run `command` as one step and return its exit code. `done` replaces the label when it succeeded;
    a `hidden` step leaves no line then. A failure is always shown."""
    root = Path(root)
    step_id = events.next_step_id(root)
    started_at = events.now()
    started = time.monotonic()
    collected = []
    tail = collections.deque(maxlen=TAIL_LINES)
    code = 0
    with Progress(label, indent=indent) as progress:
        try:
            process = subprocess.Popen(
                [str(part) for part in command], stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, errors='replace', bufsize=1, env=env)
        except OSError as exc:
            collected.append(f'Cannot run the command: {exc}')
            tail.append(collected[-1])
            code = 127
        else:
            try:
                for line in process.stdout:
                    collected.append(line)
                    tail.append(line.rstrip('\n'))
                code = process.wait()
            except KeyboardInterrupt:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                collected.append('Interrupted by Ctrl+C.\n')
                tail.append('Interrupted by Ctrl+C.')
                code = 130
            finally:
                process.stdout.close()
        seconds = time.monotonic() - started
        if code == 0 and hidden:
            progress.clear()
        elif code == 0:
            progress.done(True, done)
        else:
            progress.done(False, f'{label} failed')
    shown_command = events.printable_command(command)
    events.write_details(root, step_id, label, shown_command, collected, code, seconds)
    events.append_event(root, {
        'kind': 'step', 'id': step_id, 'phase': phase, 'label': label,
        'command': shown_command, 'started': started_at.isoformat(timespec='seconds'),
        'duration_s': round(seconds, 1), 'exit_code': code,
        'result': 'OK' if code == 0 else 'FAILED'})
    if code != 0:
        for line in tail:
            output('    ' + redact_secrets(line), file=sys.stderr)
        if pull_problem.limited('\n'.join(tail)):
            output('  ' + pull_problem.LIMIT, file=sys.stderr)
        _details_pointer(root, step_id, sys.stderr)
    return code


def phase_done(root, phase, seconds, *, quiet_below=10.0, quiet=False):
    """Record a finished phase; say how long it took when that is worth saying.

    `quiet`: the phase waited for the person, or its only line has shown the time already.
    """
    events.append_event(root, {'kind': 'phase', 'phase': phase,
                               'duration_s': round(seconds, 1), 'result': 'OK'})
    if seconds >= quiet_below and not quiet:
        note(f'Took {format_duration(seconds)}.')


def main(argv=None):
    parser = argparse.ArgumentParser(prog='steps.py')
    sub = parser.add_subparsers(dest='action', required=True)
    run = sub.add_parser('run')
    run.add_argument('--root', required=True)
    run.add_argument('--phase', default='')
    run.add_argument('--label', required=True)
    run.add_argument('--done')
    run.add_argument('--hidden', action='store_true')
    run.add_argument('command', nargs=argparse.REMAINDER)
    done = sub.add_parser('phase-done')
    done.add_argument('--root', required=True)
    done.add_argument('--phase', required=True)
    done.add_argument('--seconds', type=float, required=True)
    done.add_argument('--quiet', action='store_true')
    args = parser.parse_args(argv)
    if args.action == 'run':
        command = args.command[1:] if args.command[:1] == ['--'] else args.command
        if not command:
            parser.error('a command is required after --')
        return execute(args.root, args.phase, args.label, command, done=args.done, hidden=args.hidden)
    phase_done(args.root, args.phase, args.seconds, quiet=args.quiet)
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
