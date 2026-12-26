#!/usr/bin/env bash
# P10: Paperless with PostgreSQL, Redis, Gotenberg and Tika, a Samba folder for scanners, text recognition in Slovenian, how much memory it
# takes, and copies of only the changes: while it runs, then a short stop, then a restore into an empty folder.
set -Eeuo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"
work="$(mktemp -d)"; chmod 755 "$work"; cd "$work"
trap 'code=$?; [ $code = 0 ] || { docker compose ps -a; docker compose logs --tail 40 app | grep -v fontTools; }; docker compose down -v >/dev/null 2>&1 || true; exit $code' EXIT
ok() { echo "OK    $*"; }
sudo apt-get update -q >/dev/null; sudo apt-get install -yq restic smbclient rclone fonts-dejavu-core imagemagick libreoffice-writer-nogui >/dev/null 2>&1 || sudo apt-get install -yq restic smbclient imagemagick fonts-dejavu-core >/dev/null
PYTHONPATH="$root/src" python3 -c "
import json, pin_images
for service, repository, tag in (('paperless/app','ghcr.io/paperless-ngx/paperless-ngx','latest'),('paperless/db','postgres','18'),('paperless/redis','redis','8'),('paperless/gotenberg','gotenberg/gotenberg','8.38'),('paperless/tika','apache/tika','3.3.1.0'),('scanner/app','crazymax/samba','latest')):
    try: print('PIN  ', json.dumps(pin_images.resolve(service, repository, tag)))
    except Exception as error: print('PIN   failed', service, error)"
mkdir -p paperless/{data,media,consume/accounting,postgres}
sudo chown -R 1000:1000 paperless/data paperless/media paperless/consume
cat >samba.yml <<'Y'
auth:
  - {user: scanner, group: scanner, uid: 1000, gid: 1000, password_file: /run/scanner-password}
global: ["server min protocol = SMB2", "disable netbios = yes"]
share:
  - {name: scanner, path: /scanner, browsable: yes, readonly: no, guestok: no, validusers: scanner, writelist: scanner}
Y
printf 'only-for-this-test' >password; chmod 644 password samba.yml
cat >compose.yaml <<'Y'
name: p10
services:
  db: {image: 'postgres:18', environment: {POSTGRES_DB: paperless, POSTGRES_USER: paperless, POSTGRES_PASSWORD: only-for-this-test}, volumes: ['./paperless/postgres:/var/lib/postgresql'],
       healthcheck: {test: [CMD-SHELL, 'pg_isready -U paperless -d paperless'], interval: 10s, start_period: 60s, start_interval: 1s}}
  redis: {image: 'redis:8', command: [redis-server, --save, '', --appendonly, 'no'], healthcheck: {test: [CMD, redis-cli, ping], interval: 10s, start_period: 30s, start_interval: 1s}}
  gotenberg: {image: 'gotenberg/gotenberg:8.38', command: [gotenberg, --chromium-disable-javascript=true, '--chromium-allow-list=^file:///tmp/.*']}
  tika: {image: 'apache/tika:3.3.1.0'}
  app:
    image: ghcr.io/paperless-ngx/paperless-ngx:latest
    depends_on: {db: {condition: service_healthy}, redis: {condition: service_healthy}}
    ports: ['127.0.0.1:8000:8000']
    environment: {PAPERLESS_REDIS: 'redis://redis:6379', PAPERLESS_DBENGINE: postgresql, PAPERLESS_DBHOST: db, PAPERLESS_DBPASS: only-for-this-test, PAPERLESS_SECRET_KEY: only-for-this-test-only-for-this-test-only-for-this, PAPERLESS_URL: 'https://documents.example.com',
      PAPERLESS_ADMIN_USER: owner, PAPERLESS_ADMIN_PASSWORD: only-for-this-test, PAPERLESS_ADMIN_MAIL: owner@example.com, PAPERLESS_OCR_LANGUAGE: slv+eng, USERMAP_UID: 1000, USERMAP_GID: 1000,
      PAPERLESS_TIKA_ENABLED: 1, PAPERLESS_TIKA_ENDPOINT: 'http://tika:9998', PAPERLESS_TIKA_GOTENBERG_ENDPOINT: 'http://gotenberg:3000', PAPERLESS_CONSUMER_RECURSIVE: 'true', PAPERLESS_CONSUMER_SUBDIRS_AS_TAGS: 'true', PAPERLESS_TASK_WORKERS: 1}
    volumes: ['./paperless/data:/usr/src/paperless/data', './paperless/media:/usr/src/paperless/media', './paperless/consume:/usr/src/paperless/consume', './languages/slv.traineddata:/usr/share/tesseract-ocr/5/tessdata/slv.traineddata:ro']
  samba: {image: 'crazymax/samba:latest', ports: ['127.0.0.1:1445:445'], environment: {TZ: UTC}, volumes: ['./samba.yml:/data/config.yml:ro', './password:/run/scanner-password:ro', './paperless/consume:/scanner']}
