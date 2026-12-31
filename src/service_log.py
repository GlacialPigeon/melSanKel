"""What a service writes (`mlsk logs`), as a person can read and share it: the local time, no secrets, no control characters."""
import datetime
import json
import os
import re
import signal
import subprocess
import sys

import redact
import terminal_format

# `mlsk-ntfy  | 2026-12-25T13:55:31.291234567Z text`, as `docker compose logs --timestamps` writes it.
LINE = re.compile(r'^(?P<container>\S+)\s*\| (?:(?P<time>\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.\d+)?(?P<zone>Z|[+-]\d\d:\d\d)(?: |$))?(?P<text>.*)$')
_ANSI = re.compile(r'\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-_])')
_CONTROL = re.compile(r'[\x00-\x08\x0b-\x1f\x7f]')
ARGUMENTS = ('logs', '--tail', '100', '-f', '--timestamps', '--no-color')
PAST = tuple(word for word in ARGUMENTS if word != '-f')  # into a file or another program: what is there, and the end


def containers(listed):
    """The names in the answer of `docker compose ps --format json`: one object on every line, or one list."""
    listed = listed.strip()
    rows = json.loads(listed) if listed.startswith('[') else [json.loads(line) for line in listed.splitlines()]
    return [row['Name'] for row in rows]


def readable(line, width=0):
    """One line of Compose as it is shown. `width`: of the column with the containers, 0 when the service has only one."""
    # Colours go first: inside `token=...` they would hide the secret from the patterns.
    line = _CONTROL.sub('', _ANSI.sub('', line.rstrip('\r\n')))
    match = LINE.match(line)
    if not match:
        return redact.redact_secrets(line)
    moment = ''
    if match['time']:
        moment = terminal_format.format_time(datetime.datetime.fromisoformat(match['time'] + match['zone'].replace('Z', '+00:00')))
    container = match['container'].ljust(width) + '  ' if width else ''
    return f"{moment:<16}  {container}{redact.redact_secrets(match['text'])}"


def follow(name, argv, containers, wait=True):
    """Show the recent lines and, with `wait`, the new ones until Ctrl+C. `containers`: the names of all containers of the service."""
    terminal_format.heading(name + ' log')
    terminal_format.output(f"  The last 100 lines{' of every container' if len(containers) > 1 else ''}" + (', new ones follow. Stop with Ctrl+C.' if wait else '.'))
    terminal_format.blank_line()
    width = max(map(len, containers)) if len(containers) > 1 else 0
    process = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors='replace')
    try:
        for line in process.stdout:
            terminal_format.literal(readable(line, width))
            sys.stdout.flush()
        code = process.wait()
    except KeyboardInterrupt:
        # The terminal has written ^C: what follows starts on a line of its own.
        terminal_format.after_input()
        terminal_format.blank_line()
        return
    except BrokenPipeError:  # `mlsk logs ntfy | head` has read enough
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return
    finally:
        if process.poll() is None:
            process.send_signal(signal.SIGINT)
            try:
                process.wait(5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        process.stdout.close()
    if code:
        raise subprocess.CalledProcessError(code, argv)
