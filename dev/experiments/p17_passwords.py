"""See p17_passwords.sh. Runs as root."""
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT / 'dev/tests')]
STACKS = Path('/opt/stacks')
os.environ.update(NO_COLOR='1', COLUMNS='100')
found = json.loads(subprocess.run(['docker', 'network', 'inspect', 'mlsk_lab'], capture_output=True, text=True, check=True).stdout)
os.environ['MLSK_DOCKER_CIDR'] = found[0]['IPAM']['Config'][0]['Subnet']
import beszel_api
import bot_device
import catalogue
import cli.base as base
import cli.kuma as kuma
import cli.password as command
import cli.proxy as proxy
import cli.services as services
import notifications
import setup_config
import vault_sync
import wud_api
from _sample_config import sample_config
from urbackup_api import UrBackup

with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
    probe.connect(('9.9.9.9', 53))
    here = probe.getsockname()[0]
config = sample_config()
config['network']['host_ip'] = here
config['system'].update(architecture=os.uname().machine, uid=1001, gid=1001)
config['extras'] = {'services': 'urbackup', 'urbackup_place': 'server'}
setup_config.save(Path(os.environ['MLSK_CONFIG']), {**config, 'notifications': {'channel': 'ntfy'}, 'images': {'mode': 'verified'}})
catalogue.render(STACKS)
base.apply_runtime()
NAMES = ('pihole', 'beszel', 'uptime-kuma', 'urbackup', 'nginx-proxy-manager', 'wud')
with patch.object(kuma, 'monitor', lambda *_: None), patch.object(proxy, 'proxy_sync', lambda *_, **__: None, create=True):
    running, services.is_running = services.is_running, lambda *_: False
    for name in NAMES:
        started = time.monotonic()
        services.start(name, show_address=False)
        print(f'OK    {name} is healthy after {time.monotonic() - started:.0f} s', flush=True)
    services.is_running = running
    kuma.kuma_setup()


def address(name, port):
    return notifications.container_address('mlsk-' + name, port)


def env(slug):
    return catalogue.read_env(STACKS / slug / '.env')


def npm(password):
    client = proxy.Npm()
    client.login['secret'] = password
    return client.request('/tokens', client.login)['token']


def superuser(password):
    return beszel_api.request(address('beszel', 8090), 'POST', '/api/collections/_superusers/auth-with-password', {'identity': env('beszel')['USER_EMAIL'], 'password': password})


def kuma_login(password):
    assert kuma.kuma_login_state({'AUTOKUMA__KUMA__USERNAME': env('autokuma')['AUTOKUMA__KUMA__USERNAME'], 'AUTOKUMA__KUMA__PASSWORD': password}) == 'ok'


WAYS = {
    'pihole': ('pihole', 'FTLCONF_webserver_api_password', lambda password: bot_device.pihole_blocking(address('pihole', 80), password)),
    'beszel': ('beszel', 'USER_PASSWORD', lambda password: beszel_api.login(address('beszel', 8090), env('beszel')['USER_EMAIL'], password)),
    'uptime-kuma': ('autokuma', 'AUTOKUMA__KUMA__PASSWORD', kuma_login),
    'urbackup': ('urbackup', 'URBACKUP_PASSWORD', lambda password: UrBackup(env('urbackup')['HOST_PORT'], env('urbackup')['URBACKUP_USER'], password).login()),
    'nginx-proxy-manager': ('nginx-proxy-manager', 'INITIAL_ADMIN_PASSWORD', npm),
    'wud': ('wud', 'WUD_AUTH_ADMIN_PASSWORD', lambda password: wud_api.fetch(address('wud', wud_api.PORT), env('wud')['WUD_AUTH_ADMIN_USER'], password)),
}


def works(way, password):
    try:
        way(password)
        return True
    except (RuntimeError, AssertionError, OSError, urllib.error.URLError) as error:
        print('      refused:', str(error)[:100], flush=True)
        return False


first_superuser = works(superuser, env('beszel')['USER_PASSWORD'])
print('INFO  Beszel has an administrator of the database with the same login:', first_superuser)
token = npm(env('nginx-proxy-manager')['INITIAL_ADMIN_PASSWORD'])
offered = command.offered()
assert [module.ID for module in offered] == list(NAMES), offered
wrong = []
for module in offered:
    slug, key, way = WAYS[module.ID]
    old = env(slug)[key]
    assert works(way, old), module.ID
    started = time.monotonic()
    try:
        done = command.change([module])
        new = env(slug)[key]
        assert done and new != old and len(new) == 24, 'it was not changed'
        assert works(way, new), 'the new password does not work'
        assert not works(way, old), 'the old password still works'
        assert vault_sync.new_password(STACKS, module.ID).exists(), 'Vaultwarden would not get it'
        assert running(module.ID), 'it does not run'
        print(f'OK    {module.LABEL}: the new password works, the old one does not, {time.monotonic() - started:.0f} s', flush=True)
    except AssertionError as error:
        wrong.append(f'{module.ID}: {error}')
        print('FAIL ', wrong[-1], flush=True)
assert not first_superuser or works(superuser, env('beszel')['USER_PASSWORD']), 'the administrator of the database has the old password'
client = proxy.Npm()
client.token = token
try:
    client.request('/users/me')
    print('INFO  Nginx Proxy Manager: somebody who is signed in stays so until the session ends')
except RuntimeError as error:
    print('INFO  Nginx Proxy Manager: whoever was signed in is out:', error)
deadline = time.monotonic() + 90
while not kuma.autokuma_ready() and time.monotonic() < deadline:
    time.sleep(3)
assert kuma.autokuma_ready(), 'AutoKuma is not connected'
print('OK    AutoKuma works with the new password')
# A service that does not take the new settings keeps the old password.
pihole = next(module for module in offered if module.ID == 'pihole')
before = env('pihole')['FTLCONF_webserver_api_password']
with patch.object(bot_device, 'pihole_blocking', side_effect=RuntimeError('no')):
    assert command.change([pihole]) == []
assert env('pihole')['FTLCONF_webserver_api_password'] == before and works(WAYS['pihole'][2], before)
print('OK    a change that does not work leaves the old password')
# --- the token of the domain, where this version of Nginx Proxy Manager keeps it (126, 129)
import sqlite3
with sqlite3.connect(STACKS / 'nginx-proxy-manager/data/database.sqlite') as database:
    database.execute('INSERT INTO certificate (id, created_on, modified_on, owner_user_id, is_deleted, provider, nice_name, domain_names, expires_on, meta) VALUES (77, ?, ?, 1, 0, ?, ?, ?, ?, ?)',
                     ('2027-01-01 10:00:00', '2027-01-01 10:00:00', 'letsencrypt', 'test', '["*.example.com"]', '2027-04-01 10:00:00',
                      json.dumps({'dns_challenge': True, 'dns_provider': 'cloudflare', 'dns_provider_credentials': 'dns_cloudflare_api_token=only-a-test\n'})))
assert proxy._domain_token(77) == 'only-a-test' and proxy._domain_token(78) == ''
print('OK    the token of the domain is found in the database of Nginx Proxy Manager')
assert not wrong, wrong
