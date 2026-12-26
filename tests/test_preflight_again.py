#!/usr/bin/env python3
"""`bash install.sh preflight` after the installation: the server is not told that its own Docker must go."""
import subprocess
import tempfile
from pathlib import Path
from _shell_fixture import REPO, executable, fixture

for done, wanted, command in ((('system',), 'has passed the check already', 'bash install.sh continue'),
                              (('system', 'core-complete'), 'melSanKel is already installed on this server', 'mlsk doctor'),
                              ((), 'the check runs', '')):
    with tempfile.TemporaryDirectory(prefix='melsankel-preflight-') as temp:
        root = Path(temp)
        env = {**fixture(root), 'LC_ALL': 'C.UTF-8'}
        with (root / 'scripts/common.sh').open('a') as out:
            out.write('\ncheck_host() { :; }\n')
        executable(root, 'sudo', 'echo "the check runs"\n')
        for name in done:
            (root / f'state/{name}.done').touch()
        result = subprocess.run(['bash', str(REPO / 'scripts/preflight.sh'), str(root)], env=env, capture_output=True, text=True)
        assert result.returncode == 0 and wanted in result.stdout, (done, result)
        assert ('the check runs' in result.stdout) is (not done), 'after step 2 Docker and the ports are our own'
        if command:
            assert f'\n\n    {command}\n' in result.stdout, result.stdout
print('PREFLIGHT AGAIN OK: before the installation it checks, afterwards it says what to use')
