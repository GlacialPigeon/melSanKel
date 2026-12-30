#!/usr/bin/env python3
"""Branch 9: unknown addresses answer with a real 404 (24.8, 24.10, N1, N4, N10, N11, N15).

Offline: no Docker, no network, no root. A fake NPM API stands in for Nginx Proxy Manager. Checks
  * the page: the texts of 24.10, no `$`, no backslash, no script and no outside resource (N4);
  * the nginx text of the 404 Host, read the way nginx reads it (quotes, escapes, `;`), and that NPM's own
    test for "this text has a `location /`" does not match it, so NPM keeps its `return 404` that leads to the page;
  * the 404 Host: made once, never doubled, a host somebody else made is left alone, our own is updated only
    while the owner has not edited it;
  * the NPM `default-site` setting: set to 404 only while it is still the factory page;
  * a failing NPM never stops an installation (N1); `mlsk doctor` and `mlsk selftest` report the state;
  * `block_exploits` stays off (N10); `proxy-sync` is gone (35.4).
"""
import contextlib
import io
import os
import re
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT / 'dev/tests')]
import default_site
import selftest
from _sample_config import sample_config

WILDCARD = '*.test-lab.duckdns.org'
page = default_site.PAGE_HTML

# --- 1. The page ---------------------------------------------------------------------------------------------------------------------------
for text in ('<title>404 - Page Not Found</title>', '<div class="error-code">404</div>', '<div class="label">PAGE NOT FOUND</div>',
             "<h1>THIS ADDRESS <span>DOESN'T EXIST HERE.</span></h1>", '<p>Check the spelling and try again.</p>'):
    assert text in page, text
assert '$' not in page and '\\' not in page, 'nginx expands $ and treats a backslash as an escape'
lowered = page.lower()
assert '<script' not in lowered and 'http://' not in lowered and 'https://' not in lowered and 'src=' not in lowered and '@import' not in lowered
assert 'chatgpt' not in lowered and 'homarr' not in lowered and 'openresty' not in lowered and 'nginx' not in lowered

for bad in ('has $dollar', 'has \\ backslash'):
    try:
        default_site.advanced_config(bad)
    except ValueError:
        pass
    else:
        raise AssertionError('a page with $ or a backslash must be refused: ' + bad)


# --- 2. The nginx text, read the way nginx reads it --------------------------------------------------------------------------------------
def tokens(text):
    """Directives of an nginx configuration: words, quoted strings with backslash escapes, `;`, `{` and `}`."""
    out, word, quote, index = [], '', None, 0
    started = False
    while index < len(text):
        char = text[index]
        if quote:
            if char == '\\' and index + 1 < len(text) and text[index + 1] in (quote, '\\'):
                word += text[index + 1]
                index += 2
                continue
            if char == quote:
                quote = None
            else:
                word += char
        elif char in '\'"':
            quote, started = char, True
        elif char in ' \t\r\n':
            if word or started:
                out.append(word)
            word, started = '', False
        elif char in ';{}':
            if word or started:
                out.append(word)
            word, started = '', False
            out.append(char)
        else:
            word += char
        index += 1
    assert quote is None, 'a quote is never closed'
    if word or started:
        out.append(word)
    return out


config = default_site.advanced_config()
assert '$' not in config
read = tokens(config)
assert read[:4] == ['error_page', '404', '/melsankel-404', ';'], read[:4]
assert read[4:7] == ['location', '=', '/melsankel-404'] and read[7] == '{', read[4:8]
assert read[8:11] == ['internal', ';', 'default_type'] and read[11:13] == ['text/html', ';'], read[8:14]
assert read[13:15] == ['return', '404'] and read[16] == ';' and read[17] == '}' and len(read) == 18, read[13:]
body = read[15]
assert body == ' '.join(page.split()), 'the quoted text is the page on one line, quotes unescaped by nginx'
assert "DOESN'T EXIST HERE." in body and '\n' not in body
assert "DOESN\\'T" in config and "DOESN'T" not in config.replace("DOESN\\'T", ''), 'only the escaped form is in the text'
# NPM: a `location /` in the advanced text takes away its own `return 404`, which is what starts the page (backend/internal/nginx.js).
assert not re.search(r'^(?:.*;)?\s*?location\s*?/\s*?{', config, re.I | re.M)
assert len(config) < 4000


