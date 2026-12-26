#!/usr/bin/env python3
"""Validate every generated stack using the real Docker Compose parser, offline."""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/"src"),str(ROOT/"dev/tests")]
from _sample_config import sample_config
from catalogue import render

if not shutil.which("docker"):
    print("NOT TESTED: Docker CLI is not available in this environment")
    sys.exit(0)
v=subprocess.run(["docker","compose","version"],capture_output=True,text=True,timeout=20)
if v.returncode:
    print("NOT TESTED: Docker Compose plugin is not available")
    sys.exit(0)

with tempfile.TemporaryDirectory(prefix="melsankel-compose-") as tmp:
    root=Path(tmp)
    apps=render(root,permissions=False,config=sample_config())
    assert len(apps)==10
    failed=[]
    for a in apps:
        d=root/a["slug"]
        result=subprocess.run(["docker","compose","-f",str(d/"compose.yaml"),
                               "--project-directory",str(d),"config","--quiet"],
                              capture_output=True,text=True,timeout=30)
        if result.returncode:
            failed.append((a["slug"],result.stderr[-450:]))
    # A restored image/volume override must replace by target without rewriting the base.
    import yaml
    import compose_files
    folder=root/'vaultwarden';base_bytes=(folder/'compose.yaml').read_bytes()
    digest='vaultwarden/server@sha256:'+'b'*64
    override={'services':{'app':{'image':digest,'volumes':[{'type':'volume','source':'restored','target':'/data'}]}},'volumes':{'restored':{'external':True,'name':'restored-volume'}}}
    (folder/'compose.restore.yaml').write_text(yaml.safe_dump(override))
    resolved=subprocess.run(['docker','compose',*compose_files.arguments(folder),'config','--no-env-resolution','--format','json'],capture_output=True,text=True,check=True)
    import json
    model=json.loads(resolved.stdout)
    assert model['services']['app']['image']==digest
    mounts=[m for m in model['services']['app']['volumes'] if m['target']=='/data']
    assert len(mounts)==1 and mounts[0]['type']=='volume'
    assert model['volumes'][mounts[0]['source']]['name']=='restored-volume'
    assert (folder/'compose.yaml').read_bytes()==base_bytes
    # Managed labels remain opt-in until the App Manager deploy guard is wired.
    (folder/'compose.override.yaml').write_text(
        'services:\n  app:\n    labels:\n      io.melsankel.layer-test: first\n')
    (folder/'compose.override.yml').write_text(
        'services:\n  app:\n    labels:\n      io.melsankel.layer-test: second\n')
    (folder/'compose.melsankel.yaml').write_text(
        'services:\n  app:\n    labels:\n      io.melsankel.layer-test: managed\n'
        '      wud.watch: "true"\n      wud.watch.digest: "true"\n')
    standard=compose_files.files(folder)
    managed=compose_files.files(folder,include_managed=True)
    assert [path.name for path in standard]==[
        'compose.yaml','compose.override.yaml','compose.override.yml','compose.restore.yaml']
    assert [path.name for path in managed]==[
        'compose.yaml','compose.override.yaml','compose.override.yml',
        'compose.restore.yaml','compose.melsankel.yaml']
    standard_config=subprocess.run(
        ['docker','compose',*compose_files.arguments(folder),'config',
         '--no-env-resolution','--format','json'],
        capture_output=True,text=True,check=True)
    standard_model=json.loads(standard_config.stdout)
    assert standard_model['services']['app']['labels']['io.melsankel.layer-test']=='second'
    with_managed=subprocess.run(
        ['docker','compose',*compose_files.arguments(folder,include_managed=True),'config',
         '--no-env-resolution','--format','json'],
        capture_output=True,text=True,check=True)
    merged=json.loads(with_managed.stdout)
    app=merged['services']['app']
    assert app['labels']['io.melsankel.layer-test']=='managed'
    assert app['labels']['wud.watch']=='true'
    assert app['labels']['wud.watch.digest']=='true'
    assert app['image']==digest
    assert len([m for m in app['volumes'] if m['target']=='/data'])==1
    assert (folder/'compose.yaml').read_bytes()==base_bytes
    # Exercise the actual App Manager read-only preflight against real Compose.
    # Only the Docker config command is allowed; port inventory and probes
    # are mocked so this fixture cannot affect a listening application.
    from unittest.mock import patch
    from app_deploy import check_staged
    stage=root/'app-manager-preflight'
    stage.mkdir()
    (stage/'manifest.json').write_text(json.dumps({
        'schema_version':1,'app':{'name':'Test App','slug':'test-app'},
        'source':{'type':'compose','file':'compose.yaml'},
        'web':{'enabled':False}
    }))
    (stage/'compose.yaml').write_text(
        'services:\n  web:\n    image: alpine:3.20\n')
    (stage/'compose.override.yaml').write_text(
        'services:\n  web:\n    image: alpine:3.21\n'
        '    ports:\n      - "127.0.0.1:18083:80"\n')
    (stage/'compose.melsankel.yaml').write_text(
        'services:\n  web:\n    image: alpine:3.19\n')
    with patch('app_deploy.docker_bindings', return_value=[]), \
         patch('app_deploy.check_ports') as port_probe:
        port_probe.return_value={
            'ports':[],'conflicts':[],'warnings':[],'available_now':True,
        }
        result=check_staged(stage)
        assert result['ready'] is True
        effective=port_probe.call_args.args[0]
        service=effective['services']['web']
        assert service['image']=='alpine:3.21'
        assert len(service['ports'])==1
        assert str(service['ports'][0]['published'])=='18083'
        assert service['ports'][0]['host_ip']=='127.0.0.1'
        # WUD stays a read-only preview: Docker reads generated YAML from stdin.
        (stage/'compose.melsankel.yaml').unlink()
        base_snapshot=(stage/'compose.yaml').read_bytes()
        override_snapshot=(stage/'compose.override.yaml').read_bytes()
        wud_result=check_staged(stage,verify_wud=True)
        assert wud_result['ready'] is True
        assert wud_result['compose']=='PASS'
        assert not (stage/'compose.melsankel.yaml').exists()
        assert (stage/'compose.yaml').read_bytes()==base_snapshot
        assert (stage/'compose.override.yaml').read_bytes()==override_snapshot
        # Materialize that same checked WUD layer only in this isolated fixture.
        from app_prepare_wud import prepare_wud_layer
        managed_path=prepare_wud_layer(stage)
        assert managed_path.name=='compose.melsankel.yaml'
        assert managed_path.is_file()
        assert managed_path.stat().st_mode & 0o777 == 0o600
        assert [path.name for path in compose_files.files(stage,include_managed=True)]==[
            'compose.yaml','compose.override.yaml','compose.melsankel.yaml']
        args=['docker','compose','--project-directory',str(stage)]
        for path in compose_files.files(stage,include_managed=True):
            args.extend(['-f',str(path)])
        config=subprocess.run(
            [*args,'config','--format','json','--no-env-resolution'],
            capture_output=True,text=True,check=True)
        final=json.loads(config.stdout)
        assert final['services']['web']['labels']['wud.watch']=='true'
        assert final['services']['web']['labels']['wud.watch.digest']=='true'
        assert final['services']['web']['image']=='alpine:3.21'
        assert str(final['services']['web']['ports'][0]['published'])=='18083'
        assert (stage/'compose.yaml').read_bytes()==base_snapshot
        assert (stage/'compose.override.yaml').read_bytes()==override_snapshot
        # The filesystem preparation can opt in to the existing validated
        # generator before publishing the application. No containers start.
        from app_install import install_project
        managed_path.unlink()
        (stage/'dependencies.json').write_text('{}')
        (stage/'README.txt').write_text('Preparation only')
        prepared_root=root/'prepared-app-manager'
        prepared_root.mkdir()
        prepared=install_project(stage,prepared_root,with_wud=True)
        assert prepared['state']=='prepared' and prepared['docker_started'] is False
        published=prepared_root/'test-app'
        assert (published/'compose.melsankel.yaml').is_file()
        assert 'compose.melsankel.yaml' in prepared['_rollback_file_hashes']
        assert (published/'compose.yaml').read_bytes()==base_snapshot
        assert (published/'compose.override.yaml').read_bytes()==override_snapshot
        assert not (stage/'compose.melsankel.yaml').exists()
        published_files=compose_files.files(published,include_managed=True)
        published_args=['docker','compose','--project-directory',str(published)]
        for path in published_files:
            published_args.extend(['-f',str(path)])
        published_model=json.loads(subprocess.run(
            [*published_args,'config','--format','json','--no-env-resolution'],
            capture_output=True,text=True,check=True).stdout)
        assert published_model['services']['web']['image']=='alpine:3.21'
        assert published_model['services']['web']['labels']['wud.watch']=='true'
        assert published_model['services']['web']['labels']['wud.watch.digest']=='true'
        assert str(published_model['services']['web']['ports'][0]['published'])=='18083'
        # The registered coordinator may request the same managed layer.
        # Its normal, default path remains unchanged until later activation.
        from app_registry import register, read_user_apps
        from app_install import prepare_registered
        from app_transaction import read as read_app_transaction
        registered_root=root/'registered-app-manager'
        registered_root.mkdir()
        register(registered_root,json.loads((stage/'manifest.json').read_text()),
                 'example.org',core=[])
        recorded=prepare_registered(stage,registered_root,with_wud=True)
        assert recorded['state']=='prepared' and recorded['docker_started'] is False
        registered=registered_root/'test-app'
        assert (registered/'compose.melsankel.yaml').is_file()
        assert (registered/'compose.yaml').read_bytes()==base_snapshot
        assert (registered/'compose.override.yaml').read_bytes()==override_snapshot
        assert read_user_apps(registered_root)[0]['entry']['deployment']=='prepared'
        assert read_app_transaction(registered_root,'test-app')['status']=='completed'
        registered_args=['docker','compose','--project-directory',str(registered)]
        for path in compose_files.files(registered,include_managed=True):
            registered_args.extend(['-f',str(path)])
        registered_model=json.loads(subprocess.run(
            [*registered_args,'config','--format','json','--no-env-resolution'],
            capture_output=True,text=True,check=True).stdout)
        assert registered_model['services']['web']['image']=='alpine:3.21'
        assert registered_model['services']['web']['labels']['wud.watch']=='true'
        assert registered_model['services']['web']['labels']['wud.watch.digest']=='true'
        assert str(registered_model['services']['web']['ports'][0]['published'])=='18083'
        assert not (stage/'compose.melsankel.yaml').exists()
    if failed:
        for slug,reason in failed:
            print(f"Compose invalid: {slug}: {reason}",file=sys.stderr)
        raise AssertionError(f"Invalid Compose projects: {len(failed)}")
print("COMPOSE CONFIG OK: 10 core Docker Compose projects verified by Docker Compose")
