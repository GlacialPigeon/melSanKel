#!/usr/bin/env python3
"""Offline managed host records for a user-supplied domain, no hardcoded IP."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from host_dns import update_hosts, BEGIN, END

ip = "192.0.2.20"
domain = "test-lab.duckdns.org"
original = "127.0.0.1 localhost\n192.0.2.20 manual.test-lab.duckdns.org\n"
hosts = ["mail." + domain, "vault." + domain, "mail." + domain,
         "other.example.com", "a.b." + domain]
result = update_hosts(original, hosts, ip, domain)
assert result.count(BEGIN) == 1 and result.count(END) == 1
assert "192.0.2.20 mail." + domain in result
assert "192.0.2.20 a.b." + domain in result
assert "other.example.com" not in result
assert result.count("192.0.2.20 manual." + domain) == 1
assert result == update_hosts(result, hosts, ip, domain)
new = update_hosts(result, ["ntfy." + domain], ip, domain)
assert "192.0.2.20 mail." + domain not in new
assert "192.0.2.20 ntfy." + domain in new
try:
    update_hosts(BEGIN + "\n" + BEGIN + "\n" + END, hosts, ip, domain)
except ValueError:
    pass
else:
    raise AssertionError("Malformed markers must fail")
print("HOST DNS TEST OK: arbitrary configured domain, clean managed records, idempotence.")

# cloud-init rebuilds /etc/hosts from its template at every start: the block must survive that.
import json
import tempfile
from unittest.mock import patch
import host_dns

NOTICE = "# Your system has configured 'manage_etc_hosts' as True.\n"
TEMPLATE = "## template:jinja\n{# This file is rendered at every start #}\n127.0.1.1 {{fqdn}} {{hostname}}\n127.0.0.1 localhost\n"
config = {"network": {"host_ip": ip}, "domain": {"name": domain}}
with tempfile.TemporaryDirectory(prefix="melsankel-hosts-") as temp:
    root = Path(temp)
    apps = root / "apps.json"
    apps.write_text(json.dumps([{"url": "https://vault." + domain, "hostname": "vault." + domain, "routes": []},
                                {"url": "https://kuma." + domain, "hostname": "kuma." + domain, "routes": []}]))
    hosts, template = root / "hosts", root / "hosts.debian.tmpl"
    hosts.write_text(NOTICE + "127.0.1.1 rpi-lab rpi-lab\n127.0.0.1 localhost\n")
    template.write_text(TEMPLATE)

    def run(*paths):
        with patch.object(host_dns, "load", return_value=config), patch.object(sys, "argv", ["host_dns.py", str(apps), str(hosts), *paths]):
            host_dns.main()

    assert host_dns.cloud_manages(hosts.read_text()) and not host_dns.cloud_manages("127.0.0.1 localhost\n")
    run(str(template))
    assert BEGIN in hosts.read_text() and BEGIN in template.read_text()
    assert template.read_text().startswith(TEMPLATE.rstrip("\n")), "the template keeps its own lines"
    # A restart: cloud-init renders the template over /etc/hosts. The block is still there.
    hosts.write_text(NOTICE + template.read_text().replace("{{fqdn}} {{hostname}}", "rpi-lab rpi-lab"))
    assert "192.0.2.20 vault." + domain in hosts.read_text() and "192.0.2.20 kuma." + domain in hosts.read_text()
    run(str(template))  # idempotent
    assert template.read_text().count(BEGIN) == 1 and hosts.read_text().count(BEGIN) == 1

    # Without cloud-init management nothing but /etc/hosts is touched.
    other_hosts, other_template = root / "plain-hosts", root / "plain.tmpl"
    other_hosts.write_text("127.0.0.1 localhost\n")
    other_template.write_text(TEMPLATE)
    with patch.object(host_dns, "load", return_value=config), patch.object(sys, "argv", ["host_dns.py", str(apps), str(other_hosts), str(other_template)]):
        host_dns.main()
    assert BEGIN in other_hosts.read_text() and other_template.read_text() == TEMPLATE
    # No template argument or a missing template file: /etc/hosts alone, no error.
    run()
    run(str(root / "missing.tmpl"))

generate = (Path(__file__).resolve().parents[2] / "scripts/generate.sh").read_text()
assert "hosts.debian.tmpl" in generate and 'journal file-before "$cloud_template"' in generate and 'journal file-after "$cloud_template"' in generate
print("HOST DNS TEST OK: cloud-init template keeps the block after a restart, only when cloud-init manages the file, journalled.")
