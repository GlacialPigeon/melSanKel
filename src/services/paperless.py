"""Extra service: Paperless-ngx keeps documents and finds text in them. One file describes the Compose project of this service."""
import json
import subprocess
from pathlib import Path

import catalogue as c
import core_images
import ocr_languages

ID = 'paperless'
LABEL = 'Paperless'
ORDER = 120
CHANGELOG = 'https://github.com/paperless-ngx/paperless-ngx/releases'
EXTRA = 'Keeps your documents and finds text in them, also in scans.\nIt needs about 2 GB of memory and 6 GB of disk space.'
OPTION = {'key': 'paperless_languages', 'question': 'In which language are most of your documents?',
          'note': 'One language is best. With more, letters such as č or ß can get lost in scans.',
          'link_text': 'All languages are listed here:', 'link': ocr_languages.PAGE,
          'ask': 'Languages, for example Slovenian', 'called': 'Languages', 'read': ocr_languages.read,
          'summary': lambda codes: 'reads documents in ' + ocr_languages.spoken(codes)}
HOMEPAGE = ('Files & documents', 'paperless-ngx', 'Documents', 20)
CREDENTIALS = ('PAPERLESS_ADMIN_USER', 'PAPERLESS_ADMIN_PASSWORD', None)
MAIL_SENDER = 'PAPERLESS_EMAIL_FROM'
FROM_OUTSIDE = 'your name, My Profile'
RESTART_ORDER = 20
START_SECONDS = 600  # the first start prepares the database; a small device needs minutes
MEMORY_GB = 2  # measured: 1.2 when nobody works
SPACE_GIB = 8  # its programs take almost 6
CHANGES_ONLY = True  # its documents go into the backup as changes only (backup_changes.py)
KEEPS = 'documents'  # what a person loses with it
INCLUDED = ('eng', 'deu', 'fra', 'ita', 'spa')  # the image has these; the others are fetched once and stay on the server
TESSDATA = '/usr/share/tesseract-ocr/5/tessdata/'


def _own_languages(chosen):
    return [name for name in chosen if name not in INCLUDED]


