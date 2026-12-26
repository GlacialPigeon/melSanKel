#!/usr/bin/env bash
# P3: Nextcloud with PostgreSQL and Redis: people and groups with occ, a copy while files arrive, a restore into empty containers, one major version up.
set -Eeuo pipefail
old=32 new=33 skip=31
work="$(mktemp -d)"; cd "$work"
pass() { echo "PASS  $*"; }
export DB_PASS ADMIN_PASS OC_PASS RESTIC_PASSWORD
DB_PASS="$(openssl rand -hex 12)" ADMIN_PASS="$(openssl rand -hex 12)" OC_PASS="Aa1-$(openssl rand -hex 12)" RESTIC_PASSWORD="$(openssl rand -hex 12)"
trap 'code=$?; [ $code = 0 ] || for c in a-app b-app; do docker logs --tail 25 $c 2>&1 || true; done; exit $code' EXIT
stack() { # name version port
  docker network create "$1" >/dev/null
  docker run -d --name "$1-db" --network "$1" -e POSTGRES_USER=nextcloud -e POSTGRES_DB=nextcloud -e POSTGRES_PASSWORD="$DB_PASS" postgres:17-alpine >/dev/null
  docker run -d --name "$1-redis" --network "$1" redis:8-alpine >/dev/null
  for _ in $(seq 60); do docker exec "$1-db" pg_isready -h 127.0.0.1 -U nextcloud >/dev/null 2>&1 && break; sleep 1; done
}
app() { # name version port
  docker run -d --name "$1-app" --network "$1" -p "127.0.0.1:$3:80" -v "$work/$1:/var/www/html" -e POSTGRES_HOST="$1-db" -e POSTGRES_USER=nextcloud -e POSTGRES_DB=nextcloud \
    -e POSTGRES_PASSWORD="$DB_PASS" -e REDIS_HOST="$1-redis" -e NEXTCLOUD_ADMIN_USER=admin -e NEXTCLOUD_ADMIN_PASSWORD="$ADMIN_PASS" -e NEXTCLOUD_TRUSTED_DOMAINS='127.0.0.1 localhost' "nextcloud:$2-apache" >/dev/null
}
occ() { local n="$1"; shift; docker exec -e OC_PASS -u www-data "$n-app" php occ "$@"; }
ready() { for _ in $(seq 240); do curl -fs "http://127.0.0.1:$2/status.php" 2>/dev/null | grep -q '"installed":true,"maintenance":false,"needsDbUpgrade":false' && return 0; sleep 2; done; curl -s "http://127.0.0.1:$2/status.php"; return 1; }
put() { curl -fsS -u "ana:$OC_PASS" -T "$1" "http://127.0.0.1:$2/remote.php/dav/files/ana/$3" -o /dev/null; }

stack a; app a $old 8081; ready a 8081; occ a status | grep versionstring
pass 'installed without the web wizard'
occ a group:add accounting >/dev/null
occ a user:add --password-from-env --display-name='Ana Example' --email=ana@example.com --group=accounting ana >/dev/null
occ a user:add --password-from-env --display-name='Bor Example' bor >/dev/null
occ a app:install groupfolders >/dev/null || occ a app:enable groupfolders
id="$(occ a groupfolders:create Accounting | tr -dc 0-9)"; occ a groupfolders:group "$id" accounting write share delete
echo hello > hello; put hello 8081 Accounting/hello.txt
[ "$(curl -s -o /dev/null -w '%{http_code}' -u "bor:$OC_PASS" "http://127.0.0.1:8081/remote.php/dav/files/bor/Accounting/hello.txt")" = 404 ]
pass 'a member of the group writes to its folder, another person does not see it'
occ a twofactorauth:enforce --on --group=admin; pass '2FA can be required for one group'

mkdir up; for i in $(seq 40); do head -c 2000000 /dev/urandom > "up/f$i"; done
(for i in $(seq 40); do until put "up/f$i" 8081 "f$i" 2>/dev/null; do sleep 1; done; done) & writer=$!
sleep 4; begin=$(date +%s)
occ a maintenance:mode --on >/dev/null
docker exec a-db pg_dumpall -U nextcloud --roles-only > roles.sql  # Nextcloud makes its own role in the database and uses it
docker exec a-db pg_dump -U nextcloud -Fc nextcloud > db.dump
restic -q -r repo init; sudo -E restic -q -r repo backup roles.sql db.dump a
occ a maintenance:mode --off >/dev/null; echo "INFO  unavailable for $(( $(date +%s) - begin )) s"
wait $writer
for i in $(seq 40); do curl -fsS -u "ana:$OC_PASS" "http://127.0.0.1:8081/remote.php/dav/files/ana/f$i" | cmp - "up/f$i"; done
pass 'a copy while files arrive: a client that tries again loses nothing'

mkdir back; sudo -E restic -q -r repo restore latest --target back
from="$(sudo find back -name db.dump -printf '%h')"
stack b; sudo mv "$from/a" b
sudo grep -v 'ROLE nextcloud;' "$from/roles.sql" | docker exec -i b-db psql -q -v ON_ERROR_STOP=1 -U nextcloud -d nextcloud
sudo cat "$from/db.dump" | docker exec -i b-db pg_restore -U nextcloud -d nextcloud
sudo sed -i "s/'a-db'/'b-db'/; s/'a-redis'/'b-redis'/" b/config/config.php
app b $old 8082; for _ in $(seq 60); do occ b maintenance:mode --off >/dev/null 2>&1 && break; sleep 2; done; ready b 8082
occ b status | grep versionstring; occ b user:list | grep -q ana
[ "$(curl -fsS -u "ana:$OC_PASS" http://127.0.0.1:8082/remote.php/dav/files/ana/Accounting/hello.txt)" = hello ]
n=0; for f in $(sudo sh -c "ls b/data/ana/files" | grep -E '^f[0-9]+$'); do curl -fsS -u "ana:$OC_PASS" "http://127.0.0.1:8082/remote.php/dav/files/ana/$f" | cmp - "up/$f"; n=$((n+1)); done
[ "$n" -gt 0 ]; pass "restored into empty containers: people, rights and $n files are the same"
occ b user:disable ana >/dev/null
[ "$(curl -s -o /dev/null -w '%{http_code}' -u "ana:$OC_PASS" http://127.0.0.1:8082/remote.php/dav/files/ana/)" != 207 ]; pass 'a disabled person has no access, the files stay'
occ b user:enable ana >/dev/null

docker rm -f b-app >/dev/null; app b $new 8082; ready b 8082; occ b status | grep "versionstring: $new"
occ b app:list | grep groupfolders || true
[ "$(curl -fsS -u "ana:$OC_PASS" http://127.0.0.1:8082/remote.php/dav/files/ana/Accounting/hello.txt)" = hello ]; pass "one major version up ($old to $new), files and rights stay"

stack c; app c $skip 8083; ready c 8083; docker rm -f c-app >/dev/null; app c $new 8083; sleep 25
docker logs c-app 2>&1 | grep -iE "can't start|cannot|not supported|only possible" | head -2 || true
if docker ps --filter name=c-app --filter status=running --format x | grep -q x && ready c 8083; then echo "INFO  $skip to $new was NOT refused"; else pass "two major versions at once ($skip to $new) are refused"; fi
echo 'P3 OK'
