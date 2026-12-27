#!/usr/bin/env python3
"""Partial destination failure, independent uploads and exact service restart verification."""
import json,os,sys,tempfile
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'src'))
import notifications
import catalogue
import backup_manager as backup
with tempfile.TemporaryDirectory() as temp:
    root=Path(temp);(root/'wud').mkdir();(root/'ntfy').mkdir()
    (root/'ntfy/.env').write_text('NTFY_PUBLISHER_USER="publisher"\nNTFY_PUBLISHER_PASSWORD="secret"\nNTFY_PUBLISHER_TOKEN="tk_test"\n')
    path=root/'wud/notifications.env';path.write_text('CUSTOM="keep"\nWUD_TRIGGER_NTFY_MEL_MODE="single"\n')
    with patch.object(notifications,'root',return_value=root),patch.object(notifications,'channel',return_value='ntfy'), \
         patch.object(notifications,'load',return_value={'domain':{'name':'test.duckdns.org'}}):
        notifications.configure_wud()
        values=catalogue.read_env(path)
        assert values['CUSTOM']=='keep' and values['WUD_TRIGGER_NTFY_MEL_MODE']=='single'
        # N8: over the Docker network, as the publisher, to the information topic; no administrator login
        assert values['WUD_TRIGGER_NTFY_MEL_URL']=='http://ntfy' and values['WUD_TRIGGER_NTFY_MEL_TOPIC']=='lab-info'
        assert values['WUD_TRIGGER_NTFY_MEL_AUTH_TOKEN']=='tk_test' and 'WUD_TRIGGER_NTFY_MEL_AUTH_USER' not in values and 'secret' not in path.read_text()
        inode=path.stat().st_ino;notifications.configure_wud();assert path.stat().st_ino==inode
print('WUD NOTIFICATION TEST OK: WUD settings survive configuration')

import hashlib
with tempfile.TemporaryDirectory() as temp:
    root=Path(temp)
    def archive(day,valid=True):
        path=root/f'melsankel-202610{day}T030000Z-full.tar.gz.age';path.write_bytes(day.encode())
        if valid:Path(str(path)+'.sha256').write_text(hashlib.sha256(path.read_bytes()).hexdigest()+'  '+path.name+'\n')
        return path
    old=archive('28');current=archive('29');future=archive('30');invalid=archive('31',False)
    with patch.object(backup,'local_directory',return_value=root):backup.retain_local(1,keep=current)
    assert current.exists() and invalid.exists() and not old.exists() and not future.exists()
    remote_files={p.name:p.read_text() for p in root.iterdir()}
    remote_files[future.name]='future'
    remote_files[future.name+'.sha256']=hashlib.sha256(b'future').hexdigest()+'  '+future.name+'\n'
    def remote(*args,capture=False):
        if args[0]=='lsjson':return json.dumps([{'Name':n,'Size':len(v)} for n,v in remote_files.items()])
        name=args[1].rsplit('/',1)[-1]
        if args[0]=='cat':return remote_files[name]
        if args[0]=='deletefile':remote_files.pop(name)
    with patch.object(backup,'remote_path',return_value='remote:backups'),patch.object(backup,'rclone',side_effect=remote):
        backup.retain_remote('samba',1,keep=current)
    assert current.name in remote_files and invalid.name in remote_files and future.name not in remote_files
    try:
        with patch.object(backup,'local_directory',return_value=root):backup.retain_local(1,keep='missing.age')
    except RuntimeError:pass
    else:raise AssertionError('Retention must refuse a missing newly verified archive')
print('RETENTION TEST OK: verified new copy survives clock rollback and invalid archives do not displace it')

import pwd
from types import SimpleNamespace
with tempfile.TemporaryDirectory() as temp:
    root=Path(temp);old='melsankel-20261030T030000Z-full.tar.gz.age';new='melsankel-20261031T030000Z-full.tar.gz.age'
    files={old:b'valid',old+'.sha256':(hashlib.sha256(b'valid').hexdigest()+'  '+old+'\n').encode(),new:b'corrupt',new+'.sha256':(('0'*64)+'  '+new+'\n').encode()}
    def remote(*args,capture=False):
        if args[0]=='lsjson':return json.dumps([{'Name':n,'Size':len(v)} for n,v in files.items()])
        if args[0]=='copyto':Path(args[2]).write_bytes(files[args[1].rsplit('/',1)[-1]])
    cfg={'system':{'username':pwd.getpwuid(os.getuid()).pw_name}}
    with patch.object(backup,'local_directory',return_value=root),patch.object(backup,'staging_directory',return_value=root),patch.object(backup,'settings',return_value={'limits':{}}), \
         patch.object(backup,'configured',return_value=cfg),patch.object(backup,'remote_path',return_value='remote:backups'), \
         patch.object(backup,'rclone',side_effect=remote):
        try:
            with backup.downloaded_latest('samba') as source:
                assert source.name==old and source.is_file() and not (source.parent/new).exists()
                raise KeyboardInterrupt()
        except KeyboardInterrupt:pass
        assert not list(root.iterdir()),'Interrupted remote tests left downloaded archives behind'
    (root/'_lab').mkdir();(root/'_lab/apps.json').write_text('[]')
    (root/'incoming').mkdir();(root/'incoming/legacy.age').write_bytes(b'x'*100)
    with patch.object(backup,'local_directory',return_value=root),patch.object(backup,'staging_directory',return_value=root),patch.object(backup,'plan_inventory',return_value={'roots':[],'apps':[],'images':{}}), \
         patch.object(backup,'settings',return_value={'local':{'path':str(root)},'limits':{'local':256*1024**2+99}}), \
         patch.object(backup.shutil,'disk_usage',return_value=SimpleNamespace(free=1024**3)),patch.object(backup.backup_archive,'Writer') as write:
        try:backup.archive(root)
        except RuntimeError as exc:assert 'limit is reached' in str(exc)
        else:raise AssertionError('Nested existing archives bypassed the local quota')
        write.assert_not_called()
print('REMOTE TEST CLEANUP OK: failed candidates and interrupted downloads are removed; nested archives count toward quota')
