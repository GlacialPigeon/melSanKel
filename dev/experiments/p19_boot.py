"""See p19_boot.sh. Runs as root, like the boot step does."""
import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT / 'dev/tests')]
STACKS, ADDRESS = Path('/opt/stacks'), '10.99.0.1'
NEED_IT, KUMA, OTHER = ('pihole', 'nginx-proxy-manager'), 'uptime-kuma', 'mailpit'
ALL = (*NEED_IT, KUMA, OTHER)
os.environ['NO_COLOR'] = '1'


def sh(*args):
    result = subprocess.run([str(arg) for arg in args], capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(f'{args}: {result.stdout[-1500:]}{result.stderr[-1500:]}')
    return result.stdout


def ok(text):
    print('OK    ' + text, flush=True)


import setup_config
from _sample_config import sample_config
config = sample_config(ip=ADDRESS)
config['system'].update(architecture=os.uname().machine, uid=1001, gid=1001)
os.environ['MLSK_CONFIG'] = '/root/.config/melsankel/config.toml'
setup_config.save(Path(os.environ['MLSK_CONFIG']), {**config, 'notifications': {'channel': 'ntfy'}, 'images': {'mode': 'verified'}})
import catalogue
catalogue.render(STACKS)
import cli.base as base
import boot
base.apply_runtime()
listed = STACKS / '_lab/apps.json'
listed.write_text(json.dumps([entry for entry in json.loads(listed.read_text()) if entry['slug'] in ALL]))


class Server(boot.SystemHost):
    sent = []

    def uptime(self):
        return 60

    def notify(self, level, title, body, command=None, only=None):
        self.sent.append((level, title, body))
        print('\n'.join(['MESSAGE', title, body, '']), flush=True)
        return {'ntfy': 'SENT'}


host = Server(STACKS)
assert host.order() == ['pihole', 'nginx-proxy-manager', 'mailpit', 'uptime-kuma'], host.order()
for slug in host.order():
    sh(*host._argv(slug, host._entry[slug]), 'up', '-d')


def running():
    return {slug for slug in ALL if host.running(slug)}


def address(there):
    sh('ip', 'addr', 'add' if there else 'del', ADDRESS + '/24', 'dev', 'mlsk0')


def start_of_the_server():
    """Without its address. Docker starts the containers itself, as after a power cut."""
    address(False)
    sh('systemctl', 'restart', 'docker')
    time.sleep(20)


assert running() == set(ALL)
ok('all of them run')

start_of_the_server()
address(True)
time.sleep(30)
assert running() == {KUMA, OTHER}, running()
ok('without melSanKel: the address is back for 30 seconds, and Docker does not start Pi-hole and the proxy again')

start_of_the_server()
seen = []
threading.Timer(25, lambda: seen.append(running())).start()
threading.Timer(70, address, [True]).start()
level, title, body, _ = boot.run(host)
assert seen == [{OTHER}], f'Uptime Kuma stands still while it waits: {seen}'
assert running() == set(ALL) and not (STACKS / boot.STATE).exists()
assert (level, title) == ('info', 'The server started again') and body.endswith('It waited 1 minute for the router. All 4 services run again.'), body
ok('the boot step waits for the address and starts everything, one message')

start_of_the_server()
boot.wait_for_address.__defaults__ = (10, 3)
level, title, body, _ = boot.run(host)
assert title == 'The server started again, but the network is not ready' and running() == {OTHER}, (title, running())
assert boot.remembered(STACKS) == (sorted([*NEED_IT, KUMA]), True), boot.remembered(STACKS)
assert boot.again(host) is None and running() == {OTHER}
address(True)
assert boot.again(host)[1:3] == ('All 4 services run again', 'The network is back.') and running() == set(ALL)
ok('a router that needs longer: the checks of the server start everything later')

sh(*host._argv('pihole', host._entry['pihole']), 'stop')
with socket.create_server((ADDRESS, 53)):
    level, title, body, _ = boot.run(host)
    assert 'Pi-hole did not start: port 53 is already in use.\nmelSanKel tries again every 5 minutes.' in body, body
    assert boot.again(host) is None
assert boot.again(host)[1:3] == ('All 4 services run again', 'Pi-hole has started.') and running() == set(ALL)
ok('a port that somebody else has: the message names it, and the service starts when it is free')
print('INFO  the log\n' + (STACKS / '_lab/operations.log').read_text())
