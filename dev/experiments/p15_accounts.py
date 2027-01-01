"""See p15_accounts.sh. `prepare` runs as root, like the installation; `people` runs as the person, like the command."""
import base64
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT / 'dev/tests')]
STACKS, GROUP = Path('/opt/stacks'), 'Računovodstvo'
os.environ.update(NO_COLOR='1', COLUMNS='100')


def sh(*args, **options):
    result = subprocess.run([str(arg) for arg in args], capture_output=True, text=True, **options)
    if result.returncode:
        raise RuntimeError(f'{args}: {result.stdout[-1500:]}{result.stderr[-1500:]}')
    return result.stdout


os.environ['MLSK_DOCKER_CIDR'] = json.loads(sh('docker', 'network', 'inspect', 'mlsk_lab'))[0]['IPAM']['Config'][0]['Subnet']
import catalogue
import cli.base as base
import cli.services as services
import people
import setup_config


def prepare():
    from _sample_config import sample_config
    uid, gid = map(int, os.environ['OWNER'].split(':'))
    config = sample_config(uid=uid, gid=gid)
    config['system'].update(architecture=os.uname().machine)
    config['extras'] = {'services': 'nextcloud,paperless', 'paperless_languages': 'eng'}
    file = Path(os.environ['MLSK_CONFIG'])
    setup_config.save(file, {**config, 'notifications': {'channel': 'ntfy'}, 'images': {'mode': 'verified'}})
    sh('chown', '-R', f'{uid}:{gid}', file.parents[1])
    catalogue.render(STACKS)
    import cli.kuma as kuma
    base.apply_runtime()
    kuma.monitor = lambda *_: None
    services.is_running = lambda *_: False
    for name in ('vaultwarden', 'nextcloud', 'paperless'):
        started = time.monotonic()
        services.start(name, show_address=False)
        print(f'OK    {name} is healthy after {time.monotonic() - started:.0f} s', flush=True)
    # The installer writes these files as the person, not as root.
    sh('chown', '-R', f'{uid}:{gid}', STACKS / '_lab')
    for name in sorted(path.name for path in STACKS.iterdir() if (path / '.env').is_file()):
        sh('chown', f'{uid}:{gid}', STACKS / name, *(path for path in (STACKS / name).iterdir() if path.is_file()))


if sys.argv[1] == 'prepare':
    prepare()
    raise SystemExit

from unittest.mock import patch

import accounts
import cli.accounts as command
import cli.people as list_command
import plugins
import vault_sync
from bitwarden_browser import Person
base.apply_runtime()
ana, bor, cene = Person('ana@example.com', 'Ana Example'), Person('bor@example.com', 'Bor Example'), Person('cene@example.com', 'Cene Example')
ana.register()
organization = ana.organization('Company')
code = ana.two_step()
env = STACKS / 'vaultwarden/.env'
sh('sudo', 'sed', '-i', 's/^SIGNUPS_ALLOWED=.*/SIGNUPS_ALLOWED=false/', env)
base.compose('vaultwarden', 'up', '-d', '--wait', capture_output=True)
print('OK    the owner has an account with two-step login and an organization, and nobody else can register', flush=True)

LISTED = [{'id': 'p-ana', 'name': 'Ana Example', 'email': ana.email, 'roles': ['owner'], 'groups': [GROUP]}, {'id': 'p-bor', 'name': 'Bor Example', 'email': bor.email, 'roles': ['user'], 'groups': [GROUP]},
          {'id': 'p-cene', 'name': 'Cene Example', 'email': cene.email, 'roles': ['user', 'it'], 'groups': []},
          {'id': 'p-dan', 'name': 'Dan Example', 'email': 'dan@example.com', 'roles': ['user'], 'groups': []}]
people.save(STACKS, {'groups': {GROUP: {'files': 'edit', 'documents': 'view', 'passwords': 'view'}}, 'people': LISTED})


def asked(what, **_):
    time.sleep(0 if 'code' not in what else 31)  # Vaultwarden takes every code only once
    return ana.email if 'email' in what else code() if 'code' in what else ana.password


