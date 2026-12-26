#!/usr/bin/env python3
"""Resolved/runtime mounts, shared named/anonymous volumes, external files and exact exclusions."""
import subprocess,sys,tempfile
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import backup_inventory as inv
with tempfile.TemporaryDirectory(prefix='melsankel-inventory-') as name:
    base=Path(name);root=base/'stacks';folder=root/'example';folder.mkdir(parents=True)
    for name in ('.env','compose.yaml'):(folder/name).write_text('synthetic')
    (folder/'user.log').write_text('uploaded user content must survive')
    external=base/'external';external.mkdir();(external/'document').write_text('external data')
    volume=base/'volume';volume.mkdir();(volume/'database').write_text('volume data')
    anonymous=base/'anonymous';anonymous.mkdir();(anonymous/'file').write_text('anonymous data')
    config=base/'config.toml';config.write_text('synthetic')
    backups=base/'backups';backups.mkdir()
    model={'services':{'app':{'image':'example:1','volumes':[{'type':'volume','source':'db','target':'/db'},{'type':'bind','source':str(folder/'../../external'),'target':'/files'}]}},'volumes':{'db':{'name':'example-db'}}}
    container={'Image':'sha256:image','Config':{'Labels':{'io.melsankel.app':'example','com.docker.compose.service':'app'}},'Mounts':[{'Type':'volume','Name':'example-db','Destination':'/db'},{'Type':'volume','Name':'anonymous123','Destination':'/other'}]}
    def docker(*args):
        if args[0]=='compose':return model
        if args[0]=='inspect':return [container]
        if args[:2]==('image','inspect'):return [{'RepoDigests':['example@sha256:'+'a'*64]}]
        if args[:2]==('volume','inspect'):return [{'Driver':'local','Options':None,'Mountpoint':str(volume if args[-1]=='example-db' else anonymous)}]
        raise AssertionError(args)
    real_run=subprocess.run
    def run(args,**kwargs):
        if args[:3]==['docker','volume','ls']:return subprocess.CompletedProcess(args,0,stdout='example-db\nanonymous123\n')
        if args[0]=='docker':return subprocess.CompletedProcess(args,0,stdout='container-id\n')
        return real_run(args,**kwargs)
    with patch.object(inv,'docker',side_effect=docker),patch.object(inv.subprocess,'run',side_effect=run):
        plan=inv.plan(root,[{'slug':'example'}],{},config,backups)
        roots=plan['roots']
        assert len([r for r in roots if r['kind']=='volume'])==2
        assert len([r for r in roots if r['source']==str(external)])==1
        assert plan['images']['example/app']=='example@sha256:'+'a'*64
        names={n for n,p in inv.entries(plan,backups)}
        assert 'example/user.log' in names
        assert any(n.endswith('/database') for n in names) and any(n.endswith('/document') for n in names)
        # A backup destination inside required app data must fail, not hide the data.
        try:inv.plan(root,[{'slug':'example'}],{},config,folder/'backups')
        except RuntimeError as exc:assert 'overlaps required data' in str(exc)
        else:raise AssertionError('Application data could be excluded by the backup destination')
        # The space that a backup needs is counted with the volumes too. It runs first in every backup: without Docker it
        # stopped every backup as soon as one application had a named volume (found on a Raspberry Pi).
        import json
        import backup_manager as manager
        (folder/'compose.yaml').write_text(json.dumps(model))
        (root/'_lab').mkdir(exist_ok=True);(root/'_lab/apps.json').write_text('[{"slug": "example"}]')
        with patch.object(manager,'configured',return_value={}),patch.object(manager,'load_config_path',return_value=config), \
             patch.object(manager,'staging_directory',return_value=backups):
            size=manager.estimate_size(root)
        assert size>=sum(p.stat().st_size for p in (volume/'database',anonymous/'file',external/'document',folder/'user.log')),size
        # An application of the owner that was taken out but kept, or that he built himself, has no digest to record. It must
        # not stop the backup of everything else; a core service still needs one.
        own={'slug':'example','deployment':'prepared'}
        kept=inv.plan(root,[own],{},config,backups)
        assert kept['images']['example/app'].startswith('example@sha256')
        def without_digest(*args):return [{'RepoDigests':[]}] if args[:2]==('image','inspect') else docker(*args)
        def no_container(args,**kwargs):
            if args[:2]==['docker','compose']:return subprocess.CompletedProcess(args,0,stdout='')
            return run(args,**kwargs)
        for replaced in (patch.object(inv,'docker',side_effect=without_digest),patch.object(inv.subprocess,'run',side_effect=no_container)):
            with replaced:
                kept=inv.plan(root,[own],{},config,backups)
                assert kept['images']=={} and any(r.get('volume')=='example-db' for r in kept['roots']),kept
                try:inv.plan(root,[{'slug':'example'}],{},config,backups)
                except RuntimeError as exc:assert 'digest' in str(exc)
                else:raise AssertionError('A core service without a digest was accepted')
        container['Mounts'][1]['RW']=False
        container['HostConfig']={'Mounts':[{'Target':'/other','VolumeOptions':{'NoCopy':True,'Subpath':'records'}}]}
        detailed=inv.plan(root,[{'slug':'example'}],{},config,backups)
        binding=next(r for r in detailed['roots'] if r.get('volume')=='anonymous123')['bindings'][0]
        assert binding['read_only'] is True and binding['volume']=={'nocopy':True,'subpath':'records'}
        container['Config']['Labels']['com.docker.compose.service']='removed-service'
        try:inv.plan(root,[{'slug':'example'}],{},config,backups)
        except RuntimeError as exc:assert 'absent from Compose' in str(exc)
        else:raise AssertionError('An orphan runtime service was silently omitted')
        container['Config']['Labels']['com.docker.compose.service']='app'
        (folder/'escape').symlink_to(base/'outside')
        (base/'outside').write_text('not inventoried')
        try:list(inv.entries(plan,backups))
        except RuntimeError as exc:assert 'symbolic link' in str(exc)
        else:raise AssertionError('External symlink silently followed')
    fstab=base/'fstab';fstab.write_text('UUID=photos /srv/photos ext4 defaults 0 2\n')
    root_mount={'target':'/','source':'/dev/root','uuid':'root','fstype':'ext4'}
    for path in ('/mnt/photos','/srv/photos/albums'):
        try:inv.check_expected_mount(Path(path),root_mount,fstab=fstab)
        except RuntimeError as exc:assert 'not mounted' in str(exc)
        else:raise AssertionError('A missing disk was accepted as an empty directory')
print('INVENTORY TEST OK: runtime and declared mounts, both volume kinds, exact digests, external data and safe links')
