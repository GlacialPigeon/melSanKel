#!/usr/bin/env python3
"""5b: ntfy users and tokens, the internal send path, Uptime Kuma without docker.sock, the Mailpit webhook."""
import http.server
import json
import re
import sys
import tempfile
import threading
from pathlib import Path
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(Path(__file__).parent)]
import catalogue
import core_images
import ntfy_admin
import notifications
from _sample_config import sample_config

# --- the generated services ---------------------------------------------------------------------------------
def rendered(channel='ntfy', tag=None):
    config = sample_config()
    config['notifications'] = {'channel': channel}
    root = Path(tempfile.mkdtemp(prefix='melsankel-notify-'))
    if tag is None:
        catalogue.render(root, permissions=False, config=config)
    else:
        entries = [dict(item, tag=tag) if item['service'] == 'ntfy/app' else item for item in core_images.load()]
        with patch.object(core_images, 'load', return_value=entries):
            catalogue.render(root, permissions=False, config=config)
    return root

root = rendered()
ntfy = catalogue.read_env(root / 'ntfy/.env')
assert 'NTFY_TOPIC' not in ntfy
assert ntfy['NTFY_CACHE_DURATION'] == '168h' and 'journal_mode = WAL' in ntfy['NTFY_CACHE_STARTUP_QUERIES']
assert ntfy['NTFY_AUTH_DEFAULT_ACCESS'] == 'deny-all'
assert ntfy['NTFY_PUBLISHER_USER'] == 'publisher' and ntfy['NTFY_READER_USER'] == 'reader'
passwords = {ntfy[k] for k in ('NTFY_ADMIN_PASSWORD', 'NTFY_PUBLISHER_PASSWORD', 'NTFY_READER_PASSWORD')}
assert len(passwords) == 3 and all(len(v) == 24 and v[0].isalpha() for v in passwords)
assert 'NTFY_PUBLISHER_TOKEN' not in ntfy  # created by ntfy-init, not by the generator
env = yaml.safe_load((root / 'ntfy/compose.yaml').read_text())['services']['app']['environment']
assert 'NTFY_PUBLISHER_PASSWORD' not in env and 'NTFY_READER_PASSWORD' not in env and 'NTFY_ADMIN_PASSWORD' not in env  # not inside the container

# K1, K2, K3: no Docker socket for AutoKuma, no kuma.* labels anywhere, Kuma keeps a second resolver
for slug in sorted(p.name for p in root.iterdir() if (p / 'compose.yaml').exists()):
    text = (root / slug / 'compose.yaml').read_text()
    model = yaml.safe_load(text)
    for service in model['services'].values():
        assert not any(k.startswith('kuma.') for k in service.get('labels', {})), slug
auto = yaml.safe_load((root / 'autokuma/compose.yaml').read_text())['services']['app']
assert not any('docker.sock' in v for v in auto['volumes']), auto['volumes']
assert auto['environment']['AUTOKUMA__DOCKER__ENABLED'] == '${AUTOKUMA__DOCKER__ENABLED}'
assert catalogue.read_env(root / 'autokuma/.env')['AUTOKUMA__DOCKER__ENABLED'] == 'false'
kuma = yaml.safe_load((root / 'uptime-kuma/compose.yaml').read_text())['services']['app']
assert kuma['dns'] == ['192.0.2.20', '9.9.9.9']
# WUD still needs the socket (its own business, 5c); only AutoKuma lost it
assert any('docker.sock' in v for v in yaml.safe_load((root / 'wud/compose.yaml').read_text())['services']['app']['volumes'])

# C3, N4: a DNS monitor for Pi-hole and the health check for ntfy
dns = json.loads((root / 'autokuma/monitors/pihole-dns.json').read_text())
assert dns['type'] == 'dns' and dns['dns_resolve_server'] == '192.0.2.20' and dns['hostname'].startswith('vault.') and dns['port'] == 53
health = json.loads((root / 'autokuma/monitors/ntfy.json').read_text())
assert health['type'] == 'keyword' and health['url'].endswith('/v1/health') and health['keyword'] == '"healthy":true'
assert not (rendered('telegram') / 'autokuma/monitors/ntfy.json').exists()

