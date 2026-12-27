#!/usr/bin/env python3
"""Offline regression for parameterized generation of the 8 core Compose projects."""
import json
import sys
import tempfile
from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from _sample_config import sample_config
from catalogue import render, read_env

for username, domain, ip, uid, gid in [
    ("operator", "test-lab.duckdns.org", "192.0.2.20", 1101, 1102),
    ("deploy", "my-other-lab.duckdns.org", "198.51.100.25", 1300, 1301),
]:
    cfg = sample_config(username, domain, ip, uid, gid)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        apps = render(root, permissions=False, config=cfg)
        assert len(apps) == 10, len(apps)
        for item in apps:
            d = root / item["slug"]
            env = read_env(d / ".env")
            compose = yaml.safe_load((d / "compose.yaml").read_text())
            assert compose["services"], item["slug"]
            assert env["HOST_IP"] == ip, item["slug"]
            assert env["PUID"] == str(uid), item["slug"]
            assert env["PGID"] == str(gid), item["slug"]
            assert "__MLSK_" not in json.dumps(env), item["slug"]
            assert "__MLSK_" not in json.dumps(compose), item["slug"]
            if item["url"]:
                assert item["hostname"].endswith("." + domain), item["slug"]
                assert item["url"].startswith("https://"), item["slug"]
            for f in d.rglob("*"):
                if f.is_file() and f.suffix in (".yaml", ".yml", ".json", ".js"):
                    assert "__MLSK_" not in f.read_text(errors="replace"), str(f)
        env = read_env(root / "pihole" / ".env")
        assert env["FTLCONF_misc_dnsmasq_lines"] == f"address=/{domain}/{ip}"
        assert read_env(root / "ntfy" / ".env")["NTFY_BASE_URL"] == "https://ntfy." + domain
        from setup_config import derived_email
        assert read_env(root / "nginx-proxy-manager" / ".env")["INITIAL_ADMIN_EMAIL"] == derived_email(username, domain)
        assert read_env(root / "mailpit" / ".env")["MAILPIT_LOGIN_USER"] == username
        before = {a["slug"]: (root / a["slug"] / ".env").read_bytes() for a in apps}
        render(root, permissions=False, config=cfg)
        assert all(before[a["slug"]] == (root / a["slug"] / ".env").read_bytes() for a in apps)
print("RUNTIME RENDER OK: 8 core apps, two identities/networks/domains, idempotence, no placeholders")

# Every prepared service needs an immutable image even before its first start.
import catalogue,re
for architecture in ('aarch64','x86_64'):
    cfg=sample_config();cfg['system']['architecture']=architecture
    catalogue.configure(cfg)
    for app in catalogue.build():
        for name,service in app.compose['services'].items():
            image=service['image'];image=app.env.get(image[2:-1],image) if image.startswith('${') else image
            assert re.search(r'@sha256:[a-f0-9]{64}$',image),(architecture,app.slug,name,image)
print('IMAGE PIN TEST OK: all prepared services have immutable image digests on ARM64 and AMD64')

cfg=sample_config();catalogue.configure(cfg)
assert len(catalogue.selected_apps())==10
cfg['notifications']={'channel':'telegram'};catalogue.configure(cfg)
assert {app.slug for app in catalogue.selected_apps()}==catalogue.ALWAYS-{'ntfy','cloudflared','paperless','scanner','nextcloud','urbackup'}
print('SCOPE TEST OK: eight core services, Telegram channel skips ntfy')
