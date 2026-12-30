#!/usr/bin/env python3
"""The answer for addresses nobody serves (24.8, 24.10, N11, N15).

Two settings in Nginx Proxy Manager (NPM) make every unknown address end in a real HTTP 404:

* a "404 Host" for `*.DOMAIN` with the wildcard certificate: a typo such as `vualt.DOMAIN` gets the
  page below over HTTPS (and over HTTP, after the redirect to HTTPS). Hosts with their own proxy keep
  winning, because nginx prefers an exact name to a wildcard;
* the NPM setting `default-site` = `404`: the device address and any other name over HTTP get the plain
  built-in 404 (the value `html` would answer 200).

The page is part of this module and not a separate file: the installed `mlsk` is a copy of `src/*.py`.
Nothing here may stop an installation (N1): the caller treats every error as a note in the log.
"""
import hashlib

MARKER = 'melsankel'          # key in the `meta` of the 404 Host that melSanKel made
LOCATION = '/melsankel-404'   # the internal nginx location that holds the page
DEFAULT_SITE = '404'          # NPM `default-site` value for the device address
FACTORY_SITE = 'congratulations'  # what NPM has until somebody (or we) changes it

# The reference is 24.10: neutral text for a family, no JavaScript, no outside resources, no `$`.
PAGE_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <meta name="robots" content="noindex, nofollow">
    <title>404 - Page Not Found</title>
    <style>
        * { box-sizing: border-box; }
        body { margin: 0; min-height: 100vh; display: flex; align-items: center; justify-content: center; background: #0b0b0f; color: #f5f5f5; font-family: system-ui, sans-serif; text-align: center; padding: 24px; }
        .container { max-width: 750px; }
        .error-code { color: #ef4444; font-size: clamp(80px, 15vw, 140px); font-weight: 900; line-height: 1; letter-spacing: -5px; margin-bottom: 25px; }
        .label { color: #ef4444; font-size: 12px; font-weight: 700; letter-spacing: 5px; margin-bottom: 30px; }
        h1 { font-size: clamp(32px, 6vw, 64px); font-weight: 800; line-height: 1.15; letter-spacing: -2px; margin: 0; }
        h1 span { color: #ef4444; }
        p { margin-top: 30px; color: #777; font-size: 16px; }
    </style>
</head>
<body>
    <main class="container">
        <div class="error-code">404</div>
        <div class="label">PAGE NOT FOUND</div>
        <h1>THIS ADDRESS <span>DOESN'T EXIST HERE.</span></h1>
        <p>Check the spelling and try again.</p>
    </main>
</body>
</html>
"""

# A service that stands still, for example during a backup. Without this a person reads `502 Bad Gateway`.
WAIT_LOCATION = '@melsankel_wait'
WAIT_HTML = PAGE_HTML[:PAGE_HTML.index('<body>')].replace('404 - Page Not Found', 'Not available at the moment') + """<body>
    <main class="container">
        <h1>This service is <span>not available</span> at the moment.</h1>
        <p>It may be starting or being backed up. Try again in a few minutes.</p>
    </main>
</body>
</html>
"""


def unavailable_config(html=WAIT_HTML):
    """The nginx text for every address of a service: the page above when it does not answer. A program gets 503 and tries again."""
    if '$' in html or '\\' in html:
        raise ValueError('The page must not contain $ or a backslash.')
    body = ' '.join(html.split()).replace("'", "\\'")
    return ('error_page 502 504 =503 ' + WAIT_LOCATION + ';\n'
            'location ' + WAIT_LOCATION + ' {\n'
            '    default_type text/html;\n'
            '    add_header Retry-After 120 always;\n'
            '    add_header Cache-Control no-store always;\n'
            "    return 503 '" + body + "';\n"
            '}\n')


def advanced_config(html=PAGE_HTML):
    """The nginx text for the 404 Host: the page on one line, `'` escaped (the form that passed on the Pi, 24.8).

    `$` would be expanded by nginx and a backslash would change the escaping, so neither may be in the page.
    """
    if '$' in html or '\\' in html:
        raise ValueError('The 404 page must not contain $ or a backslash.')
    body = ' '.join(html.split()).replace("'", "\\'")
    return ('error_page 404 ' + LOCATION + ';\n'
            'location = ' + LOCATION + ' {\n'
            '    internal;\n'
            '    default_type text/html;\n'
            "    return 404 '" + body + "';\n"
            '}')


def fingerprint(config):
    return hashlib.sha256(config.encode()).hexdigest()


def _payload(certificate_id, wildcard, config):
    return {'domain_names': [wildcard], 'certificate_id': certificate_id, 'ssl_forced': True,
            'hsts_enabled': False, 'hsts_subdomains': False, 'http2_support': True,
            'advanced_config': config, 'meta': {MARKER: {'page': fingerprint(config)}}}


def ensure_unknown_host(request, certificate_id, wildcard, config=None):
    """Make the 404 Host for `wildcard`; return 'created', 'updated' or 'kept'.

    `request(path, data=None, method=None)` is the NPM API. Idempotent: a 404 Host for the same name that
    somebody else made is never touched, and one made by melSanKel is replaced only while its text is still
    the text we wrote (the owner did not edit it) and a newer text exists.
    """
    config = config or advanced_config()
    found = next((host for host in request('/nginx/dead-hosts') if wildcard in host.get('domain_names', [])), None)
    if found is None:
        request('/nginx/dead-hosts', _payload(certificate_id, wildcard, config))
        return 'created'
    ours = (found.get('meta') or {}).get(MARKER)
    if not isinstance(ours, dict):
        return 'kept'
    unchanged = fingerprint(found.get('advanced_config') or '') == ours.get('page')
    if unchanged and fingerprint(config) != ours.get('page'):
        update = _payload(found.get('certificate_id') or certificate_id, wildcard, config)
        del update['domain_names']
        request('/nginx/dead-hosts/' + str(found['id']), update, 'PUT')
        return 'updated'
    return 'kept'


def ensure_download(request, address, pages):
    """`http://ADDRESS/PATH` for a device that does not trust this server yet. `pages`: {path: (type, text)}. The rest stays a 404."""
    if any(sign in text for _, text in pages.values() for sign in "'$\\"):
        raise ValueError('A page must not contain a quote, $ or a backslash.')
    config = '\n'.join(f"location = {path} {{\n    default_type {kind};\n    return 200 '{text}';\n}}" for path, (kind, text) in pages.items())
    found = next((host for host in request('/nginx/dead-hosts') if address in host.get('domain_names', [])), None)
    if found and found.get('advanced_config') == config:
        return
    data = {'certificate_id': 0, 'ssl_forced': False, 'hsts_enabled': False, 'hsts_subdomains': False, 'http2_support': False,
            'advanced_config': config, 'meta': {MARKER: {'download': list(pages)}}}
    if found:
        request('/nginx/dead-hosts/' + str(found['id']), data, 'PUT')
    else:
        request('/nginx/dead-hosts', {'domain_names': [address], **data})


def ensure_default_site(request):
    """Set `default-site` to 404 while NPM still has its factory page; any other value was chosen by somebody."""
    setting = request('/settings/default-site')
    if setting.get('value') != FACTORY_SITE:
        return 'kept'
    request('/settings/default-site', {'value': DEFAULT_SITE, 'meta': {}}, 'PUT')
    return 'set'


def problems(request, wildcard):
    """What is wrong with the answer for unknown addresses (read only, for `mlsk doctor`). Empty when it is fine."""
    found = []
    host = next((h for h in request('/nginx/dead-hosts') if wildcard in h.get('domain_names', [])), None)
    if host is None:
        found.append('no 404 host for ' + wildcard)
    elif not host.get('enabled', True):
        found.append('the 404 host for ' + wildcard + ' is switched off')
    elif host.get('meta', {}).get('nginx_online') is False:
        found.append('nginx refused the 404 host for ' + wildcard)
    if request('/settings/default-site').get('value') == FACTORY_SITE:
        found.append('the server address still shows the NPM welcome page')
    return found


def ensure(request, certificate_id, wildcard):
    """Both settings; the first error does not hide the other. Returns ({what: result}, [errors])."""
    done, errors = {}, []
    for name, step in (('404 host', lambda: ensure_unknown_host(request, certificate_id, wildcard)),
                       ('default site', lambda: ensure_default_site(request))):
        try:
            done[name] = step()
        except (OSError, RuntimeError, ValueError, KeyError, TypeError, AttributeError) as error:
            detail = getattr(error, 'detail', '') or error.__class__.__name__
            errors.append(name + ': ' + str(error) + (' (' + detail + ')' if detail and detail not in str(error) else ''))
    return done, errors
