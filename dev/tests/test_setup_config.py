#!/usr/bin/env python3
"""Offline regression checks for local configuration and safe setup."""
import os
import json
import stat
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
import setup_config as s
import host_storage
_clean_host=patch.object(s,'_require_clean_host');_clean_host.start()  # the clean-host check reads the real machine; tests/test_host_checks.py covers it

def example():
    return {
        "meta": {"format_version": s.FORMAT_VERSION},
        "system": {"username": "testuser", "uid": 1101, "gid": 1102,
                   "hostname": "lab-node", "timezone": "Etc/UTC",
                   "architecture": "aarch64", "os_id": "debian", "os_version": "13",
                   "os_family": "debian", "os_codename": "trixie", "os_support": "supported"},
        "network": {"interface": "eth0", "host_ip": "192.0.2.20", "gateway": "192.0.2.1", "stable_ip": "router"},
        "domain": {"name": "my-test.duckdns.org", "provider": "duckdns"},
        "paths": {"stacks_dir": "/opt/stacks"},
        "images": {"mode": "verified"},
    }

with tempfile.TemporaryDirectory() as tmp:
    target = Path(tmp) / "private" / "config.toml"
    cfg = example()
    try:
        s.load(target)
    except FileNotFoundError as exc:
        assert "bash install.sh" in str(exc)
    else:
        raise AssertionError("Missing first-run config must explain setup")
    s.save(target, cfg)
    assert s.load(target) == cfg
    assert stat.S_IMODE(target.stat().st_mode) == 0o600
    assert stat.S_IMODE(target.parent.stat().st_mode) == 0o700
    try:
        s.save(target, cfg)
    except FileExistsError:
        pass
    else:
        raise AssertionError("Configuration must never be overwritten silently")
    os.chmod(target, 0o644)
    try:
        s.load(target)
    except ValueError:
        pass
    else:
        raise AssertionError("World-readable config must be rejected")
    target.unlink()
    target.symlink_to(Path(tmp) / "elsewhere")
    try:
        s.save(target, cfg)
    except ValueError:
        pass
    else:
        raise AssertionError("Symlink config must be rejected")
    cfg["network"]["host_ip"] = "not-an-ip"
    try:
        s.validate(cfg)
    except ValueError:
        pass
    else:
        raise AssertionError("Invalid host IP accepted")
    cfg["network"]["host_ip"] = "192.0.2.20"
    cfg["domain"]["name"] = "someone.example.com"
    try:
        s.validate(cfg)
    except ValueError:
        pass
    else:
        raise AssertionError("Unsupported DNS provider accepted")
    assert s._domain_checker(s.provider_of(cfg | {"domain": {"provider": "duckdns"}}))("MY-TEST.DUCKDNS.ORG") == "my-test.duckdns.org"
    data=example()
    data['paths']['stacks_dir']='/mnt/data/melSanKel'
    data['storage']={'mountpoint':'/mnt/data','fstype':'ext4','uuid':'aaaa-1111'}
    s.validate(data)
    for wrong in ({'fstype':'pending'},{'uuid':''},{'mountpoint':'/srv/data'}):
        try:s.validate({**data,'storage':{**data['storage'],**wrong}})
        except ValueError:pass
        else:raise AssertionError('Only a disk that is ready is a place for the data.')
    with patch.object(s.shutil, "which", return_value=None):
        assert s._sudo_cached() is False

print("CONFIG TEST OK: TOML roundtrip, permissions, symlink, validation, sudo")

from copy import deepcopy
import dhcp_probe
dhcp_probe._PRESENT['eth0']=True
answers=['2','resume-test.duckdns.org','1','2','','3','4','2']  # provider (DuckDNS), domain, access (Tailscale), server address (installer, the current one), notifications (both), extras (none), versions (latest)
found={'system':example()['system'],'network':example()['network'],'diagnostics':{'model':'Raspberry Pi 4'},
       'support':{'status':'supported','family':'debian','codename':'trixie','label':'Debian GNU/Linux 13 (trixie)','found':'Debian 13 on arm64','architecture':'arm64'}}
for completed in range(1,len(answers)):
    with tempfile.TemporaryDirectory() as temp:
        target=Path(temp)/'private/config.toml'
        with patch.object(s.sys.stdin,'isatty',return_value=True),patch.object(s,'ensure_tools'),patch.object(s,'_require_clean_host'), \
             patch('static_ip.detect_system',return_value='netplan'),patch('host_checks.memory_total',return_value=4*1024**3), \
             patch.object(s,'detect',side_effect=lambda:deepcopy(found)),patch.object(host_storage,'choose',return_value=('/opt/stacks',{})) as disk:
            with patch('builtins.input',side_effect=answers[:completed]+[KeyboardInterrupt()]):
                try:s.setup(target)
                except KeyboardInterrupt:pass
                else:raise AssertionError('Injected initial-setup interruption ignored')
            draft=target.parent/'setup-progress.json'
            assert not target.exists() and draft.is_file() and stat.S_IMODE(draft.stat().st_mode)==0o600
            assert set(json.loads(draft.read_text())['answers'])<=s._InitialSetupProgress.KEYS
            with patch('builtins.input',side_effect=answers[completed:]):cfg=s.setup(target)
            assert disk.call_count==1,'Completed disk selection was repeated'
        assert cfg['domain']=={'name':answers[1],'provider':'duckdns'} and 'email' not in cfg['domain'] and cfg['network']['stable_ip']=='installer'
        assert cfg['notifications']['channel']=='both' and cfg['images']['mode']=='latest' and cfg['extras']=={'services':'none'} and 'installation' not in cfg and 'dashboard' not in cfg
        assert s.load(target)==cfg and not draft.exists()

with tempfile.TemporaryDirectory() as temp:
    target=Path(temp)/'private/config.toml';manual=deepcopy(found)
    manual['network'].update(host_ip='',gateway='')
    with patch.object(s.sys.stdin,'isatty',return_value=True),patch.object(s,'ensure_tools'),patch.object(s,'_require_clean_host'), \
         patch('static_ip.detect_system',return_value='netplan'),patch('host_checks.memory_total',return_value=4*1024**3), \
         patch.object(s,'detect',side_effect=lambda:deepcopy(manual)),patch.object(host_storage,'choose',return_value=('/opt/stacks',{})):
        with patch('builtins.input',side_effect=['192.0.2.20','192.0.2.1',KeyboardInterrupt()]):
            try:s.setup(target)
            except KeyboardInterrupt:pass
        with patch('builtins.input',side_effect=answers):cfg=s.setup(target)
        assert {k:v for k,v in cfg['network'].items() if k!='stable_ip'}=={k:v for k,v in found['network'].items() if k!='stable_ip'},cfg['network']
print('INITIAL SETUP RESUME OK: interruptions retain source, disk, manual network and validated settings without saving secrets')
_clean_host.stop()