def mlsk(action, *typed, name=None):
    """The command of melSanKel with what the person types."""
    screen, typed = io.StringIO(), [*typed]
    started = time.monotonic()
    try:
        with patch.object(vault_sync, 'ask', asked), patch('builtins.input', lambda _='': typed.pop(0)), contextlib.redirect_stdout(screen), contextlib.redirect_stderr(screen):
            command.run(action, name)
    finally:
        print(f'----- mlsk people {action} {name or ""}, {time.monotonic() - started:.0f} s\n{screen.getvalue()}-----', flush=True)
    assert not typed, typed
    return screen.getvalue()


def request(service, path, user, password, method='GET', data=None, kind=''):
    address = json.loads(sh('docker', 'inspect', 'mlsk-' + service))[0]['NetworkSettings']['Networks']['mlsk_lab']['IPAddress']
    port = {'nextcloud': 80, 'paperless': 8000}[service]
    call_ = urllib.request.Request(f'http://{address}:{port}{path}', data=data, method=method, headers={
        'Host': f'{service}.' + catalogue.DOMAIN, 'X-Forwarded-Proto': 'https', 'OCS-APIRequest': 'true', 'Accept': 'application/json', **({'Content-Type': kind} if kind else {}),
        'Authorization': 'Basic ' + base64.b64encode(f'{user}:{password}'.encode()).decode()})
    try:
        with urllib.request.urlopen(call_, timeout=60) as answer:
            return answer.status, answer.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()


APPS = [app for app in json.loads((STACKS / '_lab/apps.json').read_text()) if app['slug'] in ('nextcloud', 'paperless', 'pihole', 'beszel')]


def save_logins():
    screen = io.StringIO()
    with patch.object(vault_sync, 'ask', asked), contextlib.redirect_stdout(screen), contextlib.redirect_stderr(screen):
        vault_sync.sync(STACKS, APPS, catalogue.read_env)
    print('INFO  logins of the server:', ' '.join(screen.getvalue().split()), flush=True)
    return screen.getvalue()


assert 'in the folder melSanKel' in save_logins()
text = mlsk('apply', '1', '1')
assert '! New owner: Ana Example, ana@example.com' in text and text.count('are ready') == 4 and 'only owners see it' in text
assert 'in Vaultwarden already' in save_logins(), 'no second entry after the move'
assert 'Everybody on the list has their accounts' in mlsk('apply')
passwords = {}


@contextlib.contextmanager
def opened():
    with patch.object(vault_sync, 'ask', asked), contextlib.redirect_stdout(io.StringIO()), vault_sync.opened('test') as (environment, server):
        yield environment


with opened() as environment:
    bw = lambda *args, **more: vault_sync.cli([*args], environment, **more).stdout
    bw('sync')
    groups = {item['externalId']: item['id'] for item in json.loads(bw('list', 'org-collections', '--organizationid', organization)) if item['externalId']}
    print('INFO  collections:', sorted(groups))
    kept = json.loads(bw('list', 'items', '--collectionid', groups['melsankel-server']))
    print('INFO  collection Server:', sorted(item['name'] for item in kept))
    assert len(kept) == len(APPS) and all(item['login']['password'] for item in kept)
    for person in ('ana', 'bor', 'cene', 'dan'):
        for item in json.loads(bw('list', 'items', '--collectionid', groups['melsankel-person-p-' + person])):
            passwords[item['login']['username'], item['name'].lower()] = item['login']['password']
    vault_sync.cli(['create', 'item', '--organizationid', organization], environment, input_text=bw('encode', input_text=json.dumps(
            {'organizationId': organization, 'collectionIds': [groups['melsankel-group-' + GROUP]], 'folderId': None, 'type': 1, 'name': 'Bank', 'notes': None, 'favorite': False,
             'fields': [], 'login': {'username': 'company', 'password': 'x', 'totp': None, 'uris': []}, 'reprompt': 0})))
assert len(passwords) == 8, sorted(passwords)
print('OK    the first passwords are in the collection of each person')


