#!/usr/bin/env python3
"""Offline tests for root-owned, config-bound state markers."""
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"src"))
import phase_state

# A completed certificate phase can still ask for changed administrator credentials.
with tempfile.TemporaryDirectory() as temp:
    folder=Path(temp);client=folder/'mlsk'
    client.write_text('#!'+sys.executable+'\nprint("NPM administrator email:",flush=True)\nassert input()=="current@example.org"\n')
    client.chmod(0o755)
    import os,subprocess
    code='import phase_state;phase_state.load=lambda:{"paths":{"stacks_dir":"/unused"}};phase_state.verify_live("domain-cert")'
    env={**os.environ,'PATH':str(folder)+os.pathsep+os.environ['PATH'],'PYTHONPATH':str(Path(phase_state.__file__).parent)}
    result=subprocess.run([sys.executable,'-c',code],input='current@example.org\n',capture_output=True,text=True,env=env)
    assert result.returncode==0,result.stderr
    assert 'NPM administrator email:' in result.stdout,'An interactive certificate prompt was swallowed'

with tempfile.TemporaryDirectory() as tmp:
    state=Path(tmp)
    saved="config-A"
    with patch.object(phase_state,"STATUS",state),\
         patch.object(phase_state,"config_digest",side_effect=lambda: saved),\
         patch.object(phase_state.os,"geteuid",return_value=0),\
         patch.object(phase_state,"_root_owned",return_value=True),\
         patch.dict(phase_state.os.environ,{"SUDO_USER":"operator"}):
        phase_state.mark("system")
        assert phase_state.is_done("system")
        saved="config-B"
        assert not phase_state.is_done("system")
        saved="config-A"
        assert phase_state.is_done("system")
        assert not phase_state.is_done("generate")
        try:
            phase_state.path_for("../something")
        except ValueError:
            pass
        else: raise AssertionError("Phase traversal accepted")
        (state/"generate.done").symlink_to(state/"system.done")
        assert not phase_state.is_done("generate")
print("PHASE STATE TEST OK: root-only writer, fingerprint, stale config and symlink guard")

# R1: only a change of destinations or folder (the revision) invalidates the backup checkpoints; time, frequency,
# retention and limits do not (40.2 point 5).
with tempfile.TemporaryDirectory() as temp:
    import json
    root=Path(temp);(root/'_lab').mkdir()
    settings=root/'_lab/backup-settings.json'
    def write(revision,retain=7,time='03:00'):settings.write_text(json.dumps({'revision':revision,'retain':{'local':retain},'schedule':{'every':'day','time':time}}))
    write('aaa')
    with patch.object(phase_state,'STATUS',root/'status'),patch.object(phase_state,'load',return_value={'paths':{'stacks_dir':str(root)}}),patch.object(phase_state,'config_digest',return_value='workflow-v2'),patch.object(phase_state.os,'geteuid',return_value=0),patch.object(phase_state,'_root_owned',return_value=True),patch.dict(phase_state.os.environ,{'SUDO_USER':'operator'}):
        for name in ('system','backup-ready','first-backup','backup-timer'):phase_state.mark(name)
        write('aaa',retain=30,time='04:30')
        assert all(phase_state.is_done(name) for name in ('system','backup-ready','first-backup','backup-timer')),'a schedule or retention change must not invalidate anything'
        write('bbb',retain=30,time='04:30')
        assert phase_state.is_done('system') and phase_state.is_done('backup-timer')
        assert not phase_state.is_done('backup-ready') and not phase_state.is_done('first-backup')
print('BACKUP CHECKPOINT TEST OK: only a new destination or folder asks for a new test and a first backup (R1)')

with tempfile.TemporaryDirectory() as temp:
    root=Path(temp);cfg={'paths':{'stacks_dir':str(root)},'network':{'host_ip':'192.0.2.20'}}
    with patch.object(phase_state,'STATUS',root/'status'),patch.object(phase_state,'load',return_value=cfg), \
         patch.object(phase_state.os,'geteuid',return_value=0),patch.object(phase_state,'_root_owned',return_value=True), \
         patch.dict(phase_state.os.environ,{'SUDO_USER':'operator'}):
        for name in ('system','vault-connected','backup-ready','first-backup'):phase_state.mark(name)
        assert all(phase_state.is_done(name) for name in ('system','vault-connected','backup-ready','first-backup'))
        cfg['network']['host_ip']='192.0.2.99'
        assert not phase_state.is_done('system'),'A changed host must invalidate completed stages'
        assert not hasattr(phase_state,'_dashboard_choices')
print('CHECKPOINT DIGEST TEST OK: stages stay valid for the saved configuration and no dashboard exception remains')

