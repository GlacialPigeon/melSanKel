#!/usr/bin/env python3
"""Static tests only. Does not require Docker or change the host."""
import sys
import json
import tempfile
from pathlib import Path
import yaml

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'src'))
from catalogue import render,read_env
from vault_sync import logins
from _sample_config import sample_config

with tempfile.TemporaryDirectory(prefix='melsankel-static-') as tmp:
    root=Path(tmp)
    cfg=sample_config()
    apps=render(root,permissions=False,config=cfg)
    assert len(apps)==10 and {a['slug'] for a in apps}=={'vaultwarden','uptime-kuma','autokuma','ntfy','wud','pihole','nginx-proxy-manager','mailpit','beszel','homepage'}
    assert not any((root/gone).exists() for gone in ('homarr','dozzle','_media','_downloads'))
    assert not (root/'tailscale').exists()
    before={a['slug']:(root/a['slug']/'.env').read_bytes() for a in apps}
    pihole_before=(root/'pihole/compose.yaml').read_bytes()
    again=render(root,permissions=False,config=cfg)
    assert (root/'pihole/compose.yaml').read_bytes()==pihole_before
    assert all(before[a['slug']]==(root/a['slug']/'.env').read_bytes() for a in again)
    required={'pihole','nginx-proxy-manager','mailpit','vaultwarden','ntfy'}
    assert all(a['always'] for a in apps if a['slug'] in required)
    assert next(a for a in apps if a['slug']=='autokuma')['always']
    assert read_env(root/'autokuma/.env')['RESTART_POLICY']=='unless-stopped'
    assert all(a['always'] for a in apps)
    groups={a['slug']:a['group'] for a in apps}
    assert groups['vaultwarden']=='Passwords' and groups['mailpit']=='Local mail'
    assert groups['wud']=='Docker' and groups['pihole']=='Network' and groups['ntfy']=='Monitoring'
    assert groups['beszel']=='Monitoring' and groups['homepage']=='Dashboard'
    assert len(set(groups.values()))==6
    for a in apps:
        cfg=yaml.safe_load((root/a['slug']/'compose.yaml').read_text())
        assert cfg['services']
        for service in cfg['services'].values():
            assert 'image' in service
    for slug in ['vaultwarden','mailpit']:
        cfg=yaml.safe_load((root/slug/'compose.yaml').read_text())
        # Mailpit has one port that only the server itself reaches, until `mlsk mail devices on`
        assert cfg['services']['app'].get('ports',[])==([] if slug=='vaultwarden' else ['${SMTP_PUBLISH}']),slug
    assert read_env(root/'mailpit/.env')['SMTP_PUBLISH'].startswith('127.0.0.1:')
    cfg=yaml.safe_load((root/'nginx-proxy-manager/compose.yaml').read_text())
    assert any('127.0.0.1' in port for port in cfg['services']['app']['ports'])
    for slug in ('vaultwarden','pihole','mailpit','ntfy','nginx-proxy-manager'):
        env_path=root/slug/'.env'
        assert (env_path.stat().st_mode & 0o077)==0, slug
    mail=read_env(root/'mailpit/.env')
    assert mail['MP_UI_AUTH'].startswith('operator:') and len(mail['MP_UI_AUTH'].split(':',1)[1])==14 and mail['MP_UI_AUTH'].split(':',1)[1].isalnum()
    assert logins('mailpit','Mailpit',mail,read_env,root)[0][1][0]=='operator'
    ntfy=read_env(root/'ntfy/.env')
    assert ntfy['NTFY_ADMIN_USER']=='operator'
    assert len(ntfy['NTFY_ADMIN_PASSWORD'])==14 and ntfy['NTFY_ADMIN_PASSWORD'].isalnum()
    assert 'NTFY_TOPIC' not in ntfy and ntfy['NTFY_PUBLISHER_USER']=='publisher' and ntfy['NTFY_READER_USER']=='reader'
    assert ntfy['NTFY_UPSTREAM_BASE_URL']=='https://ntfy.sh'
    assert 'NODE_EXTRA_CA_CERTS' not in yaml.safe_load((root/'uptime-kuma/compose.yaml').read_text())['services']['app']['environment']
    assert read_env(root/'pihole/.env')['FTLCONF_misc_dnsmasq_lines']=='address=/test-lab.duckdns.org/192.0.2.20'
    assert read_env(root/'ntfy/.env')['NTFY_BASE_URL']=='https://ntfy.test-lab.duckdns.org'
    for slug in ('mailpit','vaultwarden','pihole'):
        monitor=json.loads((root/'autokuma/monitors'/(slug+'.json')).read_text())
        assert monitor['url'].startswith('https://') and '.test-lab.duckdns.org' in monitor['url'],slug
        assert monitor['active'] is True
        category=groups[slug]
        assert monitor['tag_names']==[{'name':'category-'+
            __import__('re').sub(r'[^a-z0-9]+','-',category.lower()).strip('-'), 'value':''}]
    for category in set(groups.values()):
        slug=__import__('re').sub(r'[^a-z0-9]+','-',category.lower()).strip('-')
        tag=json.loads((root/'autokuma/monitors'/('category-'+slug+'.json')).read_text())
        assert tag['type']=='tag' and tag['name']==category
    app_urls={a['url'] for a in apps if a['url']}
    assert len(app_urls)==len([a for a in apps if a['url']])
    print('STATIC TEST OK: 8 core Docker stacks + host Tailscale, secrets, HTTPS monitoring, Mailpit and ntfy.')