def files(user, name, method='GET', data=None):
    return request('nextcloud', '/remote.php/dav/files/' + urllib.parse.quote(f'{user}/{name}'), user, passwords[user, 'nextcloud'], method, data)


assert files('ana.example', f'{GROUP}/račun.txt', 'PUT', b'first')[0] == 201
assert files('bor.example', f'{GROUP}/račun.txt')[1] == b'first' and files('bor.example', f'{GROUP}/bor.txt', 'PUT', b'x')[0] == 201 and files('bor.example', 'own.txt', 'PUT', b'own')[0] == 201
assert files('bor.example', 'Management', 'PROPFIND')[0] == 404 and files('ana.example', 'Management', 'PROPFIND')[0] == 207
samples = re.findall(r'<d:href>[^<]*/bor\.example/([^<]+)<', files('bor.example', '', 'PROPFIND')[1].decode())
print('INFO  what Bor starts with:', samples)
assert not any(word in name for name in samples for word in ('Photos', 'Templates', 'Manual', 'intro', 'Readme')), samples
print('OK    Nextcloud: the group shares its folder, only the owner sees Management')

import datetime


def share(user, path, **values):
    data = urllib.parse.urlencode({'path': path, **values}).encode()
    status, body = request('nextcloud', '/ocs/v2.php/apps/files_sharing/api/v1/shares?format=json', user, passwords[user, 'nextcloud'], 'POST', data, 'application/x-www-form-urlencoded')
    return status, json.loads(body)['ocs']


def move(user, name, to):
    address = json.loads(sh('docker', 'inspect', 'mlsk-nextcloud'))[0]['NetworkSettings']['Networks']['mlsk_lab']['IPAddress']
    head = {'Host': 'nextcloud.' + catalogue.DOMAIN, 'X-Forwarded-Proto': 'https', 'Authorization': 'Basic ' + base64.b64encode(f"{user}:{passwords[user, 'nextcloud']}".encode()).decode(),
            'Destination': f'https://nextcloud.{catalogue.DOMAIN}/remote.php/dav/files/' + urllib.parse.quote(f'{user}/{to}')}
    try:
        with urllib.request.urlopen(urllib.request.Request(f'http://{address}/remote.php/dav/files/' + urllib.parse.quote(f'{user}/{name}'), method='MOVE', headers=head), timeout=60) as answer:
            return answer.status
    except urllib.error.HTTPError as error:
        return error.code


# Everybody works in the folder Company, only an owner deletes there.
said = {'new': files('bor.example', 'Company/plan.txt', 'PUT', b'1')[0], 'folder': files('bor.example', 'Company/Trips', 'MKCOL')[0], 'change': files('cene.example', 'Company/plan.txt', 'PUT', b'2')[0],
        'rename': move('bor.example', 'Company/plan.txt', 'Company/plan2.txt'), 'rename back': move('bor.example', 'Company/plan2.txt', 'Company/plan.txt'),
        'rename a folder': move('bor.example', 'Company/Trips', 'Company/Travel'), 'into a folder': move('bor.example', 'Company/plan.txt', 'Company/Travel/plan.txt'),
        'out of it': move('bor.example', 'Company/Travel', 'Travel'), 'delete': files('bor.example', 'Company/plan.txt', 'DELETE')[0], 'delete a folder': files('bor.example', 'Company/Travel', 'DELETE')[0]}
print('INFO  the folder Company:', said, flush=True)
assert said == {'new': 201, 'folder': 201, 'change': 204, 'rename': 201, 'rename back': 201, 'rename a folder': 201, 'into a folder': 403, 'out of it': 403, 'delete': 403, 'delete a folder': 403}
assert files('ana.example', 'Company/plan.txt', 'DELETE')[0] == 204 and move('ana.example', 'Company/Travel', 'Company/Trips') == 201
print('OK    Nextcloud: everybody works in Company, only an owner deletes there', flush=True)

