"""Your own applications from a folder: `bash install.sh --apps DIR` and `mlsk app apply DIR`.

Every sub-folder of DIR is one application: `compose.yaml`, its `.env` and other files, and an optional
`melsankel.yaml` with the settings below. The applications are installed one after the other, by
`order:` and then by folder name. A failure of one never stops the others. An application that is
installed already is skipped, so the same command can be run again. The original files are copied,
never changed.

melsankel.yaml (all keys are optional):

    name: Paperless            # shown name (default: the folder name)
    slug: paperless            # identifier (default: the folder name)
    service: web               # the Compose service with the web page; with `port` it gets an address
    port: 8000
    subdomain: docs            # default: the slug
    group: Documents           # its group on Homepage (default: Applications)
    icon: paperless-ngx        # its icon there, a name from dashboardicons.com (default: a plain one)
    description: Documents     # the line below its name there (default: none)
    order: 10                  # smaller numbers first (default 100)
    accept_findings:           # findings of the dependency check that you have read and accept
      - "web: uses volumes"
      - "web: runs privileged (high risk)"   # a finding marked (high risk) must be named exactly
    integrations:              # npm, dns, https, homepage, kuma, notifications, wud: true or false
      wud: false
    backup:                    # the full backup (default: everything in the application folder)
      include: true            # false: the application is not in the backup at all
      exclude:                 # folders left out, relative to the application folder (no .., no wildcards)
        - downloads
        - cache

An application with a finding that is not listed in `accept_findings` is not started and not saved. Add the finding
to the list and apply the folder again.
"""
from __future__ import annotations

from pathlib import Path

import app_risk
from app_manifest import description_problem, group_problem, icon_name, icon_problem
from terminal_format import blank_line, heading, output as print, table

KNOWN = {'name', 'slug', 'service', 'port', 'subdomain', 'group', 'icon', 'description', 'order', 'accept_findings', 'integrations', 'backup'}
SPEC_FILE = 'melsankel.yaml'
COMPOSE_FILE = 'compose.yaml'


class FolderError(ValueError):
    """The folder or one of its settings cannot be used."""


class FolderApp:
    def __init__(self, path, spec):
        self.path = Path(path)
        self.name = spec.get('name') or self.path.name
        self.slug = spec.get('slug') or self.path.name
        self.service = spec.get('service')
        self.port = spec.get('port')
        self.subdomain = spec.get('subdomain')
        self.homepage = {key: icon_name(spec[key]) if key == 'icon' else spec[key] for key in ('group', 'icon', 'description') if key in spec}
        self.order = spec.get('order', 100)
        self.accept = list(spec.get('accept_findings') or [])
        self.integrations = dict(spec.get('integrations') or {})
        backup = spec.get('backup') or {}
        if backup.get('include') is False:
            self.integrations['backup'] = False
        self.integrations = self.integrations or None
        import backup_selection
        self.backup_exclude = backup_selection.validate_exclude(backup.get('exclude'))

    @property
    def compose(self):
        return self.path / COMPOSE_FILE


def read_spec(folder):
    """The settings of one application folder, checked. An absent file means no settings."""
    path = Path(folder) / SPEC_FILE
    if path.is_symlink():
        raise FolderError(f'{SPEC_FILE} must not be a link.')
    if not path.exists():
        return {}
    import yaml
    try:
        data = yaml.safe_load(path.read_text(encoding='utf-8'))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as error:
        raise FolderError(f'{SPEC_FILE} cannot be read: {error}') from None
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise FolderError(f'{SPEC_FILE} must hold key: value lines.')
    unknown = sorted(set(data) - KNOWN)
    if unknown:
        raise FolderError(f'{SPEC_FILE}: unknown keys: ' + ', '.join(unknown) + '. Known keys: ' + ', '.join(sorted(KNOWN)) + '.')
    for key in ('name', 'slug', 'service', 'subdomain', 'group', 'icon', 'description'):
        if key in data and (not isinstance(data[key], str) or not data[key].strip()):
            raise FolderError(f'{SPEC_FILE}: {key} must be a text.')
    for key, problem in (('group', group_problem), ('icon', lambda value: icon_problem(icon_name(value))), ('description', description_problem)):
        if key in data and problem(data[key]):
            raise FolderError(f'{SPEC_FILE}: {key}: {problem(data[key])}.')
    for key in ('port', 'order'):
        if key in data and (isinstance(data[key], bool) or not isinstance(data[key], int)):
            raise FolderError(f'{SPEC_FILE}: {key} must be a whole number.')
    if (data.get('service') is None) != (data.get('port') is None):
        raise FolderError(f'{SPEC_FILE}: service and port are given together, or both left out.')
    accept = data.get('accept_findings', [])
    if not isinstance(accept, list) or any(not isinstance(item, str) for item in accept):
        raise FolderError(f'{SPEC_FILE}: accept_findings must be a list of texts.')
    if 'integrations' in data and not isinstance(data['integrations'], dict):
        raise FolderError(f'{SPEC_FILE}: integrations must be a mapping of name: true or false.')
    if 'backup' in data:
        check_backup(data['backup'], data.get('integrations') or {})
    return data


