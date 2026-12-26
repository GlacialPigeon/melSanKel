#!/usr/bin/env python3
"""A failed step shows its log pointer; the Resume block is printed once, by the caller (I2)."""
import subprocess,tempfile
from pathlib import Path
from _shell_fixture import fixture

with tempfile.TemporaryDirectory(prefix='melsankel-stepfail-') as name:
    root=Path(name);env=fixture(root)
    script=root/'scripts/failing.sh'
    script.write_text('#!/usr/bin/env bash\nsource "$1/scripts/common.sh" "$1"\n'
                      'run_step "Install something" bash -c \'echo "partial line"; exit 9\'\n')
    result=subprocess.run(['bash',str(script),str(root)],env=env,capture_output=True,text=True)
    text=result.stdout+result.stderr
    assert result.returncode!=0,text
    assert 'Install something failed' in text and 'partial line' in text,text
    assert 'Details:' in text and 'install-details.log' in text and '(step S01)' in text,text
    assert 'Resume' not in text,text   # run_step never prints it; the phase runner does, once
    assert (root/'install-events.jsonl').is_file() and (root/'install-details.log').is_file()

    # The phase runner prints exactly one Resume block for a failing phase.
    caller=root/'scripts/phase-fail.sh'
    caller.write_text('#!/usr/bin/env bash\nsource "$1/scripts/common.sh" "$1"\nsource "$1/scripts/terminal.sh"\n'
                      'run_action() { local code; if "$@"; then return 0; else code=$?; fi; resume_install_err; exit "$code"; }\n'
                      'run_action bash "$1/scripts/failing.sh" "$1"\n')
    result=subprocess.run(['bash',str(caller),str(root)],env=env,capture_output=True,text=True)
    text=result.stdout+result.stderr
    assert result.returncode==9 or result.returncode!=0,text
    assert text.count('Resume')==1 and 'bash install.sh continue' in text,text
print('STEP FAILURE TEST OK: label, last lines, log path and step ID shown; Resume printed exactly once')