# A project: somebody shares a folder, also with people of other groups, and leaves later.
nextcloud = plugins.get('services', 'nextcloud')
passwords['eva', 'nextcloud'] = accounts.new_password()
nextcloud.Accounts().create('eva', {'name': 'Eva', 'email': 'eva@example.com'}, passwords['eva', 'nextcloud'])
nextcloud.occ('group:adduser', nextcloud._own_group(GROUP), 'eva')
listed = people.load(STACKS)
del listed['groups'][GROUP]['files']
people.save(STACKS, listed)
nextcloud.people_changed(STACKS)
for folder in ('Project X', f'{GROUP}/Project Y'):
    assert files('eva', folder, 'MKCOL')[0] == 201 and files('eva', folder + '/work.txt', 'PUT', b'work')[0] == 201
    assert share('eva', '/' + folder, shareType=0, shareWith='dan.example', permissions=31)[0] == 200


def projects():
    return {name: files('dan.example', name + '/work.txt')[0] for name in ('Project X', 'Project Y', GROUP)}


def link(token, password):
    address = json.loads(sh('docker', 'inspect', 'mlsk-nextcloud'))[0]['NetworkSettings']['Networks']['mlsk_lab']['IPAddress']
    call_ = urllib.request.Request(f'http://{address}/public.php/dav/files/{token}/work.txt', headers={'Host': 'nextcloud.' + catalogue.DOMAIN, 'X-Forwarded-Proto': 'https',
                                   'X-Requested-With': 'XMLHttpRequest', 'Authorization': 'Basic ' + base64.b64encode(f'anonymous:{password}'.encode()).decode()})
    try:
        with urllib.request.urlopen(call_, timeout=60) as answer:
            return answer.status
    except urllib.error.HTTPError as error:
        return error.code


SEEN = {'Project X': 200, 'Project Y': 200, GROUP: 404}
assert projects() == SEEN, projects()
print('OK    Nextcloud: a project is shared with somebody of another group, who sees nothing else of the group', flush=True)
assert share('eva', '/Project X', shareType=3)[1]['meta']['status'] == 'failure', 'a link needs a password'
secret, links = accounts.new_password(), []
for user, folder in (('eva', 'Project X'), ('eva', f'{GROUP}/Project Y'), ('dan.example', 'Project X')):
    status, answer = share(user, '/' + folder, shareType=3, password=secret)
    print('INFO  a link of', user, status, answer['meta'], flush=True)
    links.append(answer['data'])
end = datetime.date.fromisoformat(links[0]['expiration'][:10]) - datetime.date.today()
assert 29 <= end.days <= 31, links[0]['expiration']
assert [link(item['token'], secret) for item in links] == [200, 200, 200] and link(links[0]['token'], 'wrong') in (401, 403)
print('OK    Nextcloud: a link for somebody outside needs a password and ends by itself', flush=True)


def welcomed(address):
    """How many messages Nextcloud itself sent to somebody new."""
    with urllib.request.urlopen('http://127.0.0.1:8025/api/v1/messages?limit=500', timeout=30) as answer:
        return sum(address in [one['Address'] for one in item['To']] and 'account was created' in item['Subject'] for item in json.load(answer)['messages'])


# Somebody who stays, but is not in the group any more: what becomes of the own link and of the folder that was shared from there?
own = nextcloud._own_group(GROUP)
nextcloud.occ('group:removeuser', own, 'eva')
print('INFO  Eva is not in the group any more: her links answer', [link(item['token'], secret) for item in links], 'Dan sees', projects(), flush=True)
nextcloud.occ('group:adduser', own, 'eva')
print('INFO  Eva is in the group again:', [link(item['token'], secret) for item in links], projects(), flush=True)
before = welcomed('eva@example.com')
nextcloud.occ('config:app:set', 'core', 'newUser.sendEmail', '--value=no')
nextcloud.Accounts().create('fay', {'name': 'Fay', 'email': 'fay@example.com'}, accounts.new_password())
time.sleep(3)
print('INFO  messages of Nextcloud to somebody new:', before, 'and turned off:', welcomed('fay@example.com'), flush=True)
nextcloud.occ('user:delete', 'fay')
said = nextcloud.Accounts().close('eva')
print('INFO  Eva leaves:', said, [link(item['token'], secret) for item in links], flush=True)
assert said == ["{name}'s 2 links for people outside are deleted. Whoever still needs one makes a new one."] and nextcloud.Accounts().close('eva') == []
assert projects() == SEEN and [link(item['token'], secret) == 200 for item in links] == [False, False, True], (projects(), 'the others go on, and so does the link that somebody else made')
nextcloud.Accounts().delete('eva', 'ana.example')
after = [link(item['token'], secret) for item in links]
print('INFO  Eva is deleted, the link of Dan answers', after[2], flush=True)  # Nextcloud 35 ends it with the move of the files (401)
assert projects() == SEEN and 200 not in after[:2], (projects(), after)
print('OK    Nextcloud: a project stays with the others when the person who made it leaves, the own links for outside do not', flush=True)