def check_backup(section, integrations):
    """The `backup:` section: include (true or false) and exclude (a list of folders)."""
    import backup_selection
    if section is None:
        return
    if not isinstance(section, dict):
        raise FolderError(f'{SPEC_FILE}: backup must hold include: and exclude:.')
    unknown = sorted(set(section) - {'include', 'exclude'})
    if unknown:
        raise FolderError(f'{SPEC_FILE}: backup: unknown keys: ' + ', '.join(unknown) + '. Known keys: exclude, include.')
    if 'include' in section and not isinstance(section['include'], bool):
        raise FolderError(f'{SPEC_FILE}: backup.include must be true or false.')
    try:
        paths = backup_selection.validate_exclude(section.get('exclude'))
    except backup_selection.SelectionError as error:
        raise FolderError(f'{SPEC_FILE}: {error}') from None
    if paths and (section.get('include') is False or integrations.get('backup') is False):
        raise FolderError(f'{SPEC_FILE}: backup.exclude cannot be used when the application is not in the backup.')


def discover(folder):
    """The application folders in the order they are installed: `order:`, then the name. Returns (apps, problems)."""
    root = Path(folder)
    if not root.is_dir() or root.is_symlink():
        raise FolderError(f'There is no folder {root}.')
    apps, problems = [], []
    for child in sorted(root.iterdir(), key=lambda item: item.name):
        if child.name.startswith('.') or not child.is_dir():
            continue
        try:
            if child.is_symlink():
                raise FolderError('a link is not accepted as an application folder.')
            if not (child / COMPOSE_FILE).is_file() or (child / COMPOSE_FILE).is_symlink():
                raise FolderError(f'{COMPOSE_FILE} is missing.')
            apps.append(FolderApp(child, read_spec(child)))
        except FolderError as error:
            problems.append({'app': child.name, 'status': 'failed', 'reason': str(error)})
    apps.sort(key=lambda item: (item.order, item.path.name))
    return apps, problems


def apply(folder, *, state_of, preflight, create, prepare, deploy):
    """Install every application of the folder. Returns one result per application.

    `state_of(slug)` is None, 'saved', 'prepared' or 'deployed'. `preflight(compose_path)` returns the
    findings and blockers of the dependency check. `create(app, accept_review)` saves the draft,
    `prepare(app)` prepares the project folder, `deploy(app)` starts it and returns a short address text.
    Each may raise; the text of the error becomes the reason.
    """
    apps, results = discover(folder)
    seen = set()
    for app in apps:
        outcome = {'app': app.path.name, 'slug': app.slug}
        results.append(outcome)
        try:
            if app.slug in seen:
                raise FolderError('the identifier ' + app.slug + ' is used by two folders.')
            seen.add(app.slug)
            state = state_of(app.slug)
            if state == 'deployed':
                outcome.update(status='skipped', reason='it is installed already')
                continue
            checked = preflight(app.compose)
            if checked['blockers']:
                raise FolderError('the folder is not complete: ' + '; '.join(checked['blockers']))
            missing = [item for item in checked['findings'] if item not in app.accept]
            if missing:  # nothing is saved, so the next run starts it as soon as they are accepted
                outcome.update(status='prepared', findings=missing)
                continue
            if state is None:
                create(app, True)
            if state in (None, 'saved'):
                prepare(app)
            outcome.update(status='installed', address=deploy(app) or '')
        except Exception as error:  # one application never stops the others
            outcome.update(status='failed', reason=str(error) or type(error).__name__, lines=[line for line in getattr(error, 'reason', list)() if line])
    return results


STATES = (('failed', 'FAILED'), ('prepared', 'NOT STARTED'), ('installed', 'OK'), ('skipped', 'SKIPPED'))


def show(results):
    """One line per application, what needs the person first."""
    heading('APPLICATIONS')
    if not results:
        print('  There is no application in this folder. Each one needs a folder of its own with a compose.yaml.')
        return
    rows = []
    for status_, word in STATES:
        for item in results:
            if item['status'] != status_:
                continue
            texts = item.get('findings') or item.get('lines') or [item.get('address') or item.get('reason') or '']
            rows += [(word, item['app'], texts[0]), *(('', '', text) for text in texts[1:])]
    table(rows)
    waiting = [item for item in results if item.get('findings')]
    if waiting:
        blank_line()
        print('  To start ' + ', '.join(item['app'] for item in waiting) + ', read the lines beside it and copy them word for word into accept_findings '
              f'in its {SPEC_FILE}.')
        if any(app_risk.high(item['findings']) for item in waiting):
            print('  A line that ends with (high risk) can control the whole server. Accept it only if you fully trust the application.')


def exit_code(results):
    """0 when every application is installed or was installed before, 2 when one failed or was left prepared."""
    return 0 if all(item['status'] in ('installed', 'skipped') for item in results) else 2
