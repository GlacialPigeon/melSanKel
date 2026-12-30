"""See p12_nextcloud.sh. Runs as root, like the commands do."""
import base64
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT / 'dev/tests')]
STACKS = Path('/opt/stacks')
os.environ['NO_COLOR'] = '1'


def sh(*args):
    result = subprocess.run([str(arg) for arg in args], capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(f'{args}: {result.stdout[-1500:]}{result.stderr[-1500:]}')
    return result.stdout


import core_images
import nextcloud_upgrade as steps
import pin_images
old, entries = 34, core_images.load()
older = pin_images.resolve('nextcloud/app', 'nextcloud', str(old))
entries = [{**item, 'tag': older['tag'], 'digest': older['digest']} if item['repository'] == 'nextcloud' else item for item in entries]
core_images.load = lambda path=None: entries
import setup_config
from _sample_config import sample_config
config = sample_config()
config['system'].update(architecture=os.uname().machine)
config['extras'] = {'services': 'nextcloud'}
os.environ['MLSK_CONFIG'] = '/root/.config/melsankel/config.toml'
os.environ['MLSK_DOCKER_CIDR'] = json.loads(sh('docker', 'network', 'inspect', 'mlsk_lab'))[0]['IPAM']['Config'][0]['Subnet']
setup_config.save(Path(os.environ['MLSK_CONFIG']), {**config, 'notifications': {'channel': 'ntfy'}, 'images': {'mode': 'verified'}})
import catalogue
catalogue.render(STACKS)
import people
people.save(STACKS, {'groups': {'Računovodstvo': {}, 'admin': {}}, 'people': [{'name': 'Ana', 'email': 'ana@example.com', 'roles': ['owner'], 'groups': ['Računovodstvo']}]})
import cli.base as base
import cli.kuma as kuma
import cli.nextcloud as command
import cli.services as services
base.apply_runtime()
kuma.monitor, running = (lambda *_: None), services.is_running
services.is_running = lambda slug: slug == 'nextcloud' and running(slug)
module = command._module()
started = time.monotonic()
services.start('nextcloud', show_address=False)
print(f'OK    Nextcloud {command._version()[0]} is ready after {time.monotonic() - started:.0f} s')
env = catalogue.read_env(STACKS / 'nextcloud/.env')
os.environ['OC_PASS'] = PASSWORD = 'Only-for-this-test-81'


def request(path, user, password, method='GET', data=None):
    address = json.loads(sh('docker', 'inspect', 'mlsk-nextcloud'))[0]['NetworkSettings']['Networks']['mlsk_lab']['IPAddress']
    call = urllib.request.Request(f'http://{address}{urllib.parse.quote(path)}', data=data, method=method, headers={
        'Host': 'nextcloud.' + catalogue.DOMAIN, 'X-Forwarded-Proto': 'https', 'OCS-APIRequest': 'true',
        'Authorization': 'Basic ' + base64.b64encode(f'{user}:{password}'.encode()).decode()})
    try:
        with urllib.request.urlopen(call, timeout=60) as answer:
            return answer.status, answer.read()
    except urllib.error.HTTPError as error:
        return error.code, b''


def files(user, name, method='GET', data=None, password=PASSWORD):
    return request(f'/remote.php/dav/files/{user}/{name}', user, password, method, data)


print('INFO  folders:', [(item.get('mount_point') or item.get('mountPoint'), item.get('groups')) for item in module._json('groupfolders:list')])
print('INFO  shown to the person:', module.installed_note(STACKS))
for user, groups in (('ana', ('everybody', 'Računovodstvo')), ('bor', ('everybody', 'admin (group)'))):
    sh('docker', 'exec', '-e', 'OC_PASS', '-u', '33', 'mlsk-nextcloud', 'php', 'occ', 'user:add', '--password-from-env', '--email', f'{user}@example.com', *(part for group in groups for part in ('--group', group)), user)
assert files('ana', 'Računovodstvo/račun.txt', 'PUT', b'first')[0] == 201 and files('ana', 'Company/all.txt', 'PUT', b'for all')[0] == 201
assert files('bor', 'Računovodstvo/račun.txt')[0] == 404 and files('bor', 'Company/all.txt')[1] == b'for all'
assert files('ana', 'Management', 'PROPFIND')[0] == 404 and files(env['NEXTCLOUD_ADMIN_USER'], 'Management', 'PROPFIND', password=env['NEXTCLOUD_ADMIN_PASSWORD'])[0] == 207
assert b'bor' not in module.occ('group:list').split('- admin (group)')[0].split('- admin:')[1].split('- ')[0].encode()
added = {name for name, _ in module.APPS}
assert added <= set(module._json('app:list', '--enabled')['enabled']), module._json('app:list')
print('OK    with', ', '.join(sorted(added)))
print('OK    Company for everybody, Management only for owners, the folder of a group only for the group; a group called admin manages nothing')
module.people_changed(STACKS)
assert len(module._json('groupfolders:list')) == 4
assert files('ana', 'private.bin', 'PUT', os.urandom(30_000_000))[0] == 201
private = files('ana', 'private.bin')[1]
before = files('ana', 'Računovodstvo/račun.txt', 'PUT', b'second')[0]
print('INFO  addresses:', [module.occ('config:system:get', name, allow='').strip() for name in ('overwrite.cli.url', 'overwriteprotocol', 'mail_from_address', 'mail_domain')], request('/login', 'x', 'x')[0])
for _ in range(40):  # every five minutes, in the container of its own
    ran = module.occ('config:app:get', 'core', 'lastcron', allow='').strip() if 'lastcron' in module.occ('config:list', 'core') else ''
    if ran:
        break
    time.sleep(10)
print('INFO  background jobs:', module.occ('config:app:get', 'core', 'backgroundjobs_mode').strip(), '| ran by themselves:', bool(ran))
assert ran
print(sh('docker', 'stats', '--no-stream', '--format', 'INFO  memory {{.Name}} {{.MemUsage}}').strip())
print('INFO  image:', sh('docker', 'image', 'ls', '--format', '{{.Repository}}:{{.Tag}} {{.Size}}', 'nextcloud').split())


class Broken(command.Host):
    def works(self, major):
        return super().works(major) or 'a made up reason'


image = steps.next_version(old)
wanted = steps.reference(image, old + 1, 'verified')
print('INFO  next version:', image['tag'], '| after the newest:', steps.next_version(90))
sh('docker', 'pull', '-q', wanted)
print('INFO  copied aside, MB:', steps.size_aside(STACKS / 'nextcloud') // 10 ** 6)
identity = (STACKS / 'nextcloud').stat().st_ino
for host, version in ((Broken(), old), (command.Host(), old + 1)):
    begin = time.monotonic()
    try:
        steps.run(STACKS, wanted, old + 1, host)
    except steps.Failed as error:
        print('INFO  failed on purpose:', error)
        assert version == old
    assert command._version()[0] == version, command._version()
    assert files('ana', 'Računovodstvo/račun.txt')[1] == b'second' and files('ana', 'private.bin')[1] == private and files('bor', 'Računovodstvo/račun.txt')[0] == 404
    assert files('ana', f'Company/after{version}.txt', 'PUT', b'new')[0] == 201 and not (STACKS / '_lab/nextcloud-before-upgrade').exists()
    assert (STACKS / 'nextcloud').stat().st_ino == identity
    print('INFO  apps that are on:', sorted(added & set(module._json('app:list', '--enabled')['enabled'])))
    assert added <= set(module._json('app:list', '--enabled')['enabled'])
    print(f'OK    {"back on" if version == old else "upgraded to"} {version}, files and rights are the same, {time.monotonic() - begin:.0f} s')
text = (STACKS / 'nextcloud/compose.yaml').read_text()
print('INFO  Compose:', [line.strip() for line in text.splitlines() if 'image: nextcloud' in line or 'wud.tag.include' in line])
services.start('nextcloud', show_address=False)

import backup_changes as changes
Path('/var/backups-test').mkdir()
changes.ensure_password(STACKS / '_lab')
place = changes.Store('local', '/var/backups-test/restic', STACKS / '_lab')
place.prepare()
place.copy('nextcloud', '20270101T010000Z', unfinished=True)
base.compose('nextcloud', 'stop')
place.copy('nextcloud', '20270101T010000Z')
base.compose('nextcloud', 'start')
time.sleep(15)
assert files('ana', 'Računovodstvo/račun.txt', 'PUT', b'third')[0] in (201, 204)
base.compose('nextcloud', 'down')
place.fetch(place.copies('nextcloud')[0]['id'], STACKS / '_lab/staging/nextcloud')
changes.put(STACKS / '_lab/staging/nextcloud', STACKS / 'nextcloud')
services.start('nextcloud', show_address=False)
assert files('ana', 'Računovodstvo/račun.txt')[1] == b'second' and files('ana', 'private.bin')[1] == private
print('OK    restored from the backup: the files of that moment, people and rights')

# How long a stop takes: every backup waits for it.
seconds = {}
for part in ('-cron', '', '-redis', '-db'):
    begin = time.monotonic()
    sh('docker', 'stop', '--time', '60', 'mlsk-nextcloud' + part)
    seconds['nextcloud' + part] = round(time.monotonic() - begin, 1)
print('INFO  a stop takes', seconds)
assert max(seconds.values()) < 20, 'a backup should not wait for Nextcloud'