os.chdir('/tmp')


def papers(user, query=''):
    status, body = request('paperless', '/api/documents/?page_size=50' + query, user, passwords[user, 'paperless'])
    assert status == 200, (status, body[:300])
    return sorted(item['title'] for item in json.loads(body)['results'])


for number, folder in enumerate(('', GROUP), 1):
    name = f'scan{number}.pdf'
    sh('convert', '-size', '1240x1754', 'xc:white', '-font', 'DejaVu-Sans', '-pointsize', '44', '-fill', 'black', '-annotate', '+100+300', f'Electricity invoice number {number}', name)
    (STACKS / 'paperless/consume' / folder).mkdir(exist_ok=True)
    sh('cp', name, STACKS / 'paperless/consume' / folder / name)
sh('convert', '-size', '1240x1754', 'xc:white', '-font', 'DejaVu-Sans', '-pointsize', '44', '-fill', 'black', '-annotate', '+100+300', 'A private invoice of Bor', 'own.pdf')
body = b'--x\r\nContent-Disposition: form-data; name="document"; filename="own.pdf"\r\nContent-Type: application/pdf\r\n\r\n' + Path('own.pdf').read_bytes() + b'\r\n--x--\r\n'
print('INFO  upload:', request('paperless', '/api/documents/post_document/', 'bor.example', passwords['bor.example', 'paperless'], 'POST', body, 'multipart/form-data; boundary=x')[0])
for _ in range(90):
    if len(papers('ana.example')) == 3:
        break
    time.sleep(2)
seen = {user: papers(user) for user in ('ana.example', 'bor.example', 'cene.example')}
print('INFO  documents:', seen)
assert seen == {'ana.example': ['own', 'scan1', 'scan2'], 'bor.example': ['own', 'scan2'], 'cene.example': []}
for _ in range(20):
    if papers('bor.example', '&query=invoice') == ['own', 'scan2']:
        break
    time.sleep(2)
assert papers('bor.example', '&query=invoice') == ['own', 'scan2'] and papers('cene.example', '&query=invoice') == []
print('OK    Paperless: the owner sees everything, the group its scans, nobody else anything, also in the search', flush=True)


def paperless(user, path, method='GET', **values):
    status, body = request('paperless', path, user, passwords[user, 'paperless'], method, json.dumps(values).encode() if values else None, 'application/json' if values else '')
    assert status == 200, (path, status, body[:300])
    return json.loads(body)


mine = next(item['id'] for item in paperless('bor.example', '/api/documents/?page_size=50')['results'] if item['title'] == 'own')
number = next(item['id'] for item in paperless('bor.example', '/api/users/')['results'] if item['username'] == 'cene.example')
assert any(item['name'] == GROUP for item in paperless('bor.example', '/api/groups/')['results'])
for listed_there in ([number], []):
    paperless('bor.example', f'/api/documents/{mine}/', 'PATCH', set_permissions={'view': {'users': listed_there, 'groups': []}, 'change': {'users': [], 'groups': []}})
    assert papers('cene.example') == (['own'] if listed_there else []), listed_there
assert request('paperless', f'/api/users/{number}/', 'bor.example', passwords['bor.example', 'paperless'], 'PATCH', b'{"first_name": "x"}', 'application/json')[0] == 403
print('OK    Paperless: a person can share a document and take it back, and changes nobody else', flush=True)