# --- 3. The fake NPM -----------------------------------------------------------------------------------------------------------------------
class Npm:
    def __init__(self, dead=(), site='congratulations'):
        self.dead, self.site, self.calls, self.next_id = [dict(item) for item in dead], site, [], 10

    def request(self, path, data=None, method=None, content_type=None, timeout=40):
        self.calls.append((method or ('POST' if data is not None else 'GET'), path))
        if path == '/nginx/dead-hosts' and data is None:
            return [dict(item) for item in self.dead]
        if path == '/nginx/dead-hosts':
            self.next_id += 1
            self.dead.append(dict(data, id=self.next_id, enabled=True))
            return self.dead[-1]
        if path.startswith('/nginx/dead-hosts/') and method == 'PUT':
            host = next(item for item in self.dead if item['id'] == int(path.rsplit('/', 1)[1]))
            assert 'domain_names' not in data
            host.update(data)
            return host
        if path == '/settings/default-site' and data is None:
            return {'id': 'default-site', 'value': self.site, 'meta': {}}
        if path == '/settings/default-site' and method == 'PUT':
            assert data == {'value': '404', 'meta': {}}, data
            self.site = data['value']
            return {'id': 'default-site', 'value': self.site}
        raise AssertionError((method, path))

    def writes(self):
        return [call for call in self.calls if call[0] != 'GET']


# Made once.
npm = Npm()
assert default_site.ensure_unknown_host(npm.request, 5, WILDCARD) == 'created'
host = npm.dead[0]
assert host['domain_names'] == [WILDCARD] and host['certificate_id'] == 5 and host['ssl_forced'] is True
assert host['http2_support'] is True and host['hsts_enabled'] is False and host['advanced_config'] == config
assert default_site.MARKER in host['meta']
assert default_site.ensure_unknown_host(npm.request, 5, WILDCARD) == 'kept'
assert len(npm.dead) == 1 and npm.writes() == [('POST', '/nginx/dead-hosts')], npm.writes()

# A 404 Host that somebody else made (no mark) is never touched, even when it looks the same.
mine = {'id': 3, 'domain_names': [WILDCARD], 'certificate_id': 9, 'advanced_config': 'return 404;', 'meta': {}, 'enabled': True}
npm = Npm([mine])
assert default_site.ensure_unknown_host(npm.request, 5, WILDCARD) == 'kept' and npm.writes() == []
# A host for another name does not count.
npm = Npm([dict(mine, domain_names=['other.test-lab.duckdns.org'])])
assert default_site.ensure_unknown_host(npm.request, 5, WILDCARD) == 'created' and len(npm.dead) == 2

# Our own host from an older text, not edited by the owner: updated to the newer text, same name and certificate.
older = 'error_page 404 /melsankel-404;\nlocation = /melsankel-404 { internal; return 404 "old"; }'
ours = {'id': 4, 'domain_names': [WILDCARD], 'certificate_id': 9, 'advanced_config': older, 'enabled': True,
        'meta': {default_site.MARKER: {'page': default_site.fingerprint(older)}}}
npm = Npm([ours])
assert default_site.ensure_unknown_host(npm.request, 5, WILDCARD) == 'updated'
assert npm.writes() == [('PUT', '/nginx/dead-hosts/4')]
assert npm.dead[0]['advanced_config'] == config and npm.dead[0]['certificate_id'] == 9
assert npm.dead[0]['meta'][default_site.MARKER]['page'] == default_site.fingerprint(config)
assert default_site.ensure_unknown_host(npm.request, 5, WILDCARD) == 'kept', 'a second run changes nothing'
# The owner edited the page of our host: kept.
npm = Npm([dict(ours, advanced_config=older + '\n# mine')])
assert default_site.ensure_unknown_host(npm.request, 5, WILDCARD) == 'kept' and npm.writes() == []

# The NPM setting: only the factory page is replaced.
for value, expected in (('congratulations', 'set'), ('404', 'kept'), ('444', 'kept'), ('html', 'kept'), ('redirect', 'kept')):
    npm = Npm(site=value)
    assert default_site.ensure_default_site(npm.request) == expected, value
    assert (npm.site == '404') == (value in ('congratulations', '404')), value
    assert (len(npm.writes()) == 1) == (expected == 'set')

# Both steps together; one failing step does not hide the other (N1).
npm = Npm()
done, errors = default_site.ensure(npm.request, 5, WILDCARD)
assert done == {'404 host': 'created', 'default site': 'set'} and errors == []
done, errors = default_site.ensure(npm.request, 5, WILDCARD)
assert done == {'404 host': 'kept', 'default site': 'kept'} and errors == []


class Broken(Npm):
    def request(self, path, data=None, method=None, content_type=None, timeout=40):
        if path.startswith('/nginx/dead-hosts'):
            error = RuntimeError('NPM API ' + path + ' HTTP 400')
            error.detail = 'Could not reconfigure nginx'
            raise error
        return super().request(path, data, method, content_type, timeout)


npm = Broken()
done, errors = default_site.ensure(npm.request, 5, WILDCARD)
assert done == {'default site': 'set'} and len(errors) == 1 and 'Could not reconfigure nginx' in errors[0], (done, errors)

