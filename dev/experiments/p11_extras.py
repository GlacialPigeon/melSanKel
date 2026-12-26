"""See p11_extras.sh. Runs as root, like the commands do."""
import base64
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT / 'dev/tests')]
STACKS = Path('/opt/stacks')
os.environ['NO_COLOR'] = '1'


def sh(*args, **options):
    result = subprocess.run([str(arg) for arg in args], capture_output=True, text=True, **options)
    if result.returncode:
        raise RuntimeError(f'{args}: {result.stdout[-1500:]}{result.stderr[-1500:]}')
    return result.stdout


with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
    probe.connect(('9.9.9.9', 53))
    address = probe.getsockname()[0]
import setup_config
from _sample_config import sample_config
config = sample_config()
config['network']['host_ip'] = address
config['system'].update(architecture=os.uname().machine, uid=1001, gid=1001)
config['extras'] = {'services': 'paperless,scanner', 'paperless_languages': 'slv,hrv,eng'}
file = Path('/root/.config/melsankel/config.toml')
os.environ['MLSK_CONFIG'] = str(file)
setup_config.save(file, {**config, 'notifications': {'channel': 'ntfy'}, 'images': {'mode': 'verified'}})
import catalogue
catalogue.render(STACKS)
import people
people.save(STACKS, {'groups': {'Računovodstvo': {}}, 'people': [{'name': 'Ana', 'email': 'ana@example.com', 'roles': ['owner'], 'groups': ['Računovodstvo']}]})
import cli.base as base
import cli.kuma as kuma
import cli.services as services
base.apply_runtime() if hasattr(base, 'apply_runtime') else None
kuma.monitor = lambda *_: None
services.is_running = lambda *_: False
for name in ('paperless', 'scanner'):
    started = time.monotonic()
    services.start(name, show_address=False)
    print(f'OK    {name} is healthy after {time.monotonic() - started:.0f} s')
env = catalogue.read_env(STACKS / 'paperless/.env')
inside = json.loads(sh('docker', 'inspect', 'mlsk-paperless'))[0]['NetworkSettings']['Networks']['mlsk_lab']['IPAddress']
login = 'Basic ' + base64.b64encode(f"{env['PAPERLESS_ADMIN_USER']}:{env['PAPERLESS_ADMIN_PASSWORD']}".encode()).decode()


def api(path):
    request = urllib.request.Request(f'http://{inside}:8000/api/{path}', headers={'Authorization': login, 'Accept': 'application/json', 'Host': 'paperless.' + catalogue.DOMAIN})
    return json.loads(urllib.request.urlopen(request, timeout=30).read())


def documents(count):
    for _ in range(90):
        found = api('documents/?fields=title,content,tags')
        if found['count'] >= count:
            return found['results']
        time.sleep(2)
    raise RuntimeError(f'only {found["count"]} documents')


os.chdir('/tmp')
sh('convert', '-size', '1240x1754', 'xc:white', '-font', 'DejaVu-Sans', '-pointsize', '44', '-fill', 'black', '-annotate', '+100+300', 'Račun za električno energijo\nŽiga Čuček', 'scan.pdf')
password = catalogue.read_env(STACKS / 'scanner/.env')['SCANNER_PASSWORD']
Path('login').write_text(f'username = scanner\npassword = {password}\n')
sh('smbclient', f'//{address}/scanner', '-A', 'login', '-c', 'cd Računovodstvo; put scan.pdf first.pdf', env={**os.environ, 'LC_ALL': 'C.UTF-8'})
found = documents(1)
print('OK    a scan of a group:', found[0]['content'].replace('\n', ' / '), '| tag:', [tag['name'] for tag in api('tags/')['results']])
assert 'električno' in found[0]['content'] and api('tags/')['results'][0]['name'] == 'Računovodstvo'
assert not list((STACKS / 'paperless/consume').rglob('*.pdf'))

import backup_changes as changes
copies = Path('/var/backups-test')
copies.mkdir()
changes.ensure_password(STACKS / '_lab')
place = changes.Store('local', str(copies / 'restic'), STACKS / '_lab')
place.prepare()
started = time.monotonic()
place.copy('paperless', '20270101T010000Z', unfinished=True)
print(f'OK    copied while it runs, {time.monotonic() - started:.1f} s')
started = time.monotonic()
for name in ('scanner', 'paperless'):
    base.compose(name, 'stop')
place.copy('paperless', '20270101T010000Z')
print(f'OK    stopped and copied again, {time.monotonic() - started:.1f} s')
for name in ('paperless', 'scanner'):
    services.start(name, show_address=False)
sh('smbclient', f'//{address}/scanner', '-A', 'login', '-c', 'put scan.pdf second.pdf')
documents(1)
time.sleep(20)
base.compose('scanner', 'stop')
base.compose('paperless', 'down')
copy = place.copies('paperless')[0]
place.fetch(copy['id'], STACKS / '_lab/staging/paperless')
owner = (STACKS / 'paperless').stat()
changes.put(STACKS / '_lab/staging/paperless', STACKS / 'paperless')
assert ((STACKS / 'paperless').stat().st_uid, (STACKS / 'paperless').stat().st_mode) == (owner.st_uid, owner.st_mode)
services.start('paperless', show_address=False)
inside = json.loads(sh('docker', 'inspect', 'mlsk-paperless'))[0]['NetworkSettings']['Networks']['mlsk_lab']['IPAddress']
assert [item['title'] for item in documents(1)] == ['first']
print('OK    after the restore: the documents of that moment, the login and the languages still work')
print('INFO  weekly check:', place.check(), '| size of the store:', sh('du', '-sh', copies).split()[0])