# The tag of a group shares the document with it (B46).
tag = next(item['id'] for item in paperless('bor.example', '/api/tags/')['results'] if item['name'] == GROUP)
theirs = next(item['id'] for item in paperless('bor.example', '/api/groups/')['results'] if item['name'] == GROUP)
before = paperless('bor.example', f'/api/documents/{mine}/?full_perms=true')
assert theirs not in before['permissions']['view']['groups'], before['permissions']
paperless('bor.example', f'/api/documents/{mine}/', 'PATCH', tags=[*before['tags'], tag])
for _ in range(20):
    after = paperless('bor.example', f'/api/documents/{mine}/?full_perms=true')
    if theirs in after['permissions']['view']['groups']:
        break
    time.sleep(1)
assert theirs in after['permissions']['view']['groups'] and after['owner'] == before['owner'], after
paperless('bor.example', f'/api/documents/{mine}/', 'PATCH', tags=before['tags'])
paperless('bor.example', f'/api/documents/{mine}/', 'PATCH', set_permissions={'view': {'users': [], 'groups': []}, 'change': {'users': [], 'groups': []}})
assert theirs not in paperless('bor.example', f'/api/documents/{mine}/?full_perms=true')['permissions']['view']['groups']
print('OK    Paperless: the tag of a group shares a document with it', flush=True)

# Everybody keeps settings of their own, and what a person does not need is not there.
settings = paperless('bor.example', '/api/ui_settings/')
paperless('bor.example', '/api/ui_settings/', 'POST', settings={**settings['settings'], 'language': 'sl-si'})
assert paperless('bor.example', '/api/ui_settings/')['settings']['language'] == 'sl-si'
assert paperless('ana.example', '/api/ui_settings/')['settings'].get('language') != 'sl-si'
unwanted = {'view_workflow', 'view_mailaccount', 'change_applicationconfiguration', 'change_user', 'add_user', 'delete_user', 'change_group'} & {*settings['permissions']}
assert not unwanted, unwanted
print('OK    Paperless: a person saves the own language and sees no menu for administrators', flush=True)

bor.accept()
print('INFO  watch:', subprocess.run(['sudo', '/usr/bin/python3', '-c', "import sys; sys.path.insert(0, sys.argv[1]); import plugins, watch, pathlib; print(plugins.get('services', 'vaultwarden').watch(pathlib.Path('/opt/stacks'), 0, watch.Reading))",
                                 str(ROOT / 'src')], capture_output=True, text=True))
mlsk('confirm', '1', '3')
bor.sign_in()
assert {item['name'] for item in json.loads(bor.bw('list', 'items'))} == {'Nextcloud', 'Paperless', 'Bank'}
print('OK    Vaultwarden: after the confirmation Bor sees his passwords and those of the group', flush=True)

# Somebody of IT gets the login of a service of the server, and only that one (B42).
def manages(*services, answers=('1',)):
    data = people.load(STACKS)
    person = next(person for person in data['people'] if person['id'] == 'p-bor')
    person['roles'] = ['user', 'it'] if services else ['user']
    person.pop('manages', None)
    people.save(STACKS, {**data, 'people': [{**one, **({'manages': [*services]} if one is person and services else {})} for one in data['people']]})
    text = mlsk('apply', *answers)
    bor.bw('sync')
    return text, {item['name'] for item in json.loads(bor.bw('list', 'items'))} - {'Nextcloud', 'Paperless', 'Bank'}


assert manages('pihole')[1] == {'Pi-hole'} and manages('pihole', 'beszel')[1] == {'Pi-hole', 'Beszel'}
NEW_ONES = {}


def new_passwords(modules):  # what `mlsk password change` does in the service itself is P17
    for module in [module for module in command.passwords.offered() if module in modules or module.ID == 'beszel']:  # Bor keeps Beszel, and has to see its new one
        NEW_ONES[module.LABEL] = accounts.new_password()
        base.env_update(module.ID, {module.CREDENTIALS[1]: NEW_ONES[module.LABEL]})
        vault_sync.new_password(STACKS, module.ID).touch()
    return modules


def login_of(person, name):
    return next(item['login']['password'] for item in json.loads(person.bw('list', 'items')) if item['name'] == name)