def build(shared):
    """Creates the App of this service. `shared` carries values that a later service needs."""
    languages = c.EXTRAS.get(OPTION['key'], 'eng').split(',')
    database = c.password(24)
    a = c.App(ID, LABEL, 'Files & documents', 'ghcr.io/paperless-ngx/paperless-ngx', 8000,
              ['./data:/usr/src/paperless/data', './media:/usr/src/paperless/media', './consume:/usr/src/paperless/consume',
               *(f'./languages/{name}.traineddata:{TESSDATA}{name}.traineddata:ro' for name in _own_languages(languages))],
              {'PAPERLESS_URL': 'https://paperless.__MLSK_DOMAIN__', 'PAPERLESS_SECRET_KEY': c.secret(), 'PAPERLESS_REDIS': 'redis://redis:6379',
               'PAPERLESS_DBENGINE': 'postgresql', 'PAPERLESS_DBHOST': 'db', 'PAPERLESS_DBPASS': database,
               'PAPERLESS_ADMIN_USER': c.ADMIN, 'PAPERLESS_ADMIN_PASSWORD': c.password(), 'PAPERLESS_ADMIN_MAIL': '__MLSK_LE_EMAIL__',
               'PAPERLESS_TIME_ZONE': c.TZ, 'PAPERLESS_OCR_LANGUAGE': '+'.join(languages),
               # The program of a scanner often adds text of its own to the PDF, without letters such as č. The usual mode would keep it; this one
               # reads the picture again. The text of a PDF that was never on paper stays.
               'PAPERLESS_OCR_MODE': 'redo',
               'PAPERLESS_TIKA_ENABLED': '1', 'PAPERLESS_TIKA_ENDPOINT': 'http://tika:9998', 'PAPERLESS_TIKA_GOTENBERG_ENDPOINT': 'http://gotenberg:3000',
               # What a scanner saves in the folder of a group gets the name of the group as a tag.
               'PAPERLESS_CONSUMER_RECURSIVE': 'true', 'PAPERLESS_CONSUMER_SUBDIRS_AS_TAGS': 'true',
               'PAPERLESS_TASK_WORKERS': '1', 'USERMAP_UID': str(c.USER_UID), 'USERMAP_GID': str(c.USER_GID)},
              login='Sign in with PAPERLESS_ADMIN_USER and PAPERLESS_ADMIN_PASSWORD from .env (they are also in Vaultwarden).',
              source='https://docs.paperless-ngx.com')
    app = a.compose['services']['app']
    app['healthcheck'] = {'start_period': f'{START_SECONDS}s'}
    app['depends_on'] = {'db': {'condition': 'service_healthy'}, 'redis': {'condition': 'service_healthy'}}
    a.dirs['languages'] = c.USER_UID
    a.smtp({'PAPERLESS_EMAIL_HOST': 'mailpit', 'PAPERLESS_EMAIL_PORT': '1025', 'PAPERLESS_EMAIL_FROM': c.EMAIL})
    # The helpers are reached only by Paperless. What's Up Docker stays on the versions that belong together: a newer PostgreSQL
    # cannot read the old data, and Paperless does not work with Tika 4 (dev/experiments/p10_paperless.sh).
    db = a.add('db', 'postgres', {'POSTGRES_DB': 'paperless', 'POSTGRES_USER': 'paperless', 'POSTGRES_PASSWORD': database},
               ['./postgres:/var/lib/postgresql'], uid=0, net=False)
    db['healthcheck'] = {'test': ['CMD-SHELL', 'pg_isready -U paperless -d paperless'], 'interval': '30s', 'timeout': '5s', 'retries': 5, 'start_period': '120s'}
    db['labels']['wud.tag.include'] = '^18$$'
    redis = a.add('redis', 'redis', net=False)
    redis['command'] = ['redis-server', '--save', '', '--appendonly', 'no']
    redis['healthcheck'] = {'test': ['CMD', 'redis-cli', 'ping'], 'interval': '30s', 'timeout': '5s', 'retries': 5, 'start_period': '60s'}
    exact = core_images.MODE == 'verified'  # with the latest versions the tag is only the series
    redis['labels']['wud.tag.include'] = r'^8\.\d+\.\d+$$' if exact else '^8$$'
    gotenberg = a.add('gotenberg', 'gotenberg/gotenberg', net=False)
    gotenberg['command'] = ['gotenberg', '--chromium-disable-javascript=true', '--chromium-allow-list=^file:///tmp/.*']
    gotenberg['labels']['wud.tag.include'] = r'^8\.\d+$$' if exact else '^8$$'
    a.add('tika', 'apache/tika', net=False)['labels']['wud.tag.include'] = r'^3\.\d+\.\d+\.\d+$$'


SCAN_WAITS = 3600


def watch(root, now, Reading):
    """A scan leaves its folder a few seconds after it arrived. One that stays was not taken."""
    waiting = []
    for path in (root / ID / 'consume').rglob('*'):
        try:
            if path.is_file() and not path.name.startswith('.') and now - path.stat().st_ctime > SCAN_WAITS:
                waiting.append(path.name)
        except OSError:
            continue  # taken at this moment
    if not waiting:
        return [Reading('scans', 'scans', 'Scans', 'ok', 'no scan is waiting')]
    waiting.sort()
    more = f' and {len(waiting) - 1} more' if len(waiting) > 1 else ''
    return [Reading('scans', 'scans', 'Scans', 'warning', f'Paperless has not taken {waiting[0]}{more} for an hour.', advice='Look at: mlsk logs paperless')]


