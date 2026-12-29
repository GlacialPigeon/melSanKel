#!/usr/bin/env bash
# P7: cloudflared in front of a real Nginx Proxy Manager. A quick tunnel (no account, a random name) goes the same way as the real one:
# internet, Cloudflare, cloudflared, HTTPS with the name of the service, proxy, service. Also: is the visitor's address right, can a
# visitor pretend another one, and does Docker see that the tunnel is connected.
set -Eeuo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"
work="$(mktemp -d)"; cd "$work"
trap 'code=$?; [ $code = 0 ] || { docker logs --tail 40 p7-tunnel; docker logs --tail 20 p7-npm; }; docker rm -f p7-npm p7-app p7-tunnel >/dev/null 2>&1 || true; exit $code' EXIT
ok() { echo "OK    $*"; }
PYTHONPATH="$root/src" python3 -c "
import json, pin_images
print('PIN  ', json.dumps(pin_images.resolve('cloudflared/app', 'cloudflare/cloudflared', 'latest')))"
name=vault.example.com
docker network create p7 >/dev/null
printf 'server { listen 80; location / { default_type text/plain; return 200 "seen=$http_x_real_ip host=$host\\n"; } }\n' >app.conf
docker run -d --name p7-app --network p7 -v "$work/app.conf:/etc/nginx/conf.d/default.conf:ro" nginx:alpine >/dev/null
docker run -d --name p7-npm --network p7 --network-alias nginx-proxy-manager -p 127.0.0.1:8181:81 -p 127.0.0.1:8443:443 -v p7-data:/data -v p7-certs:/etc/letsencrypt \
  -e INITIAL_ADMIN_EMAIL=admin@example.com -e INITIAL_ADMIN_PASSWORD=only-for-this-test jc21/nginx-proxy-manager:latest >/dev/null
api=http://127.0.0.1:8181/api; token=''
for _ in $(seq 90); do
  token="$(curl -fsS -H 'Content-Type: application/json' -d '{"identity":"admin@example.com","secret":"only-for-this-test"}' "$api/tokens" 2>/dev/null | jq -r '.token // empty')" && [ -n "$token" ] && break
  sleep 2
done
call() { curl -fsS -H "Authorization: Bearer $token" "$@"; }
openssl req -x509 -newkey rsa:2048 -nodes -days 30 -keyout key -out crt -subj "/CN=$name" -addext "subjectAltName=DNS:$name" 2>/dev/null
chmod 644 crt
id="$(call -H 'Content-Type: application/json' -d '{"provider":"other","nice_name":"p7"}' "$api/nginx/certificates" | jq -r .id)"
call -F certificate=@crt -F certificate_key=@key "$api/nginx/certificates/$id/upload" >/dev/null
range="$(docker network inspect p7 -f '{{(index .IPAM.Config 0).Subnet}}')"
extra="set_real_ip_from $range;\nreal_ip_header CF-Connecting-IP;"
call -H 'Content-Type: application/json' -d "{\"domain_names\":[\"$name\"],\"forward_scheme\":\"http\",\"forward_host\":\"p7-app\",\"forward_port\":80,\"certificate_id\":$id,\"ssl_forced\":true,\"advanced_config\":\"$extra\"}" \
  "$api/nginx/proxy-hosts" | jq -c '{id,enabled,meta}'
sleep 2; docker exec p7-npm nginx -t 2>&1 | tail -1

docker run -d --name p7-tunnel --network p7 -v "$work/crt:/crt:ro" --health-cmd 'none' cloudflare/cloudflared:latest version >/dev/null; docker logs p7-tunnel; docker rm -f p7-tunnel >/dev/null
cat >compose.yaml <<YAML
services:
  app:
    image: cloudflare/cloudflared:latest
    container_name: p7-tunnel
    command: [tunnel, --no-autoupdate, --metrics, '127.0.0.1:2000', --url, 'https://nginx-proxy-manager:443', --origin-server-name, $name, --http-host-header, $name, --origin-ca-pool, /crt]
    healthcheck: {test: [CMD, cloudflared, tunnel, --metrics, '127.0.0.1:2000', ready], interval: 30s, timeout: 10s, retries: 3, start_period: 60s, start_interval: 2s}
    volumes: ['$work/crt:/crt:ro']
    networks: [default]
networks: {default: {external: true, name: p7}}
YAML
docker compose up -d --wait --wait-timeout 90 2>&1 | tail -2; ok 'Docker says healthy when the tunnel is connected'
docker inspect p7-tunnel -f '{{.State.Health.Status}} user={{.Config.User}}'
address="$(docker logs p7-tunnel 2>&1 | grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' | head -1)"
mine="$(curl -4fsS https://1.1.1.1/cdn-cgi/trace | sed -n 's/^ip=//p')"
for _ in $(seq 30); do answer="$(curl -4fsS "$address/" 2>why)" && break; sleep 3; done
[[ "$answer" == "seen=$mine host=$name" ]] && ok 'the service sees the address of the visitor' || {
  echo "seen something else"; echo "$answer" | sed "s/$mine/MINE/g"; cat why
  # Where it stops: the name at Cloudflare itself, the answer of Cloudflare, the proxy without the tunnel.
  curl -4sS -H 'accept: application/dns-json' "https://1.1.1.1/dns-query?name=${address#https://}&type=A" | head -c 600; echo
  curl -4sS -m 20 -o body -w 'through the tunnel: %{http_code}\n' "$address/" || true; head -c 400 body 2>/dev/null || true; echo
  curl -ksS -m 20 -w ' without it: %{http_code}\n' --resolve "$name:8443:127.0.0.1" "https://$name:8443/" | sed "s/$mine/MINE/g" || true
  exit 1; }
answer="$(curl -4fsS -H 'X-Real-IP: 192.0.2.66' -H 'X-Forwarded-For: 192.0.2.66' -H 'CF-Connecting-IP: 192.0.2.66' "$address/" || true)"
[[ "$answer" != *192.0.2.66* ]] && ok 'a visitor cannot pretend another address' || { echo "$answer"; exit 1; }
answer="$(curl -ksS -H 'X-Real-IP: 192.0.2.66' --resolve "$name:8443:127.0.0.1" "https://$name:8443/")"
[[ "$answer" != *192.0.2.66* ]] && ok 'neither can a device in the network with X-Real-IP' || { echo "$answer"; exit 1; }
