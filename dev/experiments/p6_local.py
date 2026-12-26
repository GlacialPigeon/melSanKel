"""P6, the part of melSanKel: src/certificate_ways/own.py against a real Nginx Proxy Manager. Started by p6_local.sh."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
import catalogue
import plugins
from cli import base, proxy

stacks, address = Path(sys.argv[1]), sys.argv[2]
base.ROOT, base.WILDCARD = stacks, '*.lab.home.arpa'
catalogue.PROVIDER, catalogue.DOMAIN, catalogue.HOST, catalogue.STACKS, catalogue.CONFIGURED = 'lan', 'lab.home.arpa', address, str(stacks), True
proxy._nginx = lambda *arguments: subprocess.run(['docker', 'exec', 'p6-npm', 'nginx', *arguments], check=True, capture_output=True)
own = plugins.get('certificate_ways', 'own')
client = proxy.Npm()
client.authenticate(timeout=180)
if sys.argv[3] == 'first':
    own._ready(client)
    host = client.request('/nginx/proxy-hosts', {'domain_names': ['vault.lab.home.arpa'], 'forward_scheme': 'http', 'forward_host': 'p6-app', 'forward_port': 80,
                                                'certificate_id': proxy.existing_wildcard(client)['id'], 'ssl_forced': True})
    print('INFO  proxy host', host['id'], proxy.certificate_end(client))
else:
    own.RENEW = own.DAYS + 1  # as if it ended soon
    own.renew()
print([{k: c[k] for k in ('id', 'provider', 'domain_names', 'expires_on')} for c in client.request('/nginx/certificates')])
