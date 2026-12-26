"""Whether the containers of one user application are in a good state.

One reading for `mlsk watch` (applications without a web address) and `mlsk selftest` (every deployed
application). `run(args) -> (code, output)` is the caller's way of running a command."""
from __future__ import annotations

import app_registry

BAD_STATES = ('restarting', 'dead', 'paused', 'created')


def problems(run, slug: str):
    """(None, problems) when Docker answers, (reason, []) when it does not. `problems` is empty for a healthy application."""
    code, ids = run(['docker', 'ps', '-aq', '--filter', 'label=com.docker.compose.project=' + app_registry.project_name(slug)])
    if code != 0:
        return 'Docker does not answer', []
    if not ids.split():
        return None, ['containers are missing']
    code, out = run(['docker', 'inspect', '--format',
                     '{{.State.Status}}|{{.State.ExitCode}}|{{if .State.Health}}{{.State.Health.Status}}{{end}}', *ids.split()])
    if code != 0:
        return 'Docker does not answer', []
    found = set()
    for line in out.splitlines():
        status, _, rest = line.partition('|')
        exit_code, _, health = rest.partition('|')
        if status in BAD_STATES or (status == 'exited' and exit_code not in ('0', '')):
            found.add(status)
        elif health == 'unhealthy':
            found.add('unhealthy')
    return None, sorted(found)
