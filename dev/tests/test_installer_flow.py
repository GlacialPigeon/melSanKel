#!/usr/bin/env python3
"""Execute the shell orchestrator: pause, partial-backup failure and safe continuation."""
import shutil,sys,tempfile
from pathlib import Path
from _shell_fixture import fixture,executable,terminal,REPO
with tempfile.TemporaryDirectory(prefix='melsankel-flow-') as temp:
    root=Path(temp);env=fixture(root)
    trace=root/'trace'
    common=root/'scripts/common.sh'
    with common.open('a') as out:out.write('\ncheck_host() { :; }\n')
    executable(root,'id','echo docker\n')
    executable(root,'docker','if [[ "$1" == ps ]]; then echo mlsk-autokuma; fi\n')
    executable(root,'sudo','if [[ "$1" == -n || "$1" == -v ]]; then exit 0; fi\nexec "$@"\n')
    executable(root,'tailscale','echo \'{"BackendState":"Running"}\'\n')
    executable(root,'mlsk',f'''echo "mlsk $*" >>"{trace}"; echo "list=$MLSK_SERVICE_LIST $*" >>"{root}/lists"
if [[ "$1 $2" == "backup now" && ! -f "{root}/allow-backup" ]]; then exit 1; fi
''')
    python=sys.executable
    executable(root,'python3',f'''case "$1" in
 */phase_state.py)
   if [[ "$2" == verify-* ]]; then echo "$2 $3" >>"{root}/looks"; fi
   if [[ "$2" == verify-finished && -f "{root}/changed-core" ]]; then exit "$(cat "{root}/changed-core")"; fi
   exit 0 ;;
 */installer_storage.py|*/host_guard.py|*/vault_account.py) exit 0 ;;
 */static_ip.py) echo static-ip >>"{trace}"; exit 0 ;;
 */backup_manager.py) if [[ "$2" == count ]]; then if [[ -f "{root}/no-backups" ]]; then echo 0; else echo 2; fi; else echo backup-setup >>"{trace}"; fi; exit 0 ;;
 */split_dns.py) shift; exec "{python}" -c 'import sys;sys.path.insert(0,"{REPO}/src");import domain_address;domain_address.public=lambda *_:None;import runpy;runpy.run_path("{REPO}/src/split_dns.py",run_name="__main__")' "$@" ;;
 */final_summary.py) echo summary >>"{trace}"; exit 0 ;;
esac
exec "{python}" "$@"
''')
    for name in ('preflight','permissions','system','tailscale-route','generate','dns-core','domain-cert','core','vault-cli','images','monitoring','phones','backup-timer','watch-timer'):
        body=f'#!/usr/bin/env bash\necho {name} >>"{trace}"\n'
        if name=='system':body+=f'touch "{root}/state/system.done"\n'
        (root/f'scripts/{name}.sh').write_text(body)
    # The steps with a manual part run as they are written.
    # Nobody can be asked about the domain here, so Split DNS is needed (test_domain_address.py has the other case).
    (root/'scripts/tailscale.sh').write_text(f'echo tailscale >>"{trace}"\n')
    for name in ('access','access-tailscale'):
        shutil.copyfile(REPO/f'scripts/{name}.sh',root/f'scripts/{name}.sh')
    command=['bash',str(REPO/'scripts/continue.sh'),str(root)]
    code,output=terminal(command,env,'2\n')
    assert code==0,output
    assert 'Choice:' in output and 'bash install.sh continue' in output
    # The owner sees numbered steps, never the internal phase names (T21).
    for heading in ('STEP 1/10: CHECK THIS SERVER','STEP 2/10: INSTALL THE SYSTEM','STEP 3/10: START DNS AND THE PROXY','STEP 4/10: KEEP THE SERVER ADDRESS',
                    'STEP 5/10: SET UP YOUR DOMAIN','STEP 6/10: START THE CORE SERVICES','STEP 7/10: CREATE YOUR ACCOUNTS','STEP 8/10: CONNECT FROM OUTSIDE'):
        assert heading in output,(heading,output)
    assert 'dns-core' not in output and 'tailscale-route' not in output
    assert 'Restrict to domain' in output and 'login.tailscale.com/admin/dns' in output
    # The first pause is the Split DNS confirmation of step 8: the steps before it are done.
    assert (root/'state/vault-connected.done').exists() and not (root/'state/outside.done').exists()
    assert trace.read_text().splitlines().count('static-ip')==1
    assert 'STEP 9/10' not in output
    first=output
    code,output=terminal(command,env,'1\n1\n1\n1\n')
    assert 'STEP 8/10' in output and 'STEP 7/10' not in output,'only what is not finished'
    assert code!=0,output
    assert (root/'state/backup-ready.done').exists() and not (root/'state/first-backup.done').exists()
    assert 'backup-timer' not in trace.read_text() and 'watch-timer' not in trace.read_text()
    lines=trace.read_text().splitlines()
    # The order of step 7: account, registration closed, the logins saved right away, then the alerts (11.4, R3; owner 25. 12. 2026).
    assert lines.index('mlsk start wud')<lines.index('mlsk vault signups close')
    assert lines.index('mlsk vault signups close')<lines.index('mlsk vault connect')<lines.index('mlsk internal wud-setup')
    assert lines.count('mlsk vault signups close')==1 and lines.count('mlsk core-summary')==1
    # Step 6 is one list of services: the title comes from the script, every command only adds its name.
    assert first.count('Starting services ...')==1 and 'Step 7 saves them in Vaultwarden.' in ' '.join(first.split())
    lists=(root/'lists').read_text().splitlines()
    for command_text in ('start ntfy','internal ntfy-init','kuma-setup','start wud','internal beszel-setup','start homepage'):
        assert 'list=1 '+command_text in lists,(command_text,lists)
    assert 'list= core-summary' in lists and 'list= vault signups close' in lists
    # 5b: the Uptime Kuma account is made in step 6 (K4); the alert channels follow the Telegram and WUD setup in step 7
    assert lines.index('mlsk start ntfy')<lines.index('mlsk internal ntfy-init')<lines.index('mlsk kuma-setup')<lines.index('mlsk start wud')<lines.index('mlsk internal beszel-setup')<lines.index('mlsk start homepage')
    assert lines.index('mlsk vault connect')<lines.index('mlsk internal ntfy-ready')<lines.index('mlsk internal wud-setup')<lines.index('mlsk kuma-channels')
    assert lines.count('mlsk kuma-setup')==1 and lines.count('mlsk kuma-channels')==1
    assert 'STEP 9/10: SET UP BACKUPS' in output
    assert 'dashboards' not in lines and 'full' not in lines
    assert not any('restore' in line for line in lines)
    (root/'allow-backup').touch()
    code,output=terminal(command,env,'')
    assert code==0,output
    lines=trace.read_text().splitlines()
    assert lines.count('core')==1 and lines.count('generate')==1 and lines.count('backup-setup')==1
    assert lines.count('static-ip')==1 and lines.count('mlsk vault signups close')==1
    assert (root/'state/first-backup.done').exists() and (root/'state/core-complete.done').exists()
    assert 'STEP 10/10: FINISH' in output
    assert lines.index('watch-timer')>max(i for i,v in enumerate(lines) if v=='mlsk backup now')
    assert 'phones' not in lines  # the phones are an optional item after the summary, not a step
    (root/'changed-core').write_text('6')
    summaries=lines.count('summary')
    (root/'looks').write_text('')
    code,output=terminal(command,env,'')
    assert code==2 and trace.read_text().splitlines().count('summary')==summaries,output
    assert 'Resume:' not in output,'phase_state.py has said how to go on'
    (root/'changed-core').write_text('2')
    code,output=terminal(command,env,'')
    assert code==2 and 'Resume:' in output and trace.read_text().splitlines().count('summary')==summaries,output
    assert trace.read_text().splitlines().count('core')==1
    # Everything finished is looked at once and together, not phase by phase.
    (root/'changed-core').unlink();(root/'looks').write_text('')
    code,output=terminal(command,env,'')
    assert code==0 and (root/'looks').read_text().split()==['verify-finished'],(output,(root/'looks').read_text())
    # A phase that runs again may have changed something: what comes after it is looked at on its own, as before.
    (root/'state/wud-started.done').unlink();(root/'looks').write_text('')
    code,output=terminal(command,env,'')
    looks=(root/'looks').read_text().splitlines()
    assert code==0 and looks[0].strip()=='verify-finished' and looks[1:]==['verify-live '+name for name in (
        'beszel-started','extras-started','homepage-started','backup-ready','first-backup','backup-timer','watch-timer')],looks
