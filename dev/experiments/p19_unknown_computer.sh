#!/usr/bin/env bash
# P19: a computer that belongs to an older server reaches a new one at the same address. What does UrBackup write about it, and when? (131)
# Only AMD64: the program for Linux on ARM64 does not read /etc/hosts.
set -Eeuo pipefail
if [ "$(uname -m)" != x86_64 ]; then echo 'SKIP  no client for this system'; exit 0; fi
docker network create test >/dev/null
server() {  # NAME of its database
  docker rm -f urbackup >/dev/null 2>&1 || true
  mkdir -p "/tmp/$1" /tmp/backups; chmod 777 "/tmp/$1" /tmp/backups
  docker run -d --name urbackup --network test --tmpfs /var/log -v "/tmp/$1:/var/urbackup" -v /tmp/backups:/backups -p 127.0.0.1:55414:55414 uroni/urbackup-server:latest run --internet-only >/dev/null
  for _ in $(seq 60); do curl -fs -o /dev/null http://127.0.0.1:55414/ && break; sleep 2; done
}
ask() { curl -fsS "http://127.0.0.1:55414/x?a=$1&ses=${session:-}" "${@:2}"; }
sign_in() {  # without a password the page is open to everybody
  session=''; local said; said="$(ask login)"; echo "login: ${said//[A-Za-z0-9]\{20,\}/...}" | cut -c1-120
  session="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1]).get("session",""))' "$said")"
}
server first
sign_in
ask settings -d sa=general >/tmp/settings.json
python3 - "$session" <<'PY'
import json, sys, urllib.parse, urllib.request
found = json.load(open('/tmp/settings.json'))['settings']
values = {k: (v['value'] if isinstance(v, dict) and 'value' in v else v) for k, v in found.items()}
values = {k: str(v).lower() if isinstance(v, bool) else v for k, v in values.items() if not isinstance(v, (dict, list))}
values.update(internet_server='urbackup', internet_server_port=55415, default_dirs='/documents', sa='general_save')
print('settings', 'saved_ok' in json.load(urllib.request.urlopen('http://127.0.0.1:55414/x?a=settings&ses=' + sys.argv[1], urllib.parse.urlencode(values).encode())))
PY
new="$(ask add_client -d clientname='Old PC')"
number="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["new_clientid"])' "$new")"; key="$(python3 -c 'import json,sys; print(json.loads(sys.argv[1])["new_authkey"])' "$new")"
for _ in $(seq 60); do curl -fsSo /tmp/client.sh "http://127.0.0.1:55414/x?a=download_client&clientid=$number&authkey=$key&os=linux&ses=$session" && [ "$(stat -c %s /tmp/client.sh)" -gt 5000 ] && break; sleep 5; done
mkdir -p /tmp/documents; echo one >/tmp/documents/one.txt
docker run -d --name pc --network test -v /tmp/client.sh:/client.sh:ro -v /tmp/documents:/documents debian:13 bash -c 'apt-get update -qq && apt-get install -yqq procps >/dev/null; TF=1 bash /client.sh -- silent; sleep 9999' >/dev/null
for _ in $(seq 100); do docker exec urbackup grep -q "Old PC" /var/log/urbackup.log && break; sleep 4; done
echo "== the first server"; docker exec urbackup tail -8 /var/log/urbackup.log
server second
start=$SECONDS
while [ $((SECONDS - start)) -lt 1500 ]; do
  if docker exec urbackup grep -i "unknown client" /var/log/urbackup.log; then echo "OK    after $((SECONDS - start)) s"; break; fi
  sleep 10
done
sleep 400
echo "== every attempt"; docker exec urbackup grep -i "unknown client\|authentication" /var/log/urbackup.log || true
echo "== docker logs"; docker logs urbackup 2>&1 | grep -i "unknown\|authentication" | tail -5 || true
echo "== the log"; docker exec urbackup sh -c 'ls -la /var/log; tail -20 /var/log/urbackup.log'
echo "== the page"; sign_in; ask status | head -c 1500; echo
echo "== the computer"; docker exec pc sh -c 'tail -15 /var/log/urbackupclient.log; urbackupclientctl status' || true
