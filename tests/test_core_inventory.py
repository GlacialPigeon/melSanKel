#!/usr/bin/env python3
"""Resolve every real Compose definition and inventory the 10 core stacks without a daemon."""
import shutil,subprocess,sys,tempfile
from pathlib import Path
from unittest.mock import patch
sys.path[:0]=[str(Path(__file__).resolve().parents[1]/'src'),str(Path(__file__).parent)]
import catalogue
import backup_inventory as inv
from _sample_config import sample_config
if not shutil.which('docker') or subprocess.run(['docker','compose','version'],capture_output=True).returncode:
    print('CORE INVENTORY NOT TESTED: Docker Compose parser is required.');raise SystemExit(0)
with tempfile.TemporaryDirectory(prefix='melsankel-resolved-') as name:
    base=Path(name);root=base/'stacks';output=base/'backups';output.mkdir()
    cfg=sample_config();cfg['paths']['stacks_dir']=str(root)
    with patch.object(catalogue,'validate'):
        apps=catalogue.render(root,permissions=False,config=cfg)
    config=base/'config.toml';config.write_text('synthetic config')
    real_run=subprocess.run
    def run(args,**kwargs):
        if args[0]=='docker' and args[-2:]==['ps','-aq']:return subprocess.CompletedProcess(args,0,stdout='')
        return real_run(args,**kwargs)
    with patch.object(inv.subprocess,'run',side_effect=run):
        result=inv.plan(root,apps,cfg,config,output)
    names={n for n,p in inv.entries(result,output)}
    assert len(result['apps'])==10
    assert 'wud/notifications.env' in names
    assert {'beszel/data/hub','beszel/data/agent','homepage/config','homepage/config/settings.yaml'}<=names
    assert not any(n.startswith(('homarr/','immich/')) for n in names)
    assert all(not r['source'].startswith('/opt/stacks') for r in result['roots'])
    assert not any(r['source']=='/var/run/docker.sock' for r in result['roots'])
print('CORE INVENTORY OK: real Compose resolution of 10 stacks, external custom root and generated configs')