# Telegram connected after an installation with ntfy only: step 7 is finished, although nobody could write the marker
import install_status
with tempfile.TemporaryDirectory() as temp:
    root=Path(temp);(root/'_lab').mkdir();cfg={'paths':{'stacks_dir':str(root)},'network':{'host_ip':'192.0.2.20'}}
    later=lambda:next(state for number,_,state in install_status.summary('both',exists=lambda _:False,done=phase_state.is_done) if number==7)
    with patch.object(phase_state,'STATUS',root/'status'),patch.object(phase_state,'load',return_value=cfg), \
         patch.object(phase_state.os,'geteuid',return_value=0),patch.object(phase_state,'_root_owned',return_value=True), \
         patch.dict(phase_state.os.environ,{'SUDO_USER':'operator'}):
        (root/'_lab/telegram.json').write_text(json.dumps({'token':'1:a','chat_id':5,'user_id':5}))
        phases=install_status.step_phases('ntfy')[6]
        for name in phases[:-1]:phase_state.mark(name)
        assert phases[-1]=='kuma-channels' and not phase_state.is_done('telegram-connected'),'a running installation still tests the connection'
        phase_state.mark('kuma-channels')
        assert phase_state.is_done('telegram-connected') and 'telegram-connected' in phase_state.finished() and later()=='DONE'
        for text in ('{}','no json','[]'):
            (root/'_lab/telegram.json').write_text(text)
            assert not phase_state.is_done('telegram-connected') and 'telegram-connected' not in phase_state.finished() and later()=='IN PROGRESS',text
print('TELEGRAM LATER OK: the saved connection finishes step 7')

import json
from types import SimpleNamespace
import final_summary,backup_manager
with tempfile.TemporaryDirectory() as name:
    root=Path(name);(root/'_lab').mkdir()
    cfg={'paths':{'stacks_dir':str(root)}}
    with patch.object(phase_state,'load',return_value=cfg),patch.object(phase_state.subprocess,'run',return_value=SimpleNamespace(stdout='')), \
         patch.object(final_summary,'service_state',return_value='STOPPED'):
        try:phase_state.verify_live('core')
        except RuntimeError as error:assert 'are not running. Start them:' in str(error)
        else:raise AssertionError('A completed marker concealed a stopped service')
    (root/'_lab/backup-result.json').write_text('{"targets":{"local":"VERIFIED","samba":"FAILED"},"last_success":{"local":1}}')
    with patch.object(phase_state,'load',return_value=cfg),patch.object(backup_manager,'selected',return_value=['local','samba']):
        try:phase_state.verify_live('first-backup')
        except RuntimeError as error:assert 'not verified in every place you chose' in str(error)
        else:raise AssertionError('A stale marker concealed a partial backup')
    # No backups on purpose (10.2): nothing to verify, and the timer is not expected.
    with patch.object(phase_state,'load',return_value=cfg),patch.object(backup_manager,'selected',return_value=[]):
        phase_state.verify_live('first-backup');phase_state.verify_live('backup-timer')

model={'services':{'app':{'container_name':'web'},'db':{'container_name':'database'}}}
with patch.object(final_summary.subprocess,'run',return_value=SimpleNamespace(stdout=json.dumps(model))):
    assert final_summary.service_state(Path('/tmp'),{'slug':'demo'},{'web'})=='STOPPED'
states=[{'State':{'Running':True}},{'State':{'Running':True,'Health':{'Status':'unhealthy'}}}]
with patch.object(final_summary.subprocess,'run',side_effect=[SimpleNamespace(stdout=json.dumps(model)),SimpleNamespace(stdout=json.dumps(states))]):
    assert final_summary.service_state(Path('/tmp'),{'slug':'demo'},{'web','database'})=='UNHEALTHY'

# --- the start of a continued installation: everything finished is looked at together, on one line -----------------------------
import contextlib,io,os,time
import install_status
channel_phases=[phase for step in install_status.step_phases('both')[:-1] for phase in step]


