"""Use real terminal helpers with isolated state and mocked host commands."""
import os
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'src'))
from setup_config import save
from _sample_config import sample_config
REPO=Path(__file__).resolve().parents[2]

def fixture(root):
    (root/'scripts').mkdir();(root/'state').mkdir();(root/'bin').mkdir();(root/'stacks').mkdir()
    (root/'scripts/terminal.sh').symlink_to(REPO/'scripts/terminal.sh')
    (root/'scripts/packages.sh').symlink_to(REPO/'scripts/packages.sh')
    (root/'src').symlink_to(REPO/'src',target_is_directory=True)
    cfg=sample_config();cfg['notifications']={'channel':'ntfy'}
    config=root/'config/config.toml';save(config,cfg)
    (root/'scripts/common.sh').write_text(f'''source "{REPO}/scripts/common.sh" "$1"
STATE_DIR="{root}/state"
LAB_DIR="{root}/stacks"
need_user() {{ :; }}
requires() {{ [[ -f "$STATE_DIR/$1.done" ]]; }}
has_completed() {{ [[ -f "$STATE_DIR/$1.done" ]]; }}
finished_phases() {{ local f; for f in "$STATE_DIR"/*.done; do basename "$f" .done; done | tr '\\n' ' '; }}
mark_step() {{ touch "$STATE_DIR/$1.done"; }}
''')
    return {**os.environ,'PATH':str(root/'bin')+os.pathsep+os.environ['PATH'],'MLSK_CONFIG':str(config)}

def executable(root,name,content):
    path=root/'bin'/name;path.write_text('#!/usr/bin/env bash\n'+content);path.chmod(0o755)

def terminal(command,env,answers):
    import subprocess
    master,slave=os.openpty()
    try:
        process=subprocess.Popen(command,env=env,stdin=slave,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
        os.close(slave);slave=-1
        os.write(master,answers.encode())
        output=process.communicate(timeout=30)[0]
        return process.returncode,output
    finally:
        os.close(master)
        if slave>=0:os.close(slave)