command.passwords.change = new_passwords
text, seen = manages('beszel', answers=('1', '2'))
assert 'mlsk password change pihole' in text and not NEW_ONES, text
manages('pihole', 'beszel')
text, seen = manages('beszel', answers=('1', '1'))
assert 'The new passwords are in Vaultwarden' in text and login_of(bor, 'Beszel') == NEW_ONES['Beszel'], text
assert seen == {'Beszel'} and 'may still remember' in text and '\n      Pi-hole\n' in text and '\n      Beszel\n' not in text, (seen, text)
text, seen = manages(answers=('1', '1'))
assert not seen and '\n      Beszel\n' in text, (seen, text)
with opened() as environment:
    shared = json.loads(vault_sync.cli(['list', 'items', '--collectionid', groups['melsankel-server']], environment).stdout)
    there = {item['name']: item['login']['password'] for item in shared}
    assert {app['name'] for app in APPS} <= set(there), (sorted(there), 'an owner still has every login in one place')
    assert {name: there[name] for name in NEW_ONES} == NEW_ONES, 'the new passwords'
print('OK    Vaultwarden: somebody of IT sees the logins of the chosen services and no others', flush=True)

# The rights of the group change, and a group goes.
listed = people.load(STACKS)
listed['groups'][GROUP].update(files='view', documents='none', passwords='none')
people.save(STACKS, listed)
with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()) as said:
    list_command._refresh_services()
print('INFO  refresh:', said.getvalue().strip() or 'quiet')
assert files('bor.example', f'{GROUP}/new.txt', 'PUT', b'x')[0] == 403 and files('bor.example', f'{GROUP}/račun.txt')[0] == 200
assert papers('bor.example') == ['own']
text = ' '.join(mlsk('apply', '1').split())
assert f'! Bor Example does not see the shared passwords of {GROUP} any more, but may still remember them.' in text and 'then in Vaultwarden: Bank' in text, text
bor.bw('sync')
assert {item['name'] for item in json.loads(bor.bw('list', 'items'))} == {'Nextcloud', 'Paperless'}
listed['groups'][GROUP].update(files='edit', documents='edit', passwords='view')
people.save(STACKS, listed)
mlsk('apply', '1')
assert files('bor.example', f'{GROUP}/new.txt', 'PUT', b'x')[0] == 201 and papers('bor.example') == ['own', 'scan2']


def rename(old, new):
    data = people.load(STACKS)
    with patch.object(vault_sync, 'ask', asked), contextlib.redirect_stdout(io.StringIO()):
        command.rename_group(people.group_key(data['groups'], old), new)
        people.save(STACKS, people.rename_group(data, old, new))
        list_command._refresh_services()


def called(person):
    person.bw('sync')
    return {item['name'] for item in json.loads(person.bw('list', 'collections'))}


NEW = 'Finance and Tax'
for old, new in ((GROUP, NEW), (NEW, GROUP)):
    rename(old, new)
    assert files('bor.example', f'{new}/new.txt')[0] == 200 and files('bor.example', f'{new}/new.txt', 'PUT', b'y')[0] == 204 and files('bor.example', old, 'PROPFIND')[0] == 404
    assert files('ana.example', f'{new}/new.txt')[0] == 200 and papers('bor.example') == ['own', 'scan2']
    tags = {item['name'] for item in paperless('bor.example', '/api/tags/')['results']}
    assert new in tags and old not in tags, tags
    assert new in called(bor) and old not in called(bor), called(bor)
    assert 'Everybody on the list has their accounts' in mlsk('apply')
print('OK    a group with a new name keeps its folder, documents and passwords, and back again', flush=True)
listed = people.load(STACKS)
people.save(STACKS, {**listed, 'groups': {}, 'people': [{**person, 'groups': []} for person in listed['people']]})
mlsk('apply', '1')
assert files('bor.example', f'{GROUP}/račun.txt')[0] == 404 and papers('bor.example') == ['own']
assert files('ana.example', f'{GROUP}/račun.txt')[0] == 200 and files('ana.example', f'{GROUP}/owner.txt', 'PUT', b'x')[0] == 403, 'an owner looks into the folder of every group'
for person in listed['people']:
    person['email'] = {bor.email: 'boris@example.com', 'dan@example.com': 'daniel@example.com'}.get(person['email'], person['email'])