# What is wrong (for `mlsk doctor`).
assert default_site.problems(Npm([ours], site='404').request, WILDCARD) == []
found = default_site.problems(Npm().request, WILDCARD)
assert found == ['no 404 host for ' + WILDCARD, 'the server address still shows the NPM welcome page'], found
assert 'switched off' in default_site.problems(Npm([dict(ours, enabled=False)], site='404').request, WILDCARD)[0]
assert 'nginx refused' in default_site.problems(Npm([dict(ours, meta={'nginx_online': False})], site='404').request, WILDCARD)[0]

# --- 4. labctl: nothing here may stop an installation, doctor, help ------------------------------------------------------------------------
with tempfile.TemporaryDirectory(prefix='melsankel-default-site-') as scratch:
    (Path(scratch) / '_lab').mkdir()
    os.environ['RPI_LAB_ROOT'] = scratch
    from cli import base as cli_base
    from cli import diagnostics as cli_diagnostics
    from cli import main as cli_main
    from cli import proxy as cli_proxy
    cli_base.ROOT = Path(scratch)
    cli_base.WILDCARD = WILDCARD
    log = Path(scratch) / '_lab/operations.log'

    ok = Npm()
    assert cli_proxy.unknown_addresses(ok, 5) is True and not log.exists()
    assert ok.dead and ok.site == '404'

    assert cli_proxy.unknown_addresses(Broken(), 5) is False
    text = log.read_text()
    assert 'mlsk repair proxy' in text and 'HTTP 400' in text and '\n' == text[-1], text
    assert oct(log.stat().st_mode & 0o777) == '0o600'

    class Crashing:
        def request(self, *args, **kwargs):
            raise KeyError('boom')
    assert cli_proxy.unknown_addresses(Crashing(), 5) is False  # even an unexpected error is a note, not a stop

    # proxy_sync: the page is made before the nginx check; a failing page still leaves the proxies and the check done.
    class SyncNpm(Npm):
        def authenticate(self, timeout=240, quiet=False):
            pass

        def request(self, path, data=None, method=None, content_type=None, timeout=40):
            if path == '/nginx/proxy-hosts' and data is None:
                self.calls.append(('GET', path))
                return []
            if path == '/nginx/proxy-hosts':
                self.calls.append(('POST', path))
                assert data['block_exploits'] is False, 'N10: block_exploits stays off'
                assert 'client_max_body_size 0;' in data['advanced_config']
                assert data['hsts_enabled'] is data['domain_names'][0].startswith('nextcloud.'), data['domain_names']
                return {'meta': {'nginx_online': True}}
            return super().request(path, data, method, content_type, timeout)

    def run_sync(fake):
        catalogue = [{'slug': 'vaultwarden', 'main': 'app', 'port': 8080, 'internal_port': 80, 'scheme': 'http',
                      'hostname': 'vault.test-lab.duckdns.org', 'routes': []}]
        import subprocess
        docker_ps = subprocess.CompletedProcess([], 0, stdout='mlsk-vaultwarden\n', stderr='')
        order = []
        with patch.object(cli_proxy, 'Npm', return_value=fake), \
                patch.object(cli_proxy, 'existing_wildcard', return_value={'id': 7}), \
                patch.object(cli_base, 'apps', return_value=catalogue), \
                patch.object(cli_base, 'run', return_value=docker_ps), \
                patch.object(cli_proxy, '_nginx', side_effect=lambda *a: order.append(('nginx',) + a)), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            cli_proxy.proxy_sync()
        assert out.getvalue() == '', 'N1: no new output in the terminal'
        return order

    fake = SyncNpm()
    order = run_sync(fake)
    assert order == [('nginx', '-t'), ('nginx', '-s', 'reload')], order
    calls = [call[1] for call in fake.calls]
    assert calls.index('/nginx/proxy-hosts') < calls.index('/nginx/dead-hosts'), calls
    assert fake.dead and fake.site == '404'
    def page_writes():
        return [c for c in fake.writes() if c[1].startswith('/nginx/dead-hosts') or c[1].startswith('/settings')]
    first = page_writes()
    assert first == [('POST', '/nginx/dead-hosts'), ('PUT', '/settings/default-site')], first
    run_sync(fake)
    assert page_writes() == first, 'a second run writes nothing for the page'
    assert len(fake.dead) == 1

    class SyncBroken(SyncNpm):
        def request(self, path, data=None, method=None, content_type=None, timeout=40):
            if path.startswith('/nginx/dead-hosts'):
                raise RuntimeError('NPM API ' + path + ' HTTP 500')
            return super().request(path, data, method, content_type, timeout)
    assert run_sync(SyncBroken()) == [('nginx', '-t'), ('nginx', '-s', 'reload')]

    # mlsk doctor: one row, read only.
    def doctor_row(fake):
        buffer = io.StringIO()
        with patch.object(cli_proxy, 'Npm', return_value=fake), patch.object(cli_proxy, 'certificate_end', return_value=None), contextlib.redirect_stdout(buffer):
            print(cli_diagnostics._proxy_parts()[0].rows)
        return buffer.getvalue()

    class Reader(Npm):
        def authenticate(self, timeout=240, quiet=False):
            pass
    good = doctor_row(Reader([ours], site='404'))
    assert 'Unknown addresses' in good and 'get a 404 page' in good, good
    bad = doctor_row(Reader())
    assert 'no 404 host' in bad and 'mlsk repair proxy' in bad, bad
    only_reads = Reader()
    doctor_row(only_reads)
    assert only_reads.writes() == [], 'doctor changes nothing'

    class Down(Reader):
        def authenticate(self, timeout=240, quiet=False):
            raise RuntimeError('NPM could not be reached.')
    assert 'does not answer' in doctor_row(Down())

    # Help: proxy-sync is gone, the repair command stays (35.4).
    helped = io.StringIO()
    with contextlib.redirect_stdout(helped):
        cli_main.help_all()
    assert 'proxy-sync' not in helped.getvalue() and 'mlsk repair proxy|dns|kuma|homepage' in helped.getvalue()
    source = __import__('_sources').labctl_text()
    assert 'proxy-sync' not in source and 'proxy_sync(announce=True)' in source