print('INSTALLER FLOW TEST OK: required manual pause, service order, partial backup blocks timers, safe continuation')

import re,subprocess
sys.path.insert(0,str(REPO/'src'))
import install_status as st
with tempfile.TemporaryDirectory(prefix='melsankel-status-') as temp:
    root=Path(temp);env={**fixture(root),'LC_ALL':'C.UTF-8'}
    executable(root,'docker','exit 1\n');executable(root,'tailscale','exit 1\n')
    command=['bash',str(REPO/'install.sh'),'status']
    result=subprocess.run(command,env=env,capture_output=True,text=True,check=True)
    rows=re.findall(r'^  (.) ([ 0-9]\d)  (.+?)(?:  +(.*))?$',result.stdout,re.M)
    assert [int(number) for _,number,_,_ in rows]==list(range(1,11)),result.stdout
    assert rows[0]==('→',' 1','Check this server','next') and {(mark,note) for mark,_,_,note in rows[1:]}=={(' ','')},rows
    assert '  0 of 10 steps are done. Continue with:\n\n    bash install.sh continue\n\nSERVER\n' in result.stdout,result.stdout
    assert '  Tailscale  not connected\n  Docker     does not answer\n' in result.stdout
    # Internal phase names and states are not shown to the owner (T21).
    for word in ('dns-core','vault-cli','kuma-connected','kuma-channels','phone-guide','core-complete','tailscale-route','PENDING','DONE'):
        assert word not in result.stdout,word
    # Without UTF-8 the steps still stand below each other.
    plain=subprocess.run(command,env={**env,'LC_ALL':'C'},capture_output=True,text=True,check=True).stdout
    assert '\n  [>]   1  Check this server' in plain and '\n        2  Install the system' in plain,plain
    env['MLSK_CONFIG']=str(root/'missing.toml')
    result=subprocess.run(command,env=env,capture_output=True,text=True)
    assert result.returncode==0 and 'has not started yet' in result.stdout and 'bash install.sh' in result.stdout,result
    done=[(number,name,'DONE') for number,name in enumerate(st.STEP_NAMES,1)]
    assert st.finished_text(done)==('All 10 steps are done.','') and all(line.startswith(('  ✓','  [OK]')) for line in st.render(done))
    middle=[*done[:2],(3,done[2][1],'IN PROGRESS'),*((number,name,'PENDING') for number,name,_ in done[3:])]
    assert st.finished_text(middle)[0]=='2 of 10 steps are done. Continue with:' and st.render(middle)[2].endswith('started')
print('STATUS TEST OK: ten numbered steps with their own names')
