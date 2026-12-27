#!/usr/bin/env bash
# P1: starts Vaultwarden behind HTTPS and Mailpit, then runs p1_vaultwarden.py.
set -Eeuo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
work="$(mktemp -d)"; cd "$work"
trap 'code=$?; [ $code = 0 ] || docker logs --tail 60 p1-vault; docker rm -f p1-vault p1-mail p1-tls >/dev/null 2>&1 || true; exit $code' EXIT
openssl req -x509 -newkey rsa:2048 -nodes -days 2 -keyout tls.key -out tls.crt -subj '/CN=localhost' \
  -addext 'subjectAltName=DNS:localhost' -addext 'basicConstraints=critical,CA:TRUE' 2>/dev/null
chmod 644 tls.key
cat > nginx.conf <<'NGINX'
server { listen 443 ssl; server_name localhost; ssl_certificate /tls/tls.crt; ssl_certificate_key /tls/tls.key;
  client_max_body_size 50m;
  location / { proxy_pass http://p1-vault:80; proxy_set_header Host $http_host; proxy_set_header X-Forwarded-Proto https; proxy_set_header X-Real-IP $remote_addr; } }
NGINX
docker network create p1 >/dev/null
docker run -d --name p1-mail --network p1 -p 127.0.0.1:8025:8025 axllent/mailpit:latest >/dev/null
docker run -d --name p1-vault --network p1 -v "$work/data:/data" -e DOMAIN=https://localhost:8443 -e SIGNUPS_ALLOWED=true -e INVITATIONS_ALLOWED=true \
  -e SMTP_HOST=p1-mail -e SMTP_PORT=1025 -e SMTP_SECURITY=off -e SMTP_FROM=vault@example.com vaultwarden/server:latest >/dev/null
docker run -d --name p1-tls --network p1 -p 127.0.0.1:8443:443 -v "$work/nginx.conf:/etc/nginx/conf.d/default.conf:ro" -v "$work:/tls:ro" nginx:alpine >/dev/null
for _ in $(seq 60); do curl -fsk https://localhost:8443/alive >/dev/null 2>&1 && break; sleep 1; done
docker exec p1-vault /vaultwarden --version
echo "bw $(bw --version)"
NODE_EXTRA_CA_CERTS="$work/tls.crt" BW_URL=https://localhost:8443 BW_CA="$work/tls.crt" P1_DB="$work/data/db.sqlite3" python3 "$here/p1_vaultwarden.py"
