#!/usr/bin/env bash
# P15: `mlsk people apply`, `confirm`, `remove` and `delete` with the real Vaultwarden, Nextcloud and Paperless. The owner has two-step login.
set -Eeuo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"; here="$root/dev/experiments"
sudo apt-get update -q >/dev/null; sudo apt-get install -yq restic rclone age imagemagick fonts-dejavu-core python3-yaml python3-cryptography >/dev/null
trap 'code=$?; [ $code = 0 ] || { for name in mlsk-vaultwarden mlsk-nextcloud mlsk-paperless; do echo "== $name"; docker logs --tail 40 $name 2>&1 | grep -v fontTools; done; docker ps -a; }; exit $code' EXIT
domain=test-lab.duckdns.org; tls="$(mktemp -d)"; chmod 755 "$tls"
openssl req -x509 -newkey rsa:2048 -nodes -days 2 -keyout "$tls/tls.key" -out "$tls/tls.crt" -subj "/CN=vault.$domain" \
  -addext "subjectAltName=DNS:vault.$domain" -addext 'basicConstraints=critical,CA:TRUE' 2>/dev/null
chmod 644 "$tls/tls.key"
echo "127.0.0.1 vault.$domain" | sudo tee -a /etc/hosts >/dev/null
cat > "$tls/nginx.conf" <<NGINX
server { listen 443 ssl; server_name vault.$domain; ssl_certificate /tls/tls.crt; ssl_certificate_key /tls/tls.key;
  client_max_body_size 50m; resolver 127.0.0.11 valid=5s; set \$vault mlsk-vaultwarden;
  location / { proxy_pass http://\$vault:80; proxy_set_header Host \$http_host; proxy_set_header X-Forwarded-Proto https; proxy_set_header X-Real-IP \$remote_addr; } }
NGINX
docker network create --label io.melsankel.managed=true mlsk_lab >/dev/null
docker run -d --name mail --network mlsk_lab --network-alias mailpit -p 127.0.0.1:8025:8025 axllent/mailpit >/dev/null
docker run -d --name tls --network mlsk_lab -p 127.0.0.1:443:443 -v "$tls/nginx.conf:/etc/nginx/conf.d/default.conf:ro" -v "$tls:/tls:ro" nginx:alpine >/dev/null
export MLSK_CONFIG="$HOME/.config/melsankel/config.toml"
sudo env "PATH=$PATH" "MLSK_CONFIG=$MLSK_CONFIG" "OWNER=$(id -u):$(id -g)" /usr/bin/python3 "$here/p15_accounts.py" prepare
echo "bw $(bw --version)"
SSL_CERT_FILE="$tls/tls.crt" NODE_EXTRA_CA_CERTS="$tls/tls.crt" BW_URL="https://vault.$domain" BW_CA="$tls/tls.crt" /usr/bin/python3 "$here/p15_accounts.py" people
