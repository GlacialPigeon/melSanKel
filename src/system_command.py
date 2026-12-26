"""Run a tool of the system without its output: the person sees it only when the tool fails."""
from __future__ import annotations

import subprocess

TAIL_LINES = 20


def quiet(args, *, check=True):
    """Run `args`. A failure raises RuntimeError with the last lines the tool wrote; with check=False it is ignored."""
    command = [str(part) for part in args]
    result = subprocess.run(command, capture_output=True, text=True)
    if check and result.returncode:
        lines = ((result.stdout or '') + (result.stderr or '')).strip().splitlines()[-TAIL_LINES:]
        raise RuntimeError(' '.join(command) + ' failed.' + ''.join('\n' + line for line in lines))
    return result
