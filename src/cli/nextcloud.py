"""mlsk nextcloud: one major version up. What's Up Docker takes care of the smaller updates."""
import json, shutil, subprocess, sys
from terminal_format import blank_line, heading as _heading, status as _status
from terminal_format import output as print
import backup_changes
import backup_manager
import backup_session
import core_images
import history
import history_versions
import interaction
import nextcloud_upgrade as steps
import plugins
import cli.registry as registry
import cli.base as base
import cli.services as services

SERVICE=steps.SERVICE

def _module():return plugins.get('services',SERVICE)

def _version():
    status=json.loads(_module().occ('status','--output=json').splitlines()[-1])
    return int(status['versionstring'].split('.')[0]),status

class Host:
    def stop(self):base.compose(SERVICE,'down')
    def start(self):
        module=_module()
        base.compose(SERVICE,'up','-d','--wait','--wait-timeout',str(module.START_SECONDS),'--pull','never')
    def works(self,major):
        """The shared folders need their app, and that one can be late for a new version."""
        found,status=_version()
        if found!=major or status.get('maintenance') or status.get('needsDbUpgrade'):return 'the new version does not run'
        module=_module()
        if module.FOLDERS_APP not in json.loads(module.occ('app:list','--output=json').splitlines()[-1])['enabled']:return 'the shared folders do not work with the new version yet'
        module.occ('db:add-missing-indices')
        return ''

def _back_up():
    """The usual copy of the changes, when backups are set up. It has to reach at least one place."""
    names=backup_manager.selected()
    if not names:return
    backup_changes.ensure_password(base.ROOT/'_lab')
    run=backup_changes.Run(names,backup_session.new_stamp())
    run.ahead([SERVICE])
    base.compose(SERVICE,'stop')
    run.finish([SERVICE])
    if len(run.errors)==len(names):
        base.compose(SERVICE,'start')
        raise RuntimeError('The backup did not work, so nothing was upgraded: '+next(iter(run.errors.values())))

def upgrade():
    base.require_root()
    if not (base.ROOT/SERVICE/'compose.yaml').is_file() or SERVICE not in {app['slug'] for app in base.apps()}:base.abort('Nextcloud is not installed. Add it with:','sudo mlsk extra add nextcloud')
    if not services.is_running(SERVICE):base.abort('Nextcloud is not running. Start it first:','mlsk start nextcloud')
    current,_=_version()
    image=steps.next_version(current)
    if not image:
        _status('',f'Nextcloud {current} is the newest version','success');return
    major=current+1
    _heading('UPGRADE NEXTCLOUD')
    print(f'  Nextcloud {current} can be upgraded to {major}.')
    blank_line()
    print('  A backup of it is made first. Nextcloud is away for a few minutes.')
    blank_line();print('  [1] Upgrade');print('  [2] Cancel');blank_line()
    if interaction.choice(('1','2'))=='2':
        blank_line();print('  Nothing was changed.');return
    blank_line()
    needed=steps.size_aside(base.ROOT/SERVICE)+4*1024**3  # the copy, and the new image
    if min(shutil.disk_usage(place).free for place in ('/',base.ROOT))<needed:raise RuntimeError('There is not enough free disk space for the upgrade.')
    wanted=steps.reference(image,major,core_images.MODE)
    with backup_manager.operation_lock():
        base.task(['docker','pull','--platform',services.catalogue.PLATFORM,wanted],f'Downloading Nextcloud {major}',f'Downloaded Nextcloud {major}')
        _back_up()
        history_versions.started(base.ROOT,SERVICE)
        try:steps.run(base.ROOT,wanted,major,Host())
        except steps.Failed as error:
            history.add('service.not_updated',id=SERVICE,name='Nextcloud',to=str(major),ok=False)
            _status('',f'The upgrade did not work. Nextcloud {current} is back, with all files.','error',file=sys.stderr)
            print('  Reason: '+str(error))
            raise SystemExit(1) from None
        import change_journal
        try:change_journal.reseal_managed_dir(str(base.ROOT/SERVICE))
        except (OSError,ValueError):pass  # an installation in another folder has no record
    history_versions.look_quietly(base.ROOT)
    _status('',f'Nextcloud is upgraded to {major}','success')

@registry.command('nextcloud', docker=True, setup=lambda q: q.add_argument('action',choices=['upgrade']), rows=[('ACCOUNTS AND SERVICES', 348, 'sudo mlsk nextcloud upgrade', 'The next major version of Nextcloud, with a backup first')])
def _run_nextcloud(a):
    base.require_root()
    if not sys.stdin.isatty():base.abort('Run this in an interactive terminal:','sudo mlsk nextcloud upgrade')
    try:upgrade()
    except subprocess.CalledProcessError:base.abort('That did not work. The log says why:','mlsk logs nextcloud')
    except RuntimeError as error:base.abort(str(error))
