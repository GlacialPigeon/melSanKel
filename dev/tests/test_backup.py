#!/usr/bin/env python3
"""Full data, real age authentication, safe links and storage failure guards."""
import hashlib,io,json,shutil,subprocess,sys,tarfile,tempfile
from pathlib import Path
from unittest.mock import patch
sys.path[:0]=[str(Path(__file__).resolve().parents[2]/'src'),str(Path(__file__).parent)]
import backup_manager as backup
import backup_inventory as inventory
import backup_settings
from _sample_config import sample_config

if not shutil.which('age') or not shutil.which('age-keygen'):
    print('BACKUP AGE INTEGRATION SKIPPED: age is required.');raise SystemExit(0)
with tempfile.TemporaryDirectory(prefix='melsankel-full-') as temp:
    base=Path(temp);root=base/'stacks';root.mkdir();(root/'_lab').mkdir()
    output=base/'backups';output.mkdir()
    apps=[{'slug':name,'name':name} for name in ('vaultwarden','mailpit','ntfy','nginx-proxy-manager')]
    for app in apps:
        folder=root/app['slug'];(folder/'data').mkdir(parents=True)
        (folder/'compose.yaml').write_text('services:\n  app:\n    image: example@sha256:test\n    volumes:\n      - ./data:/data\n')
        (folder/'.env').write_text('PASSWORD="synthetic-only"\n')
    (root/'_lab/apps.json').write_text(json.dumps(apps))
    cfg=sample_config();cfg['paths']['stacks_dir']=str(root)
    config=base/'config.toml';config.write_text('[paths]\nstacks_dir='+json.dumps(str(root))+'\n')
    key=next(line for line in subprocess.run(['age-keygen'],capture_output=True,text=True,check=True).stdout.splitlines() if line.startswith('AGE-SECRET-KEY-1'))
    public=backup.recipient(key);(root/'_lab/backup-recipient.txt').write_text(public)
    settings=backup_settings.new_settings(local={'path':str(output),'mount':inventory.mount_identity(output)})
    settings['tested']=['local']
    (root/'_lab/backup-settings.json').write_text(json.dumps(settings))
    required={'vaultwarden/data/db.sqlite3':b'vault','vaultwarden/data/attachments/file.bin':b'attachment','vaultwarden/data/sends/file.bin':b'send','mailpit/data/mailpit.db':b'messages','ntfy/data/cache/auth.db':b'users','ntfy/data/cache/cache.db':b'notifications','nginx-proxy-manager/data/database.sqlite':b'proxies','nginx-proxy-manager/letsencrypt/archive/cert.pem':b'cert'}
    for name,data in required.items():
        p=root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(data)
    link=root/'nginx-proxy-manager/letsencrypt/live/cert.pem';link.parent.mkdir(parents=True);link.symlink_to('../archive/cert.pem')
    with backup.context(root,cfg,config),patch.object(backup,'_share_with_user'):
        archive=backup.archive(inspect=False)
        assert b'attachment' not in archive.read_bytes()
        restored=base/'restored';backup.restore(archive,restored,key)
        for name,data in required.items():assert (restored/name).read_bytes()==data,name
        manifest=backup.verify_restored(restored)
        assert manifest['profile']=='full' and manifest['version']==4 and manifest['host']['domain']==cfg['domain']['name']
        assert manifest['files']['nginx-proxy-manager/letsencrypt/live/cert.pem']['type']=='link'
        assert not (restored/'nginx-proxy-manager/letsencrypt/live/cert.pem').exists()
        assert backup.latest()==archive
        try:backup.restore(archive,restored,key)
        except RuntimeError:pass
        else:raise AssertionError('Existing restore target overwritten')
        (restored/'vaultwarden/data/db.sqlite3').write_bytes(b'changed')
        try:backup.verify_restored(restored)
        except RuntimeError:pass
        else:raise AssertionError('Staging corruption accepted')
        bad=base/'bad.age';data=bytearray(archive.read_bytes());data[-1]^=1;bad.write_bytes(data)
        Path(str(bad)+'.sha256').write_text(hashlib.sha256(data).hexdigest()+'  '+bad.name+'\n')
        try:backup.restore(bad,base/'bad-output',key)
        except (RuntimeError,tarfile.TarError):pass
        else:raise AssertionError('Authentication failure ignored')
        assert not (base/'bad-output').exists()
        raw=io.BytesIO()
        with tarfile.open(fileobj=raw,mode='w:gz') as tar:
            member=tarfile.TarInfo('../escape');member.size=1;tar.addfile(member,io.BytesIO(b'x'))
        malicious=base/'unsafe.age';subprocess.run(['age','-r',public,'-o',str(malicious)],input=raw.getvalue(),check=True)
        Path(str(malicious)+'.sha256').write_text(hashlib.sha256(malicious.read_bytes()).hexdigest()+'  '+malicious.name+'\n')
        try:backup.restore(malicious,base/'unsafe-output',key)
        except RuntimeError:pass
        else:raise AssertionError('Traversal accepted')
        assert not (base/'escape').exists()
        changed=json.loads(json.dumps(settings));changed['local']['mount']['target']='/not-mounted'
        (root/'_lab/backup-settings.json').write_text(json.dumps(changed))
        try:backup.local_directory()
        except RuntimeError:pass
        else:raise AssertionError('Missing mount accepted')
        assert archive.exists()
print('FULL BACKUP TEST OK: real age, attachments, sends, messages, ntfy databases, links, integrity and mount guard')

