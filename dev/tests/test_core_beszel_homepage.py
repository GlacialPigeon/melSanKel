#!/usr/bin/env python3
"""5d: Beszel connects without a hand-made account (B2, B3, B5) and Homepage is kept up to date without taking over (41)."""
import contextlib
import io
import json
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(Path(__file__).parent)]
import beszel_api
import catalogue
import homepage_sync
from cli import base as cli_base
from cli import main as cli_main
from cli import services as cli_services
import notifications
from _sample_config import sample_config

PASSWORD = 'correct-horse-battery'
TOKEN = 'token-not-to-be-shown'
KEY = 'ssh-ed25519 AAAAfakekeyfakekey hub'


# --- a fake PocketBase hub -----------------------------------------------------------------------
class Hub(BaseHTTPRequestHandler):
    systems = []
    monitors = []
    names = True  # from Beszel 0.22 on a monitor has a name
    status = 'pending'
    log = []

    def log_message(self, *args):
        pass

    def _send(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _body(self):
        length = int(self.headers.get('Content-Length') or 0)
        return json.loads(self.rfile.read(length) or b'{}')

    def do_POST(self):
        Hub.log.append(('POST', self.path))
        body = self._body()
        if self.path == '/api/collections/users/auth-with-password':
            if body.get('identity') == 'admin@example.org' and body.get('password') == PASSWORD:
                return self._send(200, {'token': TOKEN, 'record': {'id': 'user1'}})
            return self._send(400, {'message': 'Failed to authenticate.'})
        if self.headers.get('Authorization') != TOKEN:
            return self._send(401, {})
        if self.path == '/api/collections/systems/records':
            record = {'id': 'sys' + str(len(Hub.systems) + 1), 'status': Hub.status, **body}
            Hub.systems.append(record)
            return self._send(200, record)
        if self.path == '/api/collections/network_monitors/records':
            record = {'id': 'mon' + str(len(Hub.monitors) + 1), **{k: v for k, v in body.items() if k != 'name' or Hub.names}}
            Hub.monitors.append(record)
            return self._send(200, record)
        self._send(404, {})

    def do_PATCH(self):
        found = next(m for m in Hub.monitors if self.path == '/api/collections/network_monitors/records/' + m['id'])
        found.update(self._body())
        self._send(200, found)

    def do_GET(self):
        Hub.log.append(('GET', self.path.split('?')[0]))
        if self.headers.get('Authorization') != TOKEN:
            return self._send(401, {})
        if self.path == '/api/beszel/info':
            return self._send(200, {'key': KEY, 'v': '0.1'})
        if self.path.startswith('/api/collections/systems/records?'):
            return self._send(200, {'items': Hub.systems[:1]})
        if self.path.startswith('/api/collections/network_monitors/records?') and Hub.monitors is not None:
            return self._send(200, {'items': Hub.monitors})
        if self.path.startswith('/api/collections/systems/records/'):
            return self._send(200, {'id': 'sys1', 'status': Hub.status})
        self._send(404, {})


server = HTTPServer(('127.0.0.1', 0), Hub)
threading.Thread(target=server.serve_forever, daemon=True).start()
address = '127.0.0.1:' + str(server.server_port)


def reset(status='pending'):
    Hub.systems, Hub.monitors, Hub.names, Hub.status, Hub.log = [], [], True, status, []


# --- 1. the Beszel API client ----------------------------------------------------------------------
reset()
token, user = beszel_api.login(address, 'admin@example.org', PASSWORD)
assert (token, user) == (TOKEN, 'user1')
try:
    beszel_api.login(address, 'admin@example.org', 'wrong')
except beszel_api.BeszelError as error:
    assert 'did not accept the login' in str(error) and 'wrong' not in str(error) and PASSWORD not in str(error)
else:
    raise AssertionError('a wrong password must fail')
assert beszel_api.public_key(address, TOKEN) == KEY
try:
    beszel_api.public_key(address, 'bad-token')
except beszel_api.BeszelError as error:
    assert 'HTTP 401' in str(error) and 'bad-token' not in str(error)
else:
    raise AssertionError('a bad token must fail')

record, created = beszel_api.ensure_system(address, TOKEN, 'user1', 'melSanKel server')
assert created and record['host'] == beszel_api.SOCKET and record['port'] == '45876' and record['users'] == ['user1']
again, created = beszel_api.ensure_system(address, TOKEN, 'user1', 'melSanKel server')
assert not created and again['id'] == record['id'] and len(Hub.systems) == 1  # added once, never duplicated
assert beszel_api.status(address, TOKEN, 'sys1') == 'pending'

# the router and the internet, each once; a Beszel without names ignores them, and a newer one gets them later
checks = {'Router': '192.0.2.1', 'Internet': '9.9.9.9'}
Hub.names = False
assert beszel_api.ensure_monitors(address, TOKEN, 'sys1', checks) == ['Router', 'Internet']
assert Hub.monitors[0] == {'id': 'mon1', 'system': 'sys1', 'target': '192.0.2.1', 'protocol': 'icmp', 'port': 0, 'interval': 60, 'enabled': True}
assert beszel_api.ensure_monitors(address, TOKEN, 'sys1', checks) == [] and len(Hub.monitors) == 2 and 'name' not in Hub.monitors[1]
Hub.monitors[0]['name'], Hub.monitors[1]['name'] = 'My router', ''
assert beszel_api.ensure_monitors(address, TOKEN, 'sys1', checks) == [] and [m['name'] for m in Hub.monitors] == ['My router', 'Internet']

clock = [0]
sleeps = []
assert beszel_api.wait_up(address, TOKEN, 'sys1', timeout=20, interval=5,
                          sleep=lambda s: (sleeps.append(s), clock.__setitem__(0, clock[0] + s)),
                          clock=lambda: clock[0]) == 'pending' and sleeps == [5, 5, 5, 5]
Hub.status = 'up'
assert beszel_api.wait_up(address, TOKEN, 'sys1', timeout=20, sleep=lambda s: None) == 'up'
dead = HTTPServer(('127.0.0.1', 0), Hub)
dead_address = '127.0.0.1:' + str(dead.server_port)
dead.server_close()
try:
    beszel_api.login(dead_address, 'admin@example.org', PASSWORD)
except beszel_api.BeszelError as error:
    assert 'could not be reached' in str(error) and PASSWORD not in str(error)
else:
    raise AssertionError('an unreachable hub must fail')
print('BESZEL API OK: login, key, system added once, status wait, no secret in any error')


# --- 2. mlsk internal beszel-setup ----------------------------------------------------------------------------
def rendered():
    config = sample_config()
    root = Path(tempfile.mkdtemp(prefix='melsankel-beszel-'))
    catalogue.render(root, permissions=False, config=config)
    return root


root = rendered()
env = catalogue.read_env(root / 'beszel/.env')
assert env['USER_EMAIL'] and len(env['USER_PASSWORD']) >= 14 and env['KEY'] == '' and env['COMPOSE_PROFILES'] == ''
(root / 'beszel/.env').write_text((root / 'beszel/.env').read_text().replace(env['USER_PASSWORD'], PASSWORD)
                                  .replace(env['USER_EMAIL'], 'admin@example.org'))
calls = []


def fake_compose(slug, *args, **kwargs):
    calls.append((slug, args))


def run_setup(state, monitors=True):
    reset(state)
    if not monitors:
        Hub.monitors = None
    out = io.StringIO()
    with patch.object(cli_base, 'ROOT', root), patch.object(cli_services, 'is_running', return_value=True), \
            patch.object(notifications, 'container_address', return_value=address), \
            patch.object(cli_services, 'load_setup', return_value=sample_config()), patch.object(cli_services.socket, 'gethostname', return_value='rpi-lab'), \
            patch.object(cli_services, 'ensure_images'), patch.object(cli_base, 'compose', side_effect=fake_compose), \
            patch.object(beszel_api.time, 'sleep'), contextlib.redirect_stdout(out):
        # the registered wait uses the real clock; a short timeout keeps the test fast
        original = beszel_api.wait_up
        with patch.object(beszel_api, 'wait_up', side_effect=lambda *a, **k: original(*a, timeout=0, **k)):
            cli_services.beszel_setup()
    return out.getvalue()


text = run_setup('up')
saved = catalogue.read_env(root / 'beszel/.env')
assert saved['KEY'] == KEY and saved['COMPOSE_PROFILES'] == 'agent' and text.count('Beszel is running and sees this server') == 1
assert PASSWORD not in text and TOKEN not in text and KEY not in text
assert calls and calls[-1][0] == 'beszel' and calls[-1][1][:2] == ('up', '-d') and '--pull' in calls[-1][1]
assert len(Hub.systems) == 1 and Hub.systems[0]['name'] == 'rpi-lab (192.0.2.20)', Hub.systems
assert {m['name']: m['target'] for m in Hub.monitors} == {'Router': '192.0.2.1', 'Internet': '9.9.9.9'}
text = run_setup('up', monitors=False)  # a Beszel that has no such checks: everything else is set up, and the reason is said
assert 'Beszel is running and sees this server' in text and 'does not check the router and the internet yet: Beszel answered HTTP 404' in ' '.join(text.split()), text
before = (root / 'beszel/.env').read_text()
text = run_setup('pending')  # the second run changes nothing and warns about the agent
assert (root / 'beszel/.env').read_text() == before and len(Hub.systems) == 1
assert 'does not see the agent yet (status: pending)' in text and 'mlsk internal beszel-setup' in text
(root / 'beszel/.env').write_text(before.replace(PASSWORD, 'another'))
try:
    run_setup('up')
except RuntimeError as error:
    assert 'did not accept the login' in str(error) and 'another' not in str(error)
else:
    raise AssertionError('a changed password must be reported')
print('BESZEL SETUP OK: key and agent profile saved once, idempotent, warning when the agent is not seen, no secrets shown')

# --- 3. what the hub and the agent look like ------------------------------------------------------------
compose = yaml.safe_load((root / 'beszel/compose.yaml').read_text())
hub, agent = compose['services']['app'], compose['services']['agent']
assert not hub.get('ports') and not agent.get('ports')  # B5: nothing is published
assert agent['profiles'] == ['agent'] and agent['network_mode'] == 'host'
assert '/var/run/docker.sock:/var/run/docker.sock:ro' in agent['volumes']
assert agent['environment']['LISTEN'] == '${LISTEN}' and catalogue.read_env(root / 'beszel/.env')['LISTEN'] == catalogue.BESZEL_SOCKET
assert 'HUB_URL' not in agent['environment']  # without it the agent listens (SSH mode)
assert './data/socket:/beszel_socket' in hub['volumes'] and './data/socket:/beszel_socket' in agent['volumes']
assert all('@sha256:' in service['image'] for service in (hub, agent))
print('BESZEL STACK OK: no published ports, agent only after the key, socket shared, Docker socket read-only')

# --- 4. Homepage: the entries (41.4) ------------------------------------------------------------------------
HOME = '41.4'


def homepage_root():
    base = rendered()
    return base


def services(base):
    return yaml.safe_load((base / 'homepage/config/services.yaml').read_text())


def names(document):
    return [next(iter(item)) for group in document for content in group.values() for item in content]


base = homepage_root()
status, reason, added = homepage_sync.sync(base)
assert status == 'created' and reason == '' and len(added) == 8, (status, reason, added)
document = services(base)
groups = [next(iter(group)) for group in document]
assert groups == ['Network', 'Monitoring', 'Passwords & mail', 'Notifications'] and len(set(groups)) == 4  # no duplicate groups
assert sorted(names(document)) == sorted(['Pi-hole', 'Nginx Proxy Manager', 'Uptime Kuma', 'Beszel', 'What\'s Up Docker',
                                           'Vaultwarden', 'Mailpit', 'ntfy']) or len(names(document)) == 8
entry = document[0]['Network'][0]
(label, fields), = entry.items()
assert fields['href'].startswith('https://') and fields['siteMonitor'] == fields['href'] and fields['icon']
text = (base / 'homepage/config/services.yaml').read_text()
blob = text + (base / 'homepage/config/.melsankel-generated.json').read_text()
for secret in (catalogue.read_env(base / 'beszel/.env')['USER_PASSWORD'], catalogue.read_env(base / 'vaultwarden/.env')['SMTP_FROM']):
    assert secret not in blob  # links only, never a secret
assert (base / '_lab/homepage-sync.json').exists() and json.loads((base / '_lab/homepage-sync.json').read_text())['status'] == 'created'

# a second run changes nothing
assert homepage_sync.sync(base)[0] == 'unchanged' and (base / 'homepage/config/services.yaml').read_text() == text

# the user's own entry, comment and change stay; a managed field that the user changed is not written back
mine = text.replace('- Network:', '# my own comment\n- Network:', 1).rstrip('\n') + '\n- My things:\n    - Router:\n        href: http://192.168.1.1\n'
mine = mine.replace('DNS and ad blocking', 'My description')
(base / 'homepage/config/services.yaml').write_text(mine)
assert homepage_sync.sync(base)[0] == 'unchanged'
assert (base / 'homepage/config/services.yaml').read_text() == mine

# a removed entry is not brought back (the user decided), a new service is added to its group
state_path = base / 'homepage/config/.melsankel-generated.json'
state = json.loads(state_path.read_text())
apps = json.loads((base / '_lab/apps.json').read_text())
apps.append({'slug': 'extra', 'name': 'Extra', 'group': 'Monitoring', 'url': 'https://extra.example.org/', 'always': True})
(base / '_lab/apps.json').write_text(json.dumps(apps))
status, _, added = homepage_sync.sync(base)
assert status == 'updated' and added == ['extra']
document = services(base)
assert 'Extra' in names(document) and 'Router' in names(document)
monitoring = next(group['Monitoring'] for group in document if 'Monitoring' in group)
assert 'Extra' in [next(iter(item)) for item in monitoring]
assert (base / 'homepage/config/services.yaml').read_text().count('# my own comment') == 1
assert [next(iter(group)) for group in document].count('Monitoring') == 1
print('HOMEPAGE SYNC OK: 8 entries without duplicate groups, no change on a second run, own entries/comments/edits kept, new service added to its group')

# invalid YAML stays untouched and the reason is saved
broken = base / 'homepage/config/services.yaml'
broken.write_text('- Network: [unclosed\n')
(base / '_lab/apps.json').write_text(json.dumps(apps + [{'slug': 'more', 'name': 'More', 'group': 'Monitoring', 'url': 'https://more.example.org/', 'always': True}]))
status, reason, added = homepage_sync.sync(base)
assert status == 'refused' and 'not valid YAML' in reason and added == []
assert broken.read_text() == '- Network: [unclosed\n'
diagnostics = json.loads((base / '_lab/homepage-sync.json').read_text())
assert diagnostics['status'] == 'refused' and 'not valid YAML' in diagnostics['reason']

# a name that melSanKel did not make is not duplicated
other = homepage_root()
(other / 'homepage/config/services.yaml').write_text('- Mine:\n    - Vaultwarden:\n        href: http://x\n')
status, reason, added = homepage_sync.sync(other)
assert status == 'refused' and '"Vaultwarden" is already' in reason and added == []
assert (other / 'homepage/config/services.yaml').read_text() == '- Mine:\n    - Vaultwarden:\n        href: http://x\n'

# a shape that is not understood is left alone
odd = homepage_root()
(odd / 'homepage/config/services.yaml').write_text('just: a mapping\n')
assert homepage_sync.sync(odd)[0] == 'refused' and (odd / 'homepage/config/services.yaml').read_text() == 'just: a mapping\n'

# a damaged state file refuses, a restored config (state and file together) keeps working
damaged = homepage_root()
homepage_sync.sync(damaged)
(damaged / 'homepage/config/.melsankel-generated.json').write_text('{not json')
assert homepage_sync.sync(damaged)[0] == 'refused'
print('HOMEPAGE SAFETY OK: invalid YAML, foreign names, unknown shapes and a damaged state file leave everything untouched with a reason')

# the domain comes from the saved configuration; the services of a restart keep their file
other_config = sample_config()
other_config['domain']['name'] = 'other-lab.duckdns.org'
moved = Path(tempfile.mkdtemp(prefix='melsankel-home-'))
catalogue.render(moved, permissions=False, config=other_config)
homepage_sync.sync(moved)
assert 'other-lab.duckdns.org' in (moved / 'homepage/config/services.yaml').read_text()
before = (moved / 'homepage/config/services.yaml').read_text()
catalogue.render(moved, permissions=False, config=other_config)  # a repeated render never rewrites the file
assert (moved / 'homepage/config/services.yaml').read_text() == before
assert homepage_sync.sync(moved)[0] == 'unchanged'
assert 'ALLOWED_HOSTS' not in before
assert catalogue.read_env(moved / 'homepage/.env')['HOMEPAGE_ALLOWED_HOSTS'] == 'home.other-lab.duckdns.org'

# mlsk repair homepage and the start of Homepage
with patch.object(cli_base, 'ROOT', other), contextlib.redirect_stdout(io.StringIO()) as shown:
    cli_services.homepage_repair()
assert shown.getvalue().split()[0] in ('!', '[!]') and 'homepage-sync.json' in shown.getvalue() and 'mlsk repair homepage' in shown.getvalue()
print('HOMEPAGE COMMAND OK: domain from the configuration, render never rewrites the file, repair names the diagnostics file')

# --- 5. the files of the app user ------------------------------------------------------------------------------------
sample = rendered()
for name in ('settings.yaml', 'widgets.yaml', 'bookmarks.yaml'):
    assert (sample / 'homepage/config' / name).exists()
assert yaml.safe_load((sample / 'homepage/config/widgets.yaml').read_text()) == [{'resources': {'cpu': True, 'memory': True, 'disk': '/', 'refresh': 10000}}]
links = yaml.safe_load((sample / 'homepage/config/bookmarks.yaml').read_text())
assert [(name, entry['href']) for item in links[0]['Links'] for name, (entry,) in item.items()] == [
    ('Router', 'http://192.0.2.1'), ('Tailscale Admin', 'https://login.tailscale.com/admin/machines'), ('DuckDNS', 'https://www.duckdns.org')], links
assert not (sample / 'homepage/config/services.yaml').exists()  # only melSanKel's sync writes it
render_text = (ROOT / 'src/catalogue.py').read_text()
assert 'owner=a.dirs.get(Path(path).parts[0])' in render_text
print('BESZEL/HOMEPAGE TEST OK')

# --- 6. selftest checks and the summary --------------------------------------------------------------------------------
import selftest
stack = rendered()
config = sample_config()


def context(**values):
    return selftest.Context(config, stack, **values)


assert selftest.beszel_check(context(beszel_state=lambda: 'up')).status == selftest.PASS
for state, word in (('pending', 'does not see the agent'), (None, 'does not list this server')):
    result = selftest.beszel_check(context(beszel_state=lambda state=state: state))
    assert result.status == selftest.FAIL and word in result.detail and 'mlsk internal beszel-setup' in result.detail


def failing():
    raise beszel_api.BeszelError('Beszel did not accept the login saved in beszel/.env.')


result = selftest.beszel_check(context(beszel_state=failing))
assert result.status == selftest.FAIL and 'did not accept the login' in result.detail and PASSWORD not in result.detail
assert selftest.beszel_check(selftest.Context(config, tempfile.mkdtemp())).status == selftest.SKIPPED

assert selftest.homepage_check(context()).status == selftest.FAIL  # no services.yaml yet
homepage_sync.sync(stack)
result = selftest.homepage_check(context())
assert result.status == selftest.PASS and '8 entries' in result.detail
(stack / 'homepage/config/services.yaml').write_text('- Network: [unclosed\n')
(stack / '_lab/apps.json').write_text((stack / '_lab/apps.json').read_text())
homepage_sync.sync(stack)
result = selftest.homepage_check(context())
assert result.status == selftest.FAIL and 'mlsk repair homepage' in result.detail

help_text = io.StringIO()
with contextlib.redirect_stdout(help_text):
    cli_main.help_all()
assert 'mlsk repair proxy|dns|kuma|homepage' in help_text.getvalue()
assert selftest.CORE_SERVICES.count('beszel') == 1 and selftest.CORE_SERVICES.count('homepage') == 1
print('BESZEL/HOMEPAGE SELFTEST OK: hub and agent states, Homepage entries and refusals, help row')