# --- 5. selftest: unknown name over HTTPS, device address over HTTP, redirect --------------------------------------------------------------
apps = [{'slug': 'vaultwarden', 'always': True, 'url': 'https://vault.test-lab.duckdns.org'}]
UNKNOWN = 'melsankel-selftest-unknown.test-lab.duckdns.org'


def context(http, plain, listed=apps):
    return selftest.Context(sample_config(), tempfile.mkdtemp(), apps=listed, http=http, plain=plain)


def https_ok(url, timeout=10):
    assert url == 'https://' + UNKNOWN + '/', url
    return 404, page


def plain_ok(host, timeout=10):
    return (404, '') if host == '192.0.2.20' else (301, 'https://' + host + '/')


results = selftest.unknown_address_check(context(https_ok, plain_ok))
assert [(r.name, r.status) for r in results] == [('unknown name over HTTPS', 'PASS'), ('server address over HTTP', 'PASS'), ('unknown name over HTTP', 'PASS')]
assert 'melSanKel page' in results[0].detail
assert selftest.unknown_address_check(context(lambda url, timeout=10: (404, '<h1>my page</h1>'), plain_ok))[0].detail.endswith('(with a page of your own)')

# Failures say what to run.
tls = selftest.unknown_address_check(context(lambda url, timeout=10: (_ for _ in ()).throw(selftest.ssl.SSLError('unrecognized name')), plain_ok))
assert tls[0].status == 'FAIL' and 'mlsk repair proxy' in tls[0].detail and tls[1].status == 'PASS'
welcome = selftest.unknown_address_check(context(lambda url, timeout=10: (200, 'Congratulations'), lambda host, timeout=10: (200, '')))
assert [r.status for r in welcome] == ['FAIL', 'FAIL', 'FAIL'] and 'answers 200, expected 404' in welcome[0].detail
assert 'default site' in welcome[1].detail and 'redirect' in welcome[2].detail
plain_down = selftest.unknown_address_check(context(https_ok, lambda host, timeout=10: (_ for _ in ()).throw(ConnectionRefusedError())))
assert [r.status for r in plain_down] == ['PASS', 'FAIL', 'FAIL'] and 'port 80' in plain_down[1].detail
http_only = selftest.unknown_address_check(context(https_ok, lambda host, timeout=10: (404, '') if host == '192.0.2.20' else (301, 'http://x/')))
assert http_only[2].status == 'FAIL'
skipped = selftest.unknown_address_check(context(https_ok, plain_ok, listed=[]))
assert skipped.status == 'SKIPPED'
assert any(area == 'NPM' for area, _ in selftest.CHECKS)

# plain_get really talks HTTP and does not follow a redirect.
import http.server
import threading


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(301)
        self.send_header('Location', 'https://' + self.headers['Host'] + '/')
        self.send_header('Content-Length', '0')
        self.end_headers()

    def log_message(self, *args):
        pass


try:
    server = http.server.HTTPServer(('127.0.0.1', 0), Handler)
except OSError:
    server = None
if server:
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    original = selftest.http.client.HTTPConnection

    def to_test_port(address, port, timeout=10):
        return original(address, server.server_port, timeout=timeout)
    with patch.object(selftest.http.client, 'HTTPConnection', to_test_port):
        assert selftest.plain_get('127.0.0.1', 'unknown.test-lab.duckdns.org') == (301, 'https://unknown.test-lab.duckdns.org/')
    server.shutdown()
    server.server_close()

print('DEFAULT SITE OK: page, nginx text, 404 host once and never over another, default site only from factory, no stop on error, doctor, selftest')
