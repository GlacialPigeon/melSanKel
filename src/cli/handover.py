"""mlsk handover: one page for the person who gets the server. There is no password, key or token on it."""
import json
from terminal_format import blank_line, columns, format_time, heading, output as print
import accounts
import app_registry
import backup_manager
import backup_settings
import people
import plugins
import release
import setup_config
import cli.base as base
import cli.registry as registry

LINE='_'*40

def _addresses():
    """What people sign in to every day: the services with their accounts, then the own applications. No page for the administration."""
    entries={entry['slug']:entry for entry in base.apps()}
    slugs=[*(module.ID for module in accounts.with_accounts(entries)),accounts.VAULT]
    own=[entry for entry in entries.values() if app_registry.is_user_app(entry) and entry['deployment']=='deployed']
    return [(entry['name'],entry['url'].rstrip('/')) for entry in [*(entries[slug] for slug in slugs if slug in entries),*own] if entry.get('url')]

def _people():
    return [(person['name'],', '.join([*person['roles'],*person['groups']])) for person in people.load(base.ROOT)['people']]

def _place(name,data):
    """Where to find the backups, for somebody who has never seen this server."""
    try:return backup_manager.location(name,folder=base.ROOT,data=data)
    except (OSError,ValueError,RuntimeError,KeyError):return 'melSanKel_backups'

def _backups():
    """The rows, or nothing when there are no backups."""
    try:data=backup_settings.load(base.ROOT/'_lab/backup-settings.json')
    except OSError:return []
    chosen=backup_settings.selected(data)
    if not chosen:return []
    try:times=json.loads((base.ROOT/'_lab/backup-result.json').read_text()).get('last_success',{})
    except (OSError,ValueError):times={}
    last=max((times[name] for name in chosen if isinstance(times.get(name),(int,float))),default=None)
    installed={entry['slug'] for entry in base.apps()}
    left_out=[module.KEEPS for module in plugins.load('services') if module.ID in installed and hasattr(module,'NOT_IN_BACKUP')]
    return [('When',backup_settings.when(data['schedule'])),*((backup_settings.LABELS[name],_place(name,data)) for name in chosen),
            ('Last one',format_time(last)+', checked' if last else 'none yet'),*(('Not included','the '+what) for what in left_out)]

def _part(title,rows=()):
    blank_line();print('  '+title)
    if rows:columns(rows,indent='    ')

def show():
    config=setup_config.load();system,domain=config['system'],config['domain']
    heading('HANDOVER')
    print('  Addresses');columns(_addresses(),indent='    ')
    listed,backups=_people(),_backups()
    if listed:_part('People',listed)
    if not backups:
        _part('Backups');print('    There are none. When the server breaks, everything is lost.')
        print('    Set them up with: mlsk backup configure')
    else:
        _part('Backups',backups)
        _part('Recovery key')
        print('    Without it nobody can open the backups. Write down who has it:');blank_line();print('    '+LINE)
        _part('When the server breaks')
        print(f"    1. Install {system['os_id'].capitalize()} {system['os_version']} on a new device")
        print('    2. Get melSanKel and start the restore:')
        print(f'       git clone {release.REPOSITORY}.git')
        print(f"       cd {release.REPOSITORY.rsplit('/',1)[-1]} && bash install.sh restore")
        print('    3. Enter the recovery key')
        blank_line();print('    The file RESTORE.txt beside the backups has every step.')
    if getattr(setup_config.provider_of(config),'RENEWED',False):
        blank_line();print(f"  The domain {domain['name']} has to be renewed every year at your provider.")

@registry.command('handover',rows=[('ACCOUNTS AND SERVICES',377,'mlsk handover','One page for the person who gets the server: addresses, people, backups. No passwords')])
def _run_handover(a):
    try:show()
    except people.Problems as problems:base.abort(problems.found[0]+'. Correct the list:','mlsk people edit')
