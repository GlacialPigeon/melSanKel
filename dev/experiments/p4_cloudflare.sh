#!/usr/bin/env bash
# P4, the part that needs no account: does Nginx Proxy Manager know Cloudflare the way src/providers/cloudflare.py asks for it, and what
# does the real Cloudflare answer to a token that does not exist?
set -Eeuo pipefail
cd "$(dirname "$0")/../.."
docker run --rm --entrypoint cat jc21/nginx-proxy-manager:latest /app/certbot/dns-plugins.json > /tmp/plugins.json
python3 - <<'PY'
import json, sys
sys.path.insert(0, 'src')
import plugins
p = plugins.get('providers', 'cloudflare')
entry = json.load(open('/tmp/plugins.json'))[p.npm_certificate_meta('x')['dns_provider']]
print('INFO ', {k: v for k, v in entry.items() if k != 'dependencies'})
key = p.npm_certificate_meta('x')['dns_provider_credentials'].split('=')[0]
assert key in entry['credentials'], entry
print('PASS  Nginx Proxy Manager knows the provider and the name of the credential')
for token in ('a' * 40, 'cfut_' + 'b' * 48):
    code, answer = p._ask('/zones?name=example.com', token, __import__('urllib.request').request.urlopen)
    print('INFO  Cloudflare answers', code)
    assert p.token_problem(token, 'example.com') == p.NOT_ACCEPTED
print('PASS  a token that does not exist is refused at once with our sentence')
print('P4 OK')
PY