# Uptime Kuma 2 shows a database wizard (and runs no Socket.IO) until the database type is set (found on the first Pi install)
import yaml as _yaml
kuma_service = _yaml.safe_load((root / 'uptime-kuma/compose.yaml').read_text())['services']['app']
assert catalogue.read_env(root / 'uptime-kuma/.env')['UPTIME_KUMA_DB_TYPE'] == 'sqlite'
assert 'UPTIME_KUMA_DB_TYPE' in str(kuma_service['environment'])

# 23: Mailpit forgets old mail; the webhook exists only for an ntfy that can leave the text out
mail = catalogue.read_env(root / 'mailpit/.env')
assert mail['MP_MAX_AGE'] == '720h' and mail['MP_MAX_MESSAGES'] == '1000'
assert 'MP_WEBHOOK_URL' in mail, 'the pinned ntfy version (2.37.1) supports templates: the webhook is on'
assert catalogue.ntfy_templates() is True
for tag, expected in (('2.13.9', False), ('2.14.0', True), ('2.20.1', True), ('3.0.0', True), ('latest', False)):
    other = rendered(tag=tag)
    hook = catalogue.read_env(other / 'mailpit/.env').get('MP_WEBHOOK_URL')
    assert bool(hook) is expected, (tag, hook)
    if hook:
        publisher = catalogue.read_env(other / 'ntfy/.env')['NTFY_PUBLISHER_PASSWORD']
        assert hook.startswith('http://publisher:' + publisher + '@ntfy/lab-info?template=yes&')
        # the title and message are templates over the JSON: the sender and the subject, nothing else
        assert 'From+' not in hook and '%7B%7B.From.Address%7D%7D' in hook and '%7B%7B.Subject%7D%7D' in hook
        assert not re.search(r'Snippet|Text|HTML|Body', hook, re.I), hook
        assert 'https%3A%2F%2Fmailpit.test-lab.duckdns.org' in hook
assert 'MP_WEBHOOK_URL' not in catalogue.read_env(rendered('telegram', tag='2.20.1') / 'mailpit/.env')

# --- users, access rules and the token -------------------------------------------------------------------
class FakeNtfy:
    def __init__(self):
        self.users, self.access, self.tokens, self.calls = {}, set(), {}, []

    def __call__(self, args, password=None):
        self.calls.append((list(args), password))
        if args[:2] == ['user', 'add']:
            name = args[-1]
            if name in self.users:
                return 1, 'user ' + name + ' already exists'
            self.users[name] = password
            return 0, 'user ' + name + ' added with role ' + args[2][7:]
        if args[0] == 'access':
            self.access.add(tuple(args[1:]))
            return 0, ''
        if args[:2] == ['token', 'list']:
            return 0, 'user ' + args[2] + '\n' + ''.join('- ' + t + ' (label)\n' for t, u in self.tokens.items() if u == args[2])
        if args[:2] == ['token', 'add']:
            token = 'tk_' + 'a1b2c3d4e5' * 3 + str(len(self.tokens))
            self.tokens[token] = args[-1]
            return 0, 'token ' + token + ' created for user ' + args[-1] + ', never expires'
        return 1, 'unknown'

env = dict(ntfy, NTFY_ADMIN_USER='gregor')
fake = FakeNtfy()
token = ntfy_admin.provision(fake, env)
assert token.startswith('tk_') and fake.tokens == {token: 'publisher'}
assert set(fake.users) == {'gregor', 'publisher', 'reader'}
assert fake.users['publisher'] == ntfy['NTFY_PUBLISHER_PASSWORD'] and fake.users['reader'] == ntfy['NTFY_READER_PASSWORD']
assert fake.access == {('publisher', 'lab-alerts', 'write-only'), ('publisher', 'lab-info', 'write-only'),
                       ('reader', 'lab-alerts', 'read-only'), ('reader', 'lab-info', 'read-only')}
# the administrator role is given to the first user only; passwords never appear in the arguments
roles = {c[0][-1]: c[0][2] for c in fake.calls if c[0][:2] == ['user', 'add']}
assert roles == {'gregor': '--role=admin', 'publisher': '--role=user', 'reader': '--role=user'}
assert not any(p in ' '.join(c[0]) for c in fake.calls for p in passwords)
# repeating changes nothing: the known token is kept, no second token is made
again = ntfy_admin.provision(fake, dict(env, NTFY_PUBLISHER_TOKEN=token))
assert again == token and len(fake.tokens) == 1
# a token that ntfy does not know (after a restore) is replaced
replaced = ntfy_admin.provision(fake, dict(env, NTFY_PUBLISHER_TOKEN='tk_gone'))
assert replaced != 'tk_gone' and len(fake.tokens) == 2
# failures are visible and never carry a token
for bad, wanted in ((lambda a, password=None: (1, 'permission denied tk_secret123'), 'creating the user'),):
    try:
        ntfy_admin.provision(bad, env)
    except ntfy_admin.NtfyError as error:
        assert wanted in str(error) and 'tk_secret123' not in str(error) and '***' in str(error)
    else:
        raise AssertionError('A failing ntfy command must raise.')
