#!/usr/bin/env bash
# P6: a domain without a provider. The own certificate authority of melSanKel in a real Nginx Proxy Manager: the first certificate, the
# download for the devices, the renewal, and who trusts it (curl, Python, Uptime Kuma, the Bitwarden CLI has the same runtime).
set -Eeuo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
work="$(mktemp -d)"; cd "$work"
trap 'code=$?; [ $code = 0 ] || docker logs --tail 60 p6-npm; docker rm -f p6-npm p6-app >/dev/null 2>&1 || true; exit $code' EXIT
name=vault.lab.home.arpa
ok() { echo "OK    $*"; }
python3 -c 'import yaml' 2>/dev/null || sudo apt-get install -yq python3-yaml >/dev/null
docker network create p6 >/dev/null 2>&1 || true
docker run -d --name p6-app --network p6 nginx:alpine >/dev/null
docker run -d --name p6-npm --network p6 --network-alias "$name" -p 127.0.0.1:8181:81 -p 127.0.0.1:8080:80 -p 127.0.0.1:8444:443 -v p6-data:/data -v p6-certs:/etc/letsencrypt \
  -e INITIAL_ADMIN_EMAIL=admin@example.com -e INITIAL_ADMIN_PASSWORD=only-for-this-test jc21/nginx-proxy-manager:latest >/dev/null
mkdir -p stacks/nginx-proxy-manager stacks/_lab
printf 'HOST_PORT="8181"\nINITIAL_ADMIN_EMAIL="admin@example.com"\nINITIAL_ADMIN_PASSWORD="only-for-this-test"\n' >stacks/nginx-proxy-manager/.env
authority="$work/stacks/nginx-proxy-manager/authority/authority.crt"
served() { openssl s_client -connect 127.0.0.1:8444 -servername "$name" </dev/null 2>/dev/null | openssl x509 -noout -fingerprint; }

python3 "$here/p6_local.py" "$work/stacks" 127.0.0.1 first; sleep 3
first="$(served)"
curl -fsS --cacert "$authority" --resolve "$name:8444:127.0.0.1" "https://$name:8444/" >/dev/null; ok 'curl trusts the certificate in the proxy'
if curl -fsS --resolve "$name:8444:127.0.0.1" "https://$name:8444/" >/dev/null 2>&1; then echo 'must be refused without the authority'; exit 1; fi
ok 'without the authority on the device it is refused'
kind="$(curl -fsS -o download.crt -w '%{content_type}' http://127.0.0.1:8080/certificate.crt)"
openssl x509 -in download.crt -noout -subject -enddate; cmp download.crt "$authority"; ok "a device gets the authority from http://ADDRESS/certificate.crt ($kind)"
curl -fsS http://127.0.0.1:8080/certificate | grep -q 'Install the certificate of this server'; ok 'the page with the instructions opens'
[ "$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8080/)" = 404 ]; ok 'the rest of the address is a 404'

python3 "$here/p6_local.py" "$work/stacks" 127.0.0.1 again; sleep 3
[ "$(served)" != "$first" ]; ok 'the renewed certificate is served'
curl -fsS --cacert download.crt --resolve "$name:8444:127.0.0.1" "https://$name:8444/" >/dev/null; ok 'a device keeps the authority it has'

probe="fetch('https://$name/').then(r=>console.log(r.status)).catch(e=>{console.log('refused',e.cause&&e.cause.code);process.exit(3)})"
[ "$(docker run --rm --network p6 -v "$authority:/etc/ssl/own-authority.crt:ro" -e NODE_EXTRA_CA_CERTS=/etc/ssl/own-authority.crt --entrypoint node louislam/uptime-kuma:2 -e "$probe")" = 200 ]
ok 'Uptime Kuma trusts it with NODE_EXTRA_CA_CERTS'
