#!/usr/bin/env python3
"""Static and mocked tests for fresh-install credential and restart/monitor logic."""
import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch
import yaml
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'src'))
from cli import base as cli_base
from cli import services as cli_services
import labctl
from catalogue import render,read_env,ALWAYS
from _sample_config import sample_config

with tempfile.TemporaryDirectory(prefix='melsankel-policies-') as d:
    base=Path(d);apps=render(base,permissions=False,config=sample_config())
    assert len(apps)==10
    assert len(ALWAYS)==15 and 'autokuma' in ALWAYS
    assert {a['slug'] for a in apps}==ALWAYS-{'cloudflared','paperless','scanner','nextcloud','urbackup'}  # only when they are chosen
    for app in apps:
        env=read_env(base/app['slug']/'.env')
        c=yaml.safe_load((base/app['slug']/'compose.yaml').read_text())
        assert env['RESTART_POLICY']=='unless-stopped'
        assert all(svc['restart']=='${RESTART_POLICY}' for svc in c['services'].values())
        for k,value in env.items():
            if k in ('FTLCONF_webserver_api_password','INITIAL_ADMIN_PASSWORD','NTFY_ADMIN_PASSWORD'):
                assert len(value)==24 and value[0].isalpha(),(app['slug'],k)
    assert 'NTFY_TOPIC' not in read_env(base/'ntfy/.env')
    assert len(read_env(base/'mailpit/.env')['MP_UI_AUTH'].split(':')[1])==24
    a=json.loads((base/'autokuma/monitors/mailpit.json').read_text())
    assert a['active'] is True
    import backup_manager
    with patch.object(cli_base,'ROOT',base),patch.object(backup_manager,'root',return_value=base),patch.object(backup_manager,'configured',return_value=sample_config()),patch.object(backup_manager.os,'fchown'):
        with patch.object(cli_base,'network'),patch.object(cli_services,'ensure_images'):
            with patch.object(cli_base,'compose') as compose:
                with patch.object(cli_services,'is_running',return_value=False),patch.object(cli_services.shutil,'disk_usage',return_value=__import__('types').SimpleNamespace(free=50*1024**3)):
                    cli_services.start('mailpit')
                    assert json.loads((base/'autokuma/monitors/mailpit.json').read_text())['active'] is True
                    cli_services.stop('mailpit')
                    assert json.loads((base/'autokuma/monitors/mailpit.json').read_text())['active'] is False
    # Commands that only served the removed catalogue are gone from the parser and the code.
    for name in ('set_restart','zigbee_prepare','init','manual_credential'):
        assert not hasattr(labctl,name),name
print('POLICY TEST OK: 10 core configs, short credentials, ntfy topic, all permanent, start/stop sync, no catalogue commands.')