try:
    ntfy_admin.provision(lambda a, password=None: (0, 'created without a token'), dict(env, NTFY_PUBLISHER_TOKEN=''))
except ntfy_admin.NtfyError as error:
    assert 'did not contain a token' in str(error)
else:
    raise AssertionError('An answer without a token must raise.')
try:
    ntfy_admin.users(dict(env, NTFY_ADMIN_USER='reader'))
except ntfy_admin.NtfyError as error:
    assert 'must differ' in str(error)
else:
    raise AssertionError('A system user called reader must be refused.')

# --- the send path: the container address first, the public one second ---------------------------------------
seen = []

class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get('Content-Length', 0)))
        seen.append(('POST', self.path, dict(self.headers), body))
        self.send_response(200); self.end_headers(); self.wfile.write(b'{}')

    def do_GET(self):
        seen.append(('GET', self.path, dict(self.headers), b''))
        good = self.headers.get('Authorization') == 'Bearer tk_valid'
        self.send_response(200 if good else 401); self.end_headers()
        self.wfile.write(json.dumps({'username': 'publisher'}).encode() if good else b'{}')

server = http.server.HTTPServer(('127.0.0.1', 0), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
address = f'127.0.0.1:{server.server_address[1]}'
stacks = Path(tempfile.mkdtemp(prefix='melsankel-send-'))
(stacks / 'ntfy').mkdir()
(stacks / 'ntfy/.env').write_text('NTFY_PUBLISHER_USER="publisher"\nNTFY_PUBLISHER_TOKEN="tk_valid"\n')
public = []
def fake_public(url, address, **kw):
    public.append(url)
    return 200, ''
with patch.object(notifications, 'root', return_value=stacks), \
     patch.object(notifications, 'load', return_value={'domain': {'name': 'example.org'}, 'network': {'host_ip': '192.0.2.20'}}), \
     patch.object(notifications, 'ntfy_local_address', return_value=address), patch('pinned_https.request', fake_public):
    notifications.send_ntfy('Disk', 'Only 4% free', level='critical', url='https://kuma.example.org')
    assert not public, 'nothing goes through DNS, the proxy and TLS while the container answers'
    method, path, headers, body = seen[-1]
    assert (method, path, body) == ('POST', '/lab-alerts', b'Only 4% free')
    assert headers['Authorization'] == 'Bearer tk_valid' and headers['Priority'] == '5' and headers['Click'] == 'https://kuma.example.org'
    notifications.send_ntfy('Update', 'WUD', level='info')
    assert seen[-1][1] == '/lab-info'
    assert notifications.ntfy_token_valid() is True
    (stacks / 'ntfy/.env').write_text('NTFY_PUBLISHER_USER="publisher"\nNTFY_PUBLISHER_TOKEN="tk_old"\n')
    assert notifications.ntfy_token_valid() is False
    (stacks / 'ntfy/.env').write_text('NTFY_PUBLISHER_USER="publisher"\n')
    try:
        notifications.send_ntfy('x', 'y')
    except RuntimeError as error:
        assert 'mlsk internal ntfy-init' in str(error)
    else:
        raise AssertionError('Sending without a token must fail visibly.')
    (stacks / 'ntfy/.env').write_text('NTFY_PUBLISHER_USER="publisher"\nNTFY_PUBLISHER_TOKEN="tk_valid"\n')
# the container does not answer: the public address is the second try
with patch.object(notifications, 'root', return_value=stacks), \
     patch.object(notifications, 'load', return_value={'domain': {'name': 'example.org'}, 'network': {'host_ip': '192.0.2.20'}}), \
     patch.object(notifications, 'ntfy_local_address', return_value='127.0.0.1:9'), patch('pinned_https.request', fake_public):
    notifications.send_ntfy('x', 'y', level='warning')
    assert public == ['https://ntfy.example.org/lab-alerts']
server.shutdown()
server.server_close()
# the address of the container is read from Docker's own answer, nothing else is accepted
class Result:
    def __init__(self, code, out): self.returncode, self.stdout = code, out
for answer, wanted in ((Result(0, '172.18.0.5\n'), '172.18.0.5:80'), (Result(0, '\n'), None), (Result(1, ''), None), (Result(0, 'not an address'), None)):
    with patch('subprocess.run', return_value=answer):
        assert notifications.ntfy_local_address() == wanted

# --- Vaultwarden gets a second entry for the phones ---------------------------------------------------------------------
import vault_sync
with tempfile.TemporaryDirectory() as folder:
    folder = Path(folder)
    keys = {'NTFY_ADMIN_USER': 'me', 'NTFY_ADMIN_PASSWORD': 'a', 'NTFY_READER_USER': 'reader', 'NTFY_READER_PASSWORD': 'b'}
    assert vault_sync.logins('ntfy', 'ntfy', keys, None, folder) == [], 'ntfy does not know the users yet'
    (folder / 'ntfy/data/cache').mkdir(parents=True)
    (folder / 'ntfy/data/cache/.admin-initialized').touch()
    assert vault_sync.logins('ntfy', 'ntfy', keys, None, folder) == [('ntfy', ('me', 'a')), ('ntfy (phones)', ('reader', 'b'))]

# --- selftest ----------------------------------------------------------------------------------------------------------------
import selftest
ctx_stacks = Path(tempfile.mkdtemp(prefix='melsankel-selftest-notify-'))
config = sample_config()
http_ok = lambda url, timeout=10: (200, '{"healthy":true}')
(ctx_stacks / 'ntfy').mkdir()
ctx = selftest.Context(config, ctx_stacks, http=http_ok, token_valid=lambda: True)
health, token_result = selftest.ntfy_check(ctx)
assert health.status == selftest.PASS and token_result.status == selftest.FAIL and 'mlsk internal ntfy-init' in token_result.detail
(ctx_stacks / 'ntfy/.env').write_text('NTFY_PUBLISHER_TOKEN="tk_x"\n')
assert selftest.ntfy_check(ctx)[1].status == selftest.PASS
ctx_bad = selftest.Context(config, ctx_stacks, http=http_ok, token_valid=lambda: False)
assert selftest.ntfy_check(ctx_bad)[1].status == selftest.FAIL
assert selftest.mailpit_webhook_check(ctx).status == selftest.SKIPPED  # no Mailpit folder yet
(ctx_stacks / 'mailpit').mkdir()
(ctx_stacks / 'mailpit/.env').write_text('MP_MAX_AGE="720h"\n')
off = selftest.mailpit_webhook_check(ctx)
assert off.status == selftest.SKIPPED and '2.14' in off.detail
(ctx_stacks / 'mailpit/.env').write_text('MP_WEBHOOK_URL="http://x"\n')
assert selftest.mailpit_webhook_check(ctx).status == selftest.PASS

# --- the phases and the commands ---------------------------------------------------------------------------------------------
import install_status
steps = install_status.step_phases('both')
assert steps[5] == ['core', 'monitoring', 'ntfy-started', 'ntfy-initialized', 'kuma-connected', 'wud-started', 'beszel-started', 'extras-started', 'homepage-started']
assert steps[6] == ['vault-account', 'vault-signups-closed', 'vault-connected', 'telegram-connected', 'ntfy-ready', 'wud-connected', 'kuma-channels']
assert 'ntfy-ready' in install_status.step_phases('ntfy')[6] and 'ntfy-ready' not in install_status.step_phases('telegram')[6]
assert install_status.step_phases('telegram')[5] == ['core', 'monitoring', 'kuma-connected', 'wud-started', 'beszel-started', 'extras-started', 'homepage-started']
cont = (ROOT / 'scripts/continue.sh').read_text()
assert 'phase kuma-connected mlsk kuma-setup' in cont and 'phase kuma-channels mlsk kuma-channels' in cont and 'kuma-account' not in cont
assert not (ROOT / 'scripts/kuma-account.sh').exists()
common = (ROOT / 'scripts/common.sh').read_text()
assert 'ntfy-initialized|kuma-connected|wud-started|beszel-started|extras-started|homepage-started) echo 6' in common and 'ntfy-ready|wud-connected|kuma-channels|vault-connected) echo 7' in common
labctl_text = __import__('_sources').labctl_text()
for row in ("'mlsk kuma-setup'", "'mlsk kuma-channels'", "'mlsk ntfy-test'", "'mlsk autokuma-login'"):
    assert row in labctl_text, row
assert "'autokuma-connect'" not in labctl_text

# --- step 8: the topics are on the account of the owner, and the screen says how to sign in -----------------------------------
import base64, contextlib, io, threading
from http.server import BaseHTTPRequestHandler, HTTPServer
import cli.notify as cli_notify


class Server(BaseHTTPRequestHandler):
    """POST /v1/account/subscription and POST /TOPIC as ntfy 2.37.1 answers them (server/server_account.go)."""
    subscriptions, messages, broken = [], [], False

    def do_POST(self):
        body = self.rfile.read(int(self.headers['Content-Length'] or 0))
        kind, _, secret = self.headers['Authorization'].partition(' ')
        code = 200
        if self.path == '/v1/account/subscription':
            entry = json.loads(body)
            if kind != 'Basic' or base64.b64decode(secret).decode() != 'tester:OWNER-SECRET':
                code = 401
            elif self.broken:
                code = 500
            elif entry in self.subscriptions:
                code = 409
            else:
                self.subscriptions.append(entry)
        elif kind == 'Bearer' and secret == 'tk_publisher':
            self.messages.append((self.path, self.headers['Title'].encode('latin1').decode(), body.decode()))
        else:
            code = 403
        self.send_response(code)
        self.end_headers()

    def log_message(self, *_args):
        pass


server = HTTPServer(('127.0.0.1', 0), Server)
threading.Thread(target=server.serve_forever, daemon=True).start()
with tempfile.TemporaryDirectory() as temp:
    stacks = Path(temp)
    (stacks / 'ntfy').mkdir()
    catalogue.write_env(stacks / 'ntfy/.env', {'NTFY_ADMIN_USER': 'tester', 'NTFY_ADMIN_PASSWORD': 'OWNER-SECRET', 'NTFY_PUBLISHER_TOKEN': 'tk_publisher'})
    settings = {'domain': {'name': 'lab.duckdns.org'}, 'network': {'host_ip': '127.0.0.1'}}

    def screen(channel):
        out = io.StringIO()
        with patch.object(notifications, 'root', lambda: stacks), patch.object(cli_notify.base, 'ROOT', stacks), \
                patch.object(notifications, 'load', lambda: {**settings, 'notifications': {'channel': channel}}), \
                patch.object(notifications, 'ntfy_local_address', lambda: f'127.0.0.1:{server.server_port}'), \
                patch.object(notifications.pinned_https, 'request', side_effect=OSError('no public address')), \
                patch.object(catalogue, 'DOMAIN', 'lab.duckdns.org'), patch.dict('os.environ', {'COLUMNS': '80', 'LC_ALL': 'C.UTF-8'}), \
                contextlib.redirect_stdout(out):
            cli_notify.ntfy_ready()
        assert 'OWNER-SECRET' not in out.getvalue() and 'tk_' not in out.getvalue()
        return out.getvalue()
    text = screen('both')
    assert text == '''
NTFY
────

  melSanKel also sends your alerts to ntfy, which runs on this server.
  You can read them in the browser:

    https://ntfy.lab.duckdns.org

    Username    tester
    Password    saved in Vaultwarden

    lab-alerts  shows what needs attention
    lab-info    shows updates and other news

  ✓ ntfy is ready, a test message was sent
''', text
    wanted = [{'base_url': 'https://ntfy.lab.duckdns.org', 'topic': topic} for topic in ('lab-alerts', 'lab-info')]
    assert Server.subscriptions == wanted and [m[0] for m in Server.messages] == ['/lab-alerts'], (Server.subscriptions, Server.messages)
    assert 'melSanKel sends your alerts to ntfy' in screen('ntfy') and Server.subscriptions == wanted, 'a second run adds nothing'
    Server.broken = True
    text = screen('both')
    assert '! The topics could not be added to your account.' in text and '✓ ntfy is ready' in text, text
    server.shutdown()
    text = ''
print('CORE NOTIFY TEST OK: ntfy users, token and topics, internal send path, no docker.sock for AutoKuma, DNS and health monitors, Mailpit webhook without the mail text')