def _inside(action, **values):
    """One step in the container. The request goes in through the input, so no password is in a list of processes."""
    import cli.base as base
    import people
    import accounts
    data = people.load(base.ROOT)
    names = {people.group_key(data['groups'], name): name for name in data['groups']}  # Paperless knows a group only by its name of today
    for holder, key in ((values.get('spec') or {}, 'groups'), (values, 'before')):
        if key in holder:
            renamed = [names.get(one, one) for one in holder[key]]
            values = {**values, 'spec': {**holder, key: renamed}} if key == 'groups' else {**values, key: renamed}
    request = {'action': action, 'was': {name: rights[people.WAS] for name, rights in data['groups'].items() if rights.get(people.WAS)}, 'admin': c.read_env(base.ROOT / ID / '.env')['PAPERLESS_ADMIN_USER'],
               'groups': {name: accounts.level(data, name, 'documents') for name in data['groups']}, **values}
    code = (Path(__file__).resolve().parents[1] / 'paperless_django.py').read_text(encoding='utf-8')
    done = subprocess.run(['docker', 'exec', '-i', '-u', f'{c.USER_UID}:{c.USER_GID}', '-w', '/usr/src/paperless/src', 'mlsk-' + ID, 'python3', '-c',
                           "import os, sys, django; sys.path.insert(0, '.'); os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'paperless.settings'); django.setup(); exec(sys.stdin.read())"],
                          input=f'import json\nREQUEST = json.loads({json.dumps(json.dumps(request))})\n' + code, capture_output=True, text=True)
    answer = next((line[7:] for line in done.stdout.splitlines() if line.startswith('ANSWER ')), None)
    if done.returncode or answer is None:
        raise RuntimeError('Paperless did not accept it: ' + ((done.stderr or done.stdout).strip().splitlines() or ['no reason was given'])[-1][:200])
    return json.loads(answer)


class Accounts:
    """The people of the list (accounts.py)."""

    def existing(self):
        return _inside('list')

    def prepare(self):
        """The groups with their rights, and who sees the scans."""
        _inside('rules')

    def create(self, user, spec, password):
        _inside('create', user=user, spec=spec, password=password)

    def open(self, user, password):
        _inside('open', user=user, password=password)

    def change(self, user, spec, before=()):
        _inside('change', user=user, spec=spec, before=list(before))

    def close(self, user):
        _inside('close', user=user)

    def delete(self, user, to=None):
        """With `to`, that person gets the documents. Without, they go to the trash of Paperless, which only the administrator can open."""
        _inside('delete', user=user, to=to)


def people_changed(root):
    """New groups and rights count at once, when accounts are in use."""
    import accounts
    if any(ID in entry.get('services', {}) for entry in accounts.load(root).values()):
        _inside('rules')


def before_start():
    """The files for the text recognition of the chosen languages, once. Paperless itself would fetch them again for every new container,
    and then it does not start without the internet."""
    import cli.base as base
    import yaml
    folder = base.ROOT / ID
    app = yaml.safe_load((folder / 'compose.yaml').read_text())['services']['app']
    wanted = [mount.split(':')[0].rsplit('/', 1)[1].partition('.')[0] for mount in app.get('volumes', []) if mount.startswith('./languages/')]
    missing = [name for name in wanted if not (folder / 'languages' / f'{name}.traineddata').is_file()]
    if not missing:
        return
    packages = ' '.join('tesseract-ocr-' + name.replace('_', '-') for name in missing)
    files = ' '.join(f'{TESSDATA}{name}.traineddata' for name in missing)
    with base.one_line('Downloading the languages of your documents', 'Downloaded the languages of your documents'):
        done = subprocess.run(['docker', 'run', '--rm', '--entrypoint', 'sh', '-v', f'{folder}/languages:/out', app['image'], '-c',
                               f'apt-get -qq update && apt-get -qq install -y {packages} && install -o {c.USER_UID} -g {c.USER_GID} -m 0644 {files} /out/'],
                              capture_output=True, text=True)
        if done.returncode:
            raise RuntimeError('The languages of the documents could not be downloaded. Check the internet connection, then try again.')