Y
docker compose pull -q
# The languages come once from the packages of the image's own system and stay on the server: then it also starts without the internet.
mkdir languages; docker run --rm --entrypoint sh -v "$work/languages:/out" ghcr.io/paperless-ngx/paperless-ngx:latest -c 'apt-get -qq update >/dev/null && apt-get -qq install -y tesseract-ocr-slv tesseract-ocr-hrv >/dev/null 2>&1 && cp /usr/share/tesseract-ocr/5/tessdata/slv.traineddata /usr/share/tesseract-ocr/5/tessdata/hrv.traineddata /out/'
ls -l languages; start=$SECONDS; docker compose up -d --wait --wait-timeout 420 2>&1 | tail -3; echo "INFO  first start: $((SECONDS-start)) s"
docker compose exec -T app sh -c 'tesseract --list-langs | tr "\n" " "; id -u' ; docker image ls --format '{{.Repository}} {{.Size}}' | grep -E 'paperless|postgres|redis|gotenberg|tika|samba'
docker inspect "$(docker compose ps -q app)" -f '{{json .Config.Healthcheck}}'; docker inspect "$(docker compose ps -q samba)" -f '{{json .Config.Healthcheck}}'
api() { curl -fsS -u owner:only-for-this-test -H 'Accept: application/json' "http://127.0.0.1:8000/api/$1"; }
documents() { api documents/ | jq .count; }
until_documents() { for _ in $(seq 120); do [ "$(documents)" -ge "$1" ] && return 0; sleep 2; done; return 1; }
convert -size 1240x1754 xc:white -font DejaVu-Sans -pointsize 44 -fill black -annotate +100+300 'Račun za električno energijo\nŠtevilka 2026-117\nŽiga Čuček' scan.png; convert scan.png scan.pdf
smb() { smbclient //127.0.0.1/scanner -p 1445 -U scanner%"$1" -c "$2"; }
smb wrong 'ls' >/dev/null 2>&1 && { echo 'a wrong password must be refused'; exit 1; } || ok 'the folder of the scanner needs the password'
smb only-for-this-test 'cd accounting; put scan.pdf racun.pdf' ; until_documents 1; ok 'a scan becomes a document'
sleep 3; [ -z "$(ls -A paperless/consume/accounting)" ] && ok 'and disappears from the folder' || ls -laR paperless/consume
api 'documents/?fields=content,tags,title,owner' | jq -c '.results[0]|{title,tags,owner,content}'; api tags/ | jq -c '[.results[].name]'
api 'documents/?query=električno' | jq -r '"INFO  found by a Slovenian word: \(.count)"'
echo 'Ponudba za popravilo strehe' >offer.txt
if command -v soffice >/dev/null && soffice --headless --convert-to 'docx:MS Word 2007 XML' offer.txt >/dev/null 2>&1 && [ -f offer.docx ]; then
  smb only-for-this-test 'put offer.docx'; if until_documents 2; then ok 'a Word document works'; else echo 'INFO  a Word document does not work'; fi
else echo 'INFO  no Word document could be made here'; fi
docker stats --no-stream --format 'INFO  memory {{.Name}} {{.MemUsage}}'
echo "INFO  documents in PostgreSQL: $(docker compose exec -T db psql -U paperless -d paperless -Atc 'select count(*) from documents_document')"
docker compose logs app 2>&1 | grep -iE 'tika|offer|error|warn' | grep -v fontTools | tail -8 | cut -c1-300 || true

export RESTIC_PASSWORD=only-for-this-test RESTIC_REPOSITORY="$work/repo" RESTIC_CACHE_DIR="$work/cache"; r() { sudo -E restic -q "$@"; }
sudo -E restic version; r init
r backup --tag before "$work/paperless" || echo "INFO  while it runs: exit $?"
start=$SECONDS; docker compose stop -t 60 app db redis samba 2>/dev/null; mid=$SECONDS; r backup --tag cold "$work/paperless"; done=$SECONDS; docker compose up -d --wait --wait-timeout 300 2>&1 | tail -1
echo "INFO  stop $((mid-start)) s, copy $((done-mid)) s, start $((SECONDS-done)) s"; count="$(documents)"
sudo -E restic snapshots --json | jq -c '[.[]|{id:.short_id,tags,paths}]'
smb only-for-this-test 'put scan.png other.png'; until_documents $((count+1)); docker compose down -t 60 2>/dev/null
sudo mv paperless lost; r restore latest --tag cold --target "$work/back"; sudo mv "$work/back$work/paperless" paperless
docker compose up -d --wait --wait-timeout 300 2>&1 | tail -1; [ "$(documents)" = "$count" ]; ok 'the restore has the documents of that moment'
id="$(api documents/ | jq '.results[0].id')"; curl -fsS -u owner:only-for-this-test "http://127.0.0.1:8000/api/documents/$id/download/?original=true" | cmp - scan.pdf 2>/dev/null && ok 'a restored document is the same file' || echo 'INFO  first document is another file'
RESTIC_REPOSITORY="$work/second" r init --from-repo "$work/repo" --from-password-command 'echo only-for-this-test' --copy-chunker-params 2>/dev/null && RESTIC_REPOSITORY="$work/second" r copy --from-repo "$work/repo" --from-password-command 'echo only-for-this-test' && RESTIC_REPOSITORY="$work/second" sudo -E restic snapshots --json | jq -c '[.[].tags]'
echo 'INFO  without the internet'; docker network disconnect p10_default "$(docker compose ps -q app)" 2>/dev/null || true
docker compose down 2>/dev/null; sudo iptables -I DOCKER-USER -s 172.16.0.0/12 ! -d 172.16.0.0/12 -j DROP; start=$SECONDS
docker compose up -d --wait --wait-timeout 420 2>&1 | tail -1 && ok "it starts without the internet in $((SECONDS-start)) s" || echo 'INFO  it does not start without the internet'
docker compose exec -T app tesseract --list-langs | tr '\n' ' '; sudo iptables -D DOCKER-USER 1
