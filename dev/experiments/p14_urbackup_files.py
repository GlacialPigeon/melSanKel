"""See p14_urbackup_files.sh. Runs as root, like the commands do."""
import contextlib
import io
import os
import re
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


def sh(*args, check=True):
    result = subprocess.run([str(arg) for arg in args], capture_output=True, text=True)
    if check and result.returncode:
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
config['extras'] = {'services': 'urbackup', 'urbackup_place': '/mnt/backup'}
os.environ['MLSK_CONFIG'] = '/root/.config/melsankel/config.toml'
setup_config.save(Path(os.environ['MLSK_CONFIG']), {**config, 'notifications': {'channel': 'ntfy'}, 'images': {'mode': 'verified'}})
import catalogue
catalogue.render(STACKS)
import cli.base as base
import cli.computer as command
import cli.kuma as kuma
import cli.services as services
import watch
base.apply_runtime()
kuma.monitor, running = (lambda *_: None), services.is_running
services.is_running = lambda slug: slug == 'urbackup' and running(slug)
module = command._module()
started = time.monotonic()
services.start('urbackup', show_address=False)
print(f'OK    ready after {time.monotonic() - started:.0f} s')
env = catalogue.read_env(STACKS / 'urbackup/.env')
import urbackup_api
assert not urbackup_api.UrBackup(env['HOST_PORT'], 'x', 'x').call('login').get('success'), 'open without a password'
api = module.api(STACKS).login()
found = api.call('settings', sa='general')['settings']
print('INFO  settings:', {key: found.get(key) for key in ('internet_server', 'internet_server_port', 'internet_image_backups', 'default_dirs', 'exclude_files', 'allow_pause', 'global_soft_fs_quota')})
window = found['cleanup_window']
assert (window['value'] if isinstance(window, dict) else window) == '1-7/3-7', window
screen = io.StringIO()
with contextlib.redirect_stdout(screen):
    command.add('Reception PC')
print(screen.getvalue())
link = re.search(r'https://\S+', screen.getvalue())[0]
assert len(link) < 200
with urllib.request.urlopen(link.replace('https://' + env['APP_DOMAIN'], f"http://127.0.0.1:{env['HOST_PORT']}"), timeout=60) as answer:
    assert answer.read(2) == b'MZ'
for _ in range(40):  # only for this test: the program for Linux arrives a little later than the one for Windows
    with urllib.request.urlopen(link.replace('https://' + env['APP_DOMAIN'], f"http://127.0.0.1:{env['HOST_PORT']}").replace('os=windows', 'os=linux'), timeout=60) as answer:
        program = answer.read()
    if len(program) > 5000:
        break
    time.sleep(5)
Path('/tmp/client.sh').write_bytes(program)
module.api(STACKS).change_computer(1, default_dirs='/documents')  # the test computer is not a Windows one
documents = Path('/tmp/pc')
documents.mkdir(exist_ok=True)
(documents / 'one.txt').write_text('first')
sh('docker', 'run', '-d', '--name', 'pc', '--add-host', f"{env['APP_DOMAIN']}:{address}", '-v', '/tmp/client.sh:/client.sh:ro', '-v', f'{documents}:/documents', 'debian:13', 'bash', '-c',
   'apt-get update -qq && apt-get install -yqq procps >/dev/null; TF=1 bash /client.sh -- silent; urbackupclientctl wait-for-backend; sleep 9999')


def backed_up(after=0):
    begin, last = time.monotonic(), None
    for _ in range(100):
        item = module.api(STACKS).computers()[0]
        state = (item['online'], item['status'], [process.get('action') for process in item['processes']], item['ip'])
        if state != last:
            print(f'INFO  {time.monotonic() - begin:.0f} s:', state, flush=True)
            last = state
        if item['lastbackup'] > after:
            return item['lastbackup']
        time.sleep(4)
    print(sh('docker', 'exec', 'pc', 'tail', '-40', '/var/log/urbackupclient.log', check=False), sh('docker', 'exec', 'pc', 'cat', '/usr/local/var/urbackup/data/settings.cfg', check=False))
    raise RuntimeError('no backup')


WITH_CLIENT = os.uname().machine == 'x86_64'  # the test program for ARM64 does not read /etc/hosts; P13 has a client on both
first = backed_up() if WITH_CLIENT else 0
command.show()
place = Path('/mnt/backup/melsankel-computers')
if WITH_CLIENT:
    print('OK    backed up to the disk:', sorted(str(path.relative_to(place)) for path in place.glob('*/*/documents/one.txt')), 'owner', place.stat().st_uid)
print('INFO  messages now:', [(item.key, item.state) for item in module.watch(STACKS, time.time(), watch.Reading)], '| in four days:', module.watch(STACKS, time.time() + 4 * 86400, watch.Reading)[0].text)
base.compose('urbackup', 'down')
sh('umount', '/mnt/backup')
try:
    services.start('urbackup', show_address=False)
    raise SystemExit('it must not start without its disk')
except RuntimeError as error:
    print('OK    without the disk:', error)
result = subprocess.run(['docker', 'compose', 'up', '-d'], cwd=STACKS / 'urbackup', capture_output=True, text=True)
assert result.returncode and not list(Path('/mnt/backup').iterdir()), result.stderr
sh('docker', 'compose', '-f', STACKS / 'urbackup/compose.yaml', 'down')
sh('mount', '-o', 'loop', '/tmp/disk.img', '/mnt/backup')
services.start('urbackup', show_address=False)
assert [item['name'] for item in module.api(STACKS).computers()] == ['Reception PC']
if not WITH_CLIENT:
    print('OK    the list is still there after the disk came back')
    raise SystemExit(0)
(documents / 'two.txt').write_text('second')
begin = time.monotonic()
while not module.api(STACKS).computers()[0].get('online') and time.monotonic() - begin < 700:
    time.sleep(5)
print(f'INFO  the computer is back after {time.monotonic() - begin:.0f} s')
print('INFO  second backup:', module.api(STACKS).login().call('start_backup', start_client=1, start_type='incr_file'))
backed_up(first)
print('OK    after a restart the same computer is backed up again:', sorted(path.name for path in place.glob('*/current/documents/*')))
import builtins
builtins.input = lambda _prompt='': '1'
command.remove('Reception PC')
base.compose('urbackup', 'restart')
time.sleep(45)
item = module.api(STACKS).computers()[0]
print('INFO  removed and kept:', item['name'], 'online', item['online'], '| on the disk:', bool(list(place.glob('*/*/documents/one.txt'))))
command.show()
assert not item['online'] and list(place.glob('*/*/documents/one.txt'))

# Removed with its backups, and added again on the same day: UrBackup still has the name (132).
builtins.input = lambda _prompt='': '2'
command.remove('Reception PC')
server = module.api(STACKS)
assert server.computers() == [] and [item['name'] for item in server.leaving()] == ['Reception PC'] and server.add('Reception PC') is None
builtins.input = lambda _prompt='': '1'
command.add('Reception PC')
server = module.api(STACKS)
assert [item['name'] for item in server.computers()] == ['Reception PC'] and server.leaving() == []
print('OK    a computer that waited to be deleted is back')