def continued(done,*,states=None,run=None,selected=('local',)):
    """The output and the error of verify_finished with these phases done; `states` of the services that do not run."""
    calls=[]
    def service_state(root,app,live):
        calls.append(app['slug']);return (states or {}).get(app['slug'],'RUNNING')
    def execute(argv,**options):
        calls.append(' '.join(argv[-2:]));return (run or (lambda argv,options:SimpleNamespace(returncode=0,stdout='')))(argv,options)
    with tempfile.TemporaryDirectory() as name:
        root=Path(name);(root/'_lab').mkdir();(root/'status').mkdir()
        (root/'_lab/backup-result.json').write_text('{"last_success":{"local":1}}')
        cfg={'paths':{'stacks_dir':str(root)},'system':{'username':'operator'},'notifications':{'channel':'both'}}
        out=io.StringIO()
        with patch.object(phase_state,'STATUS',root/'status'),patch.object(phase_state,'load',return_value=cfg), \
             patch.object(phase_state.os,'geteuid',return_value=0),patch.object(phase_state,'_root_owned',return_value=True), \
             patch.dict(os.environ,{'SUDO_USER':'operator','LC_ALL':'C.UTF-8'}), \
             patch.object(final_summary,'service_state',service_state),patch.object(phase_state.subprocess,'run',execute), \
             patch.object(backup_manager,'selected',return_value=list(selected)),patch.object(backup_manager,'local_directory'), \
             patch.object(backup_manager,'settings',return_value={'local':{'path':'/x'},'tested':['local'],'remotes':[]}), \
             contextlib.redirect_stdout(out),contextlib.redirect_stderr(out):
            for phase in done:phase_state.mark(phase)
            (root/'status/damaged.done').write_bytes(b'\xff');(root/'status/stale.done').write_text('old')
            assert sorted(phase_state.finished())==sorted(done)
            code=0
            with patch.object(sys,'argv',['phase_state.py','verify-finished']):code=phase_state.main()
    return code,out.getvalue(),calls


code,text,calls=continued(channel_phases)
assert (code,text)==(0,'  ✓ Steps 1 to 9 are finished\n'),(code,text)
services=[slug for slugs in phase_state.service_phases().values() for slug in slugs]
assert len(services)==10 and all(calls.count(slug)==1 for slug in services),calls
assert calls.count('docker ps')+calls.count('--format {{.Names}}')==1 and 'cert-check --quiet' in calls and 'internal autokuma-status' in calls
assert set(phase_state.OBSERVED)<=set(channel_phases)
for number,wanted in ((3,'Steps 1 to 3 are finished'),(2,'Steps 1 and 2 are finished'),(1,'Step 1 is finished')):
    code,text,_=continued([phase for step in install_status.step_phases('both')[:number] for phase in step])
    assert (code,text)==(0,f'  ✓ {wanted}\n'),(code,text)
assert continued([])==(0,'',[]),'a first installation says nothing'
# a phase in the middle is missing: only the steps before it count, everything that is finished is still looked at
code,text,calls=continued([phase for phase in channel_phases if phase!='domain-cert'])
assert text=='  ✓ Steps 1 to 4 are finished\n' and 'homepage' in calls,(text,calls)
# a service that stopped: what it is, what to do, and no line that says that all is well
code,text,calls=continued(channel_phases,states={'beszel':'STOPPED'})
assert code==phase_state.EXPLAINED and text=="""  ✗ beszel is not running. Start it:

    mlsk start beszel

  Then continue:

    bash install.sh continue

""",(code,text)
assert 'cert-check --quiet' not in calls,'the services are looked at first'
# several at once, together when the way on is the same
code,text,_=continued(channel_phases,states={'beszel':'STOPPED','mailpit':'STOPPED','pihole':'STOPPED','ntfy':'UNHEALTHY','wud':'NOT READY','homepage':'ERROR'})
for part in ('✗ pihole, mailpit and beszel are not running. Start them:\n\n    mlsk start pihole\n    mlsk start mailpit\n    mlsk start beszel\n',
             '✗ wud is still starting. Wait for it:\n\n    mlsk start wud\n','✗ ntfy does not work correctly. Restart it:\n\n    mlsk restart ntfy\n',
             '✗ Docker does not say whether homepage is running. Look at its log:\n\n    mlsk logs homepage\n'):
    assert part in text,(part,text)
assert text.count('bash install.sh continue')==1 and 'RUNNING' not in text
# a certificate that has something to say (it expires, or a sign-in is needed) speaks on the terminal, not behind the line
seen=[]
def certificate(argv,options):
    if 'cert-check' in argv:
        seen.append(options.get('capture_output',False))
        return SimpleNamespace(returncode=0,stdout='  Certificate expires soon\n' if options.get('capture_output') else None)
    return SimpleNamespace(returncode=0,stdout='')
code,text,_=continued(channel_phases,run=certificate)
assert code==0 and seen==[True,False] and 'Steps 1 to 9 are finished' in text,(seen,text)
# several services at a time
with patch.object(final_summary.subprocess,'run',return_value=SimpleNamespace(stdout='')):
    busy,most=[],[]
    def slow(root,app,live):
        busy.append(1);most.append(len(busy));time.sleep(0.03);busy.pop();return app['slug'].upper()
    with patch.object(final_summary,'service_state',slow):
        assert final_summary.service_states(Path('/'),[{'slug':s} for s in 'abcdef'])=={s:s.upper() for s in 'abcdef'} and max(most)>1
print('LIVE CHECKPOINT TEST OK: stopped services, failed destinations and unhealthy auxiliary containers block completion')