people.save(STACKS, listed)
mlsk('apply', '1')
with opened() as environment:
    vault = command.vault_people.Vault(environment, 'https://vault.' + catalogue.DOMAIN)
    vault.use({'id': organization})
    assert {item['email'] for item in vault.members()} == {ana.email, bor.email, cene.email, 'daniel@example.com'}, vault.members()
print('OK    changed rights count everywhere', flush=True)

text = mlsk('remove', '1', name='Bor Example')
assert 'may still remember these shared passwords.' in text and 'then in Vaultwarden:\n\n      Bank\n' in text
closed = {'nextcloud': files('bor.example', 'own.txt'), 'nextcloud write': files('bor.example', 'late.txt', 'PUT', b'x'), 'paperless': request('paperless', '/api/documents/', 'bor.example', passwords['bor.example', 'paperless'])}
print('INFO  after the removal:', {name: (status, answer[:120]) for name, (status, answer) in closed.items()}, flush=True)
assert all(status in (401, 403, 503) for status, _ in closed.values())
bor.bw('logout', ok=False)
bor.session = None


def signs_in(person):
    try:
        person.sign_in()
        return True
    except RuntimeError as error:
        print('INFO  the sign-in is refused:', str(error)[-200:])
        return False


assert not signs_in(bor)
assert not catalogue.read_env(env).get('ADMIN_TOKEN'), 'the admin page is off again'
print('OK    Bor has no access anywhere, also not to his own vault', flush=True)
# He comes back, and leaves once more.
gone = people.load(STACKS)
people.save(STACKS, {**gone, 'people': [*gone['people'], {'id': 'p-bor', 'name': 'Bor Example', 'email': bor.email, 'roles': ['user'], 'groups': []}]})
mlsk('apply', '1')
assert signs_in(bor)
print('OK    Bor can come back to the same vault', flush=True)
mlsk('remove', '1', name='Bor Example')
# Cene has never signed in to Nextcloud, neither has Dan.
mlsk('delete', '1', '2', name='Bor Example')
left = sh('sudo', '/usr/bin/python3', '-c', "import sqlite3; print(sqlite3.connect('/opt/stacks/vaultwarden/data/db.sqlite3').execute('select count(*) from users where email = ?', ('bor@example.com',)).fetchone()[0])")
assert left.strip() == '0', left
print('OK    the vault of Bor is deleted', flush=True)


def names(user, folder=''):
    found = files(user, folder, 'PROPFIND')[1].decode().split('<d:href>')[1:]
    return sorted(urllib.parse.unquote(part.split('<')[0]).split(f'/{user}/', 1)[1] for part in found)


given = next(name for name in names('cene.example') if name.startswith('Transferred'))
assert given + 'own.txt' in names('cene.example', given), names('cene.example', given)
cloud, documents = (plugins.get('services', name).Accounts() for name in ('nextcloud', 'paperless'))
assert papers('cene.example') == ['own'] and 'bor.example' not in {*documents.existing(), *cloud.existing()}
print('OK    Cene has the files and documents of Bor', flush=True)
mlsk('remove', '1', name='Cene Example')
mlsk('delete', '2', 'Cene', name='Cene Example')
assert papers('ana.example') == ['scan1', 'scan2'] and papers('dan.example') == [], 'the private document is not left to everybody'
assert request('paperless', '/api/trash/', 'dan.example', passwords['dan.example', 'paperless'])[1].find(b'"count":0') > 0
mlsk('remove', '1', name='Dan Example')
mlsk('delete', '1', '1', name='Dan Example')
assert {key for key, entry in accounts.load(STACKS).items() if not entry.get('deleted')} == {'p-ana'} and set(cloud.existing()) == {catalogue.ADMIN, 'ana.example'}, cloud.existing()
print('OK    everything of Cene and Dan is gone')
