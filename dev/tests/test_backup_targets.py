#!/usr/bin/env python3
"""Real rclone/age round trip using local aliases in place of cloud credentials."""
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'src'))
import backup_manager as backup
import backup_settings

if not all(shutil.which(name) for name in ('age','age-keygen','rclone')):
    print('BACKUP TARGET INTEGRATION SKIPPED: age and rclone are required.')
    if __name__ != '__main__':
        import unittest
        raise unittest.SkipTest('age and rclone are required')  # `unittest discover` shows a skip, not an error
    raise SystemExit(0)

with tempfile.TemporaryDirectory(prefix='melsankel-target-test-') as name:
    base=Path(name);root=base/'stacks';(root/'_lab').mkdir(parents=True);(root/'copies').mkdir()
    samba=base/'samba';samba.mkdir();(samba/'outside.txt').write_text('keep')
    config=root/'_lab/rclone.conf'
    config.write_text(f'[melsankel_samba]\ntype = alias\nremote = {samba}\n')
    (root/'_lab/backup-targets.json').write_text(json.dumps({'samba_path':'share/backups','samba_folder':'rpi-lab_0a1b2c3d'}))
    (root/'_lab/backup-settings.json').write_text(backup_settings.dump(backup_settings.new_settings(remotes=['samba'],limits={'samba':10*1024**3})))
    key=next(line for line in subprocess.run(['age-keygen'],text=True,capture_output=True,check=True).stdout.splitlines() if line.startswith('AGE-SECRET-KEY-1'))
    public=subprocess.run(['age-keygen','-y','-'],input=key+'\n',text=True,capture_output=True,check=True).stdout.strip()
    (root/'_lab/backup-recipient.txt').write_text(public)
    def argv(*args):return ['rclone','--config',str(config),*map(str,args)]
    with patch.object(backup,'root',return_value=root),patch.object(backup,'rclone_argv',side_effect=argv),\
         patch.object(backup,'configured',return_value={'system':{'username':'root'}}):
        backup.test_remote('samba',key)
        assert not list((samba/'share/backups/melSanKel_backups/rpi-lab_0a1b2c3d').iterdir())
        archive=root/'copies/melsankel-20261030T120000Z-full.tar.gz.age'
        subprocess.run(['age','-r',public,'-o',str(archive)],input=b'encrypted test',check=True)
        check=Path(str(archive)+'.sha256');check.write_text(hashlib.sha256(archive.read_bytes()).hexdigest()+'  '+archive.name+'\n')
        backup.upload(archive,'samba')
        assert (samba/'share/backups/melSanKel_backups/rpi-lab_0a1b2c3d'/archive.name).read_bytes()==archive.read_bytes()
        data=backup.settings();data['limits']['samba']=1;(root/'_lab/backup-settings.json').write_text(json.dumps(data))
        try:backup.upload(archive,'samba')
        except RuntimeError:pass
        else:raise AssertionError('Storage budget was ignored')
        assert (samba/'share/backups/melSanKel_backups/rpi-lab_0a1b2c3d'/archive.name).exists()
        data['limits']['samba']=10*1024**3;(root/'_lab/backup-settings.json').write_text(json.dumps(data))
        folder=samba/'share/backups/melSanKel_backups/rpi-lab_0a1b2c3d';(folder/'unrelated.txt').write_text('keep')
        for day in ('25','26','27'):
            old=folder/f'melsankel-202610{day}T120000Z-full.tar.gz.age';old.write_text('old')
            Path(str(old)+'.sha256').write_text(hashlib.sha256(old.read_bytes()).hexdigest()+'  '+old.name+'\n')
        backup.retain_remote('samba',count=2)
        remaining=sorted(path.name for path in folder.glob('*.age'))
        assert remaining==['melsankel-20261027T120000Z-full.tar.gz.age',archive.name],remaining
        assert (samba/'outside.txt').read_text()=='keep' and (folder/'unrelated.txt').read_text()=='keep'
        # a destination is checked without the key: reachable, newest copy against its checksum (40.2 point 9)
        assert backup.check_destinations()['samba'][0]=='ok'
        (folder/archive.name).write_bytes(b'changed in the cloud')
        assert backup.check_destinations()['samba'][0]=='critical'
        # removing a destination: the copies go only when asked, the connection is forgotten
        backup.delete_remote_copies('samba')
        assert not list((samba/'share/backups/melSanKel_backups/rpi-lab_0a1b2c3d').glob('*.age'))
        # somebody deleted the folder on the share: the check says so, and the next backup makes it again
        shutil.rmtree(samba/'share/backups/melSanKel_backups')
        state,detail=backup.check_destinations()['samba']
        assert state=='warning' and 'folder of the backups is missing' in detail and 'next backup makes it again' in detail,detail
        backup.upload(archive,'samba')
        assert (samba/'share/backups/melSanKel_backups/rpi-lab_0a1b2c3d'/archive.name).read_bytes()==archive.read_bytes()
        assert backup.check_destinations()['samba'][0]=='ok'
        backup.forget_remote('samba')
        assert 'melsankel_samba' not in config.read_text()
print('BACKUP TARGET TEST OK: actual encrypted rclone round trips, quota refusal, bounded retention and unrelated files preserved')
