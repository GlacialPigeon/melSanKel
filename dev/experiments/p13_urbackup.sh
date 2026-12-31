#!/usr/bin/env bash
# P13: UrBackup: the image, the password before the first start, the settings, a program for a new computer without a sign-in, a real client.
set -Eeuo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"
PYTHONPATH="$root/src" python3 -c "
import json, pin_images
print('PIN  ', json.dumps(pin_images.resolve('urbackup/app','uroni/urbackup-server','latest')))"
work="$(mktemp -d)"; cd "$work"; mkdir db backups
trap 'code=$?; [ $code = 0 ] || { docker logs --tail 40 ub; docker exec ub tail -30 /var/log/urbackup.log; docker logs --tail 30 pc; } 2>&1; exit $code' EXIT
image=uroni/urbackup-server:latest
docker pull -q $image; docker image ls --format 'INFO  image {{.Repository}} {{.Size}}' uroni/urbackup-server
docker image inspect $image -f 'INFO  health {{json .Config.Healthcheck}} user {{.Config.User}} volumes {{json .Config.Volumes}}'
run=(-e PUID=1001 -e PGID=1001 -v "$work/db:/var/urbackup" -v "$work/backups:/backups")
echo "== password before the start"; time docker run --rm "${run[@]}" $image reset-admin-pw -p only-for-this-test 2>&1 | tail -8 || echo "INFO  exit $?"
docker network create lab >/dev/null
docker run -d --name mailpit --network lab -p 127.0.0.1:18025:8025 axllent/mailpit:latest >/dev/null
docker run -d --name ub --network lab --network-alias urbackup.example.com "${run[@]}" -p 127.0.0.1:55414:55414 $image run --internet-only >/dev/null
ls -la db backups; docker exec ub bash -c 'which curl wget nc python3; ps aux 2>/dev/null | head' || true
PYTHONPATH="$root/src" python3 - <<'PY'
import json, subprocess, time, urllib.request
from pathlib import Path
from urbackup_api import UrBackup
def until(what, seconds=240, every=3):
    begin = time.monotonic()
    while time.monotonic() - begin < seconds:
        try:
            found = what()
            if found: return found, time.monotonic() - begin
        except RuntimeError as error: last = error
        time.sleep(every)
    raise SystemExit('not in time')
ub, took = until(lambda: UrBackup(55414, 'admin', 'only-for-this-test').login()); print(f'OK    signed in after {took:.0f} s')
print('INFO  without a sign-in:', UrBackup(55414, 'admin', 'x').call('login'))
status = ub.call('status'); print('INFO  status:', json.dumps(status)[:900])
found = ub.call('settings', sa='general')['settings']
print('INFO  settings:', json.dumps({k: v for k, v in found.items()})[:6500])
ub.change_settings(internet_server='urbackup.example.com', internet_image_backups=True, internet_full_file_backups=True, global_soft_fs_quota='90%')
after = ub.call('settings', sa='general')['settings']
print('INFO  changed:', {k: after.get(k) for k in ('internet_server', 'internet_image_backups', 'internet_full_file_backups', 'global_soft_fs_quota', 'backupfolder', 'internet_mode_enabled')})
mailpit = lambda path: json.loads(urllib.request.urlopen('http://127.0.0.1:18025/api/v1/' + path, timeout=10).read())
ub.change_mail(mail_servername='mailpit', mail_serverport=1025, mail_username='', mail_password='', mail_from='server@example.com', mail_ssl_only=False, mail_check_certificate=False, mail_admin_addrs='admin@example.com')
print('INFO  mail:', json.dumps(ub.call('settings', sa='mail')['settings']))
sent = ub.call('settings', sa='mail_save', testmailaddr='admin@example.com', mail_servername='mailpit', mail_serverport=1025, mail_username='', mail_password='', mail_from='server@example.com', mail_ssl_only='false', mail_check_certificate='false', mail_admin_addrs='admin@example.com')
print('INFO  test mail:', json.dumps({k: v for k, v in sent.items() if k != 'navitems'})[:400])
until(lambda: mailpit('messages')['total'], seconds=60); first = mailpit('messages')['messages'][0]; print('OK    UrBackup sends its mail to Mailpit:', first['Subject'], '|', json.dumps({k: first.get(k) for k in ('From', 'To', 'Bcc')}))
assert 'admin@example.com' in json.dumps(first)  # without a To, so it stands under Bcc
number, key = ub.add('Reception'); print('INFO  new:', number, len(key), '| again:', ub.add('Reception'), '| list:', json.dumps(ub.computers())[:700])
def program(os_name):
    try:
        with urllib.request.urlopen(f'http://127.0.0.1:55414/x?a=download_client&clientid={number}&authkey={key}&os={os_name}', timeout=60) as answer:
            data = answer.read(); print('INFO  ', os_name, answer.headers.get('Content-Disposition'), len(data), data[:60] if len(data) < 300 else ''); return data if len(data) > 5000 else None
    except OSError as error: print('INFO  ', os_name, error)
_, took = until(lambda: program('windows'), every=10); print(f'OK    the program for Windows is ready after {took:.0f} s, starts with', program('windows')[:2])
Path('client.sh').write_bytes(program('linux'))
Path('pc').mkdir(); [Path(f'pc/{n}.txt').write_text(f'document {n}') for n in range(50)]
PY
docker run -d --name pc --network lab -v "$PWD/client.sh:/client.sh:ro" -v "$PWD/pc:/documents" debian:13 bash -c 'apt-get update -qq && apt-get install -yqq procps sqlite3 >/dev/null; TF=1 bash /client.sh -- silent; urbackupclientctl wait-for-backend; urbackupclientctl add-backupdir -d /documents; urbackupclientctl status; sleep 9999' >/dev/null
PYTHONPATH="$root/src" python3 - <<'PY'
import json, time
from urbackup_api import UrBackup
ub = UrBackup(55414, 'admin', 'only-for-this-test'); begin = time.monotonic(); online = False
while time.monotonic() - begin < 420:
    pc = ub.computers()[0]
    if pc['online'] and not online: online = True; print(f'OK    the computer is there after {time.monotonic()-begin:.0f} s', json.dumps(pc)[:800])
    if online and pc['lastbackup']: break
    time.sleep(5)
print(f'INFO  after {time.monotonic()-begin:.0f} s:', json.dumps(ub.computers())[:900])
assert ub.computers()[0]['lastbackup']
print('OK    backed up by itself')
ub.change_computer(ub.computers()[0]['id'], internet_authkey='another-key-for-the-test')
PY
find backups -maxdepth 3 | head -20; du -sh db backups
docker restart ub >/dev/null; sleep 40
PYTHONPATH="$root/src" python3 - <<'PY'
from urbackup_api import UrBackup
ub = UrBackup(55414, 'admin', 'only-for-this-test'); pc = ub.computers()[0]; print('INFO  with another key:', pc['online'], pc['lastbackup'])
ub.remove(pc['id']); print('INFO  removed:', ub.computers(), ub.call('status')['status'][0].get('delete_pending'))
PY
docker stats --no-stream --format 'INFO  memory {{.Name}} {{.MemUsage}}' ub
echo "== cleaning"; docker exec ub urbackupsrv remove-unknown 2>&1 | tail -4; docker stop ub >/dev/null
docker run --rm "${run[@]}" $image cleanup -a 0% 2>&1 | tail -6; find backups -maxdepth 2
