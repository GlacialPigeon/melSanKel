"""mlsk status: the state of the server on one page."""
import datetime, json, subprocess, time
from terminal_format import Progress, blank_line, columns, heading, status as _status
import app_registry
import backup_settings
import disk_forecast
import server_status
import vault_sync
import watch
import wud_api
import cli.registry as registry
import cli.base as base
import cli.services as services
from terminal_format import format_time

def _day(seconds):return datetime.datetime.fromtimestamp(seconds).strftime('%Y-%m-%d')

def _together(names):return ' and '.join(names) if len(names)<3 else ', '.join(names[:-1])+' and '+names[-1]

def _disk(place):
    return f"{place['used_percent']}% full, {watch._gib(place['free_bytes'])} free"+(f", full in {disk_forecast.in_words(place['full_in_days'])}" if place['soon'] else '')

def _backup(saved,names):
    if not saved['destinations']:return ['not set up: mlsk backup configure']
    if not saved['made']:return ['none yet: sudo mlsk backup now']
    done=[backup_settings.spoken(place['id']) for place in saved['destinations'] if place['result']=='done']
    rows=[('made',format_time(saved['made'])+(', '+_together(done) if done else ''))]
    rows+=[('not copied',f"to the {backup_settings.spoken(place['id'])}, last time "+(format_time(place['made']) if place['made'] else 'never'))
           for place in saved['destinations'] if place['result']!='done']
    rows+=[('without',names.get(slug,slug)+', '+why.rstrip('.')) for slug,why in sorted(saved['left_out'].items())]
    rows.append(('checked',_day(saved['checked'])+('' if saved['whole'] else ', not everything was whole') if saved['checked'] else 'not yet, it runs by itself'))
    rows.append(('opened as test',_day(saved['opened']) if saved['opened'] else 'never: sudo mlsk backup test'))
    return [f'{name:<16}{text}' for name,text in rows]

def _updates(number):
    if number is None:return "not known, What's Up Docker does not answer"
    return 'none' if not number else f"{number} {'is' if number==1 else 'are'} available: mlsk updates"

def show(as_json=False):
    import contextlib
    import final_summary
    apps=[app for app in base.apps() if app['always'] or (app_registry.is_user_app(app) and app['deployment']=='deployed')]
    host,state=watch.Host(base.ROOT),watch.load_state(base.ROOT)
    with contextlib.nullcontext() if as_json else Progress('Looking at the server') as progress:
        try:states=final_summary.service_states(base.ROOT,apps)
        except (OSError,subprocess.CalledProcessError):states={app['slug']:'ERROR' for app in apps}
        try:number=len(services.update_items())
        except (OSError,wud_api.WudError):number=None
        if progress:progress.clear()
    places,saved,alerts=server_status.disks(host,state),server_status.backup(base.ROOT),server_status.open_alerts(state)
    if as_json:
        import builtins
        builtins.print(json.dumps(server_status.data(states,places,saved,number,alerts,state.get('last_run'),time.time()),indent=2));return
    names=app_registry.names(base.ROOT)
    running=sum(found=='RUNNING' for found in states.values())
    heading('STATUS')
    disks=[('Disk' if len(places)==1 else {'system':'System disk','data':'Data disk','backup':'Backup disk'}[place['id']],_disk(place)) for place in places]
    first,*more=_backup(saved,names)
    columns([('Services',f'All {len(states)} are running' if running==len(states) else f'{running} of {len(states)} are running'),*disks,
             ('Backup',first),*((' ',line) for line in more),('Updates',_updates(number))])
    blank_line()
    stopped=[slug for slug,found in states.items() if found=='STOPPED']
    wrong=[(f'{names.get(slug,slug)} is not running. Look at: mlsk logs {slug}','warning') for slug in stopped]
    wrong+=[(text+' '+', '.join(commands),'warning') for text,commands in
            final_summary.service_reasons(base.ROOT,states,[slug for slug in states if slug not in stopped])]
    wrong+=[(f'{watch.alert_heading(key,level)}. '+detail.replace('\n',' '),{'critical':'error'}.get(level,'warning')) for key,level,_,detail in alerts if key!='vault-logins']
    unsaved=vault_sync.not_saved(base.ROOT,names)  # said at once, the checks wait an hour with it
    if unsaved:wrong.append(('New passwords are not in Vaultwarden yet: '+', '.join(unsaved)+'. Save them: mlsk vault sync','warning'))
    if not server_status.checks_run(state,time.time()):
        wrong.append(('The checks of the server do not run. Look at: mlsk doctor','warning') if state.get('last_run') else
                     ('The checks of the server have not run yet. They start ten minutes after the installation','info'))
    for text,kind in wrong:_status('',text,kind)
    if not wrong:_status('','All checks are fine','success')

def _setup_status(q):
    q.add_argument('--json',action='store_true')

@registry.command('status',also=('state','health'),docker=True,setup=_setup_status,rows=[('GET STARTED',25,'mlsk status','The state of the server on one page: services, disk, backup, updates (--json: for another program)')])
def _run_status(a):
    show(a.json)
