#!/usr/bin/env bash
# P6: a domain without a provider. An own certificate authority that is only valid for one local domain, its certificate in
# Nginx Proxy Manager, the renewal in the same place, and who trusts it (curl, Python, Uptime Kuma, the Bitwarden CLI).
set -Eeuo pipefail
work="$(mktemp -d)"; cd "$work"
trap 'code=$?; [ $code = 0 ] || docker logs --tail 60 p6-npm; docker rm -f p6-npm p6-app >/dev/null 2>&1 || true; exit $code' EXIT
domain=lab.home.arpa
ok() { echo "OK    $*"; }

openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 3650 -keyout ca.key -out ca.crt -subj '/CN=melSanKel lab.home.arpa' \
  -addext 'basicConstraints=critical,CA:TRUE,pathlen:0' -addext 'keyUsage=critical,keyCertSign,cRLSign' \
  -addext "nameConstraints=critical,permitted;DNS:$domain" 2>/dev/null
leaf() { # file, names
  openssl req -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -keyout "$1.key" -out "$1.csr" -subj "/CN=$domain" 2>/dev/null
  printf 'basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=serverAuth\nsubjectAltName=%s\n' "$2" >"$1.ext"
  openssl x509 -req -in "$1.csr" -CA ca.crt -CAkey ca.key -CAcreateserial -days 397 -extfile "$1.ext" -out "$1.crt" 2>/dev/null
}
leaf one "DNS:$domain,DNS:*.$domain"; leaf two "DNS:$domain,DNS:*.$domain"; leaf wrong 'DNS:bank.example.com'
openssl verify -CAfile ca.crt one.crt two.crt >/dev/null; ok 'the certificate of the local domain is valid'
if openssl verify -CAfile ca.crt wrong.crt >/dev/null 2>&1; then echo 'the authority must not be valid for another domain'; exit 1; fi
ok 'the same authority cannot make a valid certificate for another domain'

docker network create p6 >/dev/null 2>&1 || true
docker run -d --name p6-app --network p6 nginx:alpine >/dev/null
docker run -d --name p6-npm --network p6 --network-alias "vault.$domain" -p 127.0.0.1:8181:81 -p 127.0.0.1:8444:443 \
  -v p6-data:/data -v p6-certs:/etc/letsencrypt -e INITIAL_ADMIN_EMAIL=admin@example.com -e INITIAL_ADMIN_PASSWORD=only-for-this-test jc21/nginx-proxy-manager:latest >/dev/null
api=http://127.0.0.1:8181/api; token=''
for _ in $(seq 90); do
  token="$(curl -fsS -H 'Content-Type: application/json' -d '{"identity":"admin@example.com","secret":"only-for-this-test"}' "$api/tokens" 2>/dev/null | jq -r '.token // empty')" && [ -n "$token" ] && break
  sleep 2
done
[ -n "$token" ]
call() { curl -fsS -H "Authorization: Bearer $token" "$@"; }
id="$(call -H 'Content-Type: application/json' -d "{\"provider\":\"other\",\"nice_name\":\"$domain\"}" "$api/nginx/certificates" | jq -r .id)"
upload() { call -F "certificate=@$1.crt" -F "certificate_key=@$1.key" "$api/nginx/certificates/$id/upload" >/dev/null; }
upload one
call "$api/nginx/certificates" | jq -c '.[]|{id,provider,domain_names,expires_on}'
call -H 'Content-Type: application/json' -d "{\"domain_names\":[\"vault.$domain\"],\"forward_scheme\":\"http\",\"forward_host\":\"p6-app\",\"forward_port\":80,\"certificate_id\":$id,\"ssl_forced\":true}" "$api/nginx/proxy-hosts" | jq -c '.meta'
served() { openssl s_client -connect 127.0.0.1:8444 -servername "vault.$domain" </dev/null 2>/dev/null | openssl x509 -noout -fingerprint; }
print() { openssl x509 -in "$1.crt" -noout -fingerprint; }
sleep 3
[ "$(served)" = "$(print one)" ]; ok 'Nginx Proxy Manager serves the uploaded certificate'
upload two; sleep 3
if [ "$(served)" = "$(print two)" ]; then ok 'a new certificate in the same place is served at once'
else docker exec p6-npm nginx -s reload; sleep 2; [ "$(served)" = "$(print two)" ]; ok 'a new certificate in the same place needs a reload of nginx'; fi

curl -fsS --cacert ca.crt --resolve "vault.$domain:8444:127.0.0.1" "https://vault.$domain:8444/" >/dev/null; ok 'curl trusts it'
if curl -fsS --resolve "vault.$domain:8444:127.0.0.1" "https://vault.$domain:8444/" >/dev/null 2>&1; then echo 'must be refused without the authority'; exit 1; fi
ok 'without the authority on the device it is refused'
python3 - "$work/ca.crt" "vault.$domain" <<'PY'
import socket, ssl, sys
context = ssl.create_default_context(cafile=sys.argv[1])
with socket.create_connection(('127.0.0.1', 8444)) as raw, context.wrap_socket(raw, server_hostname=sys.argv[2]) as secure:
    print('OK    Python trusts it,', secure.version())
PY
chmod 644 ca.crt
probe="fetch('https://vault.$domain/').then(r=>console.log(r.status)).catch(e=>{console.log('refused',e.cause&&e.cause.code);process.exit(3)})"
[ "$(docker run --rm --network p6 -v "$work/ca.crt:/ca.crt:ro" -e NODE_EXTRA_CA_CERTS=/ca.crt --entrypoint node louislam/uptime-kuma:2 -e "$probe")" = 200 ]
ok 'Uptime Kuma trusts it with NODE_EXTRA_CA_CERTS (the Bitwarden CLI is the same runtime, see P1)'
docker run --rm --network p6 --entrypoint node louislam/uptime-kuma:2 -e "$probe" && { echo 'must be refused'; exit 1; } || ok 'and refuses it without'
