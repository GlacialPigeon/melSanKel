"""The Telegram bot: connect, rotate, run."""
import contextlib, json, os, re, subprocess, sys, time
from pathlib import Path
from terminal_format import blank_line, columns, command_block as _commands, heading as _heading, status as _status
from terminal_format import output as print
import app_registry
import backup_settings
import changes_report
import bot_device
import history
import history_versions
import notify_history
import notify_mute
import backup_manager
import notifications
import telegram_bot
import telegram_setup
import vault_admin
import wud_selfupdate
import watch
import watch_settings
import wud_api
from interaction import ask
from system_command import quiet
import interaction
import cli.registry as registry
import cli.base as base
import cli.kuma as kuma
import cli.services as services
import cli.watching as watching

class BotSystem(telegram_bot.System):
    """What the Telegram bot may ask of the device. Actions start the same commands the owner would type."""

    MLSK='/usr/local/bin/mlsk'
    WUD_WAIT=15*60
    UPDATE_WAIT=10*60

    def __init__(self):
        self.host=watching.WatchHost()

    def _listed(self):
        """Core services and deployed user applications: what the bot may show and restart."""
        import app_registry
        return [a for a in base.apps() if a['always'] or (app_registry.is_user_app(a) and a['deployment']=='deployed')]

    def core_services(self):
        return [(a['slug'],a['name']) for a in self._listed()]

    def services(self):
        import final_summary
        live=set(base.run(['docker','ps','--format','{{.Names}}'],capture_output=True,text=True).stdout.split())
        return [(a['name'],final_summary.service_state(base.ROOT,a,live)) for a in self._listed()]

    def _backup_record(self):
        try:return json.loads((base.ROOT/'_lab/backup-result.json').read_text())
        except (OSError,ValueError):return {}

    def _backup_age(self):
        times=[t for t in self._backup_record().get('last_success',{}).values() if isinstance(t,(int,float))]
        return time.time()-max(times) if times else None

    def status(self):
        state=watch.load_state(base.ROOT)
        ctx=watch.Context(self.host,watch_settings.load(base.ROOT),state,self.host.clock(),readonly=True)
        readings=[]
        for function in (watch.check_disk_and_inodes,watch.check_memory,watch.check_temperature,watch.check_certificate):
            try:readings+=function(ctx)
            except Exception:pass
        rows=self.services()
        # The checks know only their own messages; the history has those of every command.
        sent=[row['time'] for row in self.history() if row['result']=='SENT'][:1]+([state['last_sent']] if state.get('last_sent') else [])
        return {**watch.facts(readings),'services_running':sum(1 for _,v in rows if str(v).upper()=='RUNNING'),'services_total':len(rows),
                'alerts':watch.open_alerts(state),'last_run':state.get('last_run'),'last_sent':max(sent,default=None),
                'backup_age':self._backup_age(),'backup_running':self.busy()}

    def backup_info(self):
        import backup_run
        record=self._backup_record()
        try:targets=', '.join(backup_settings.LABELS[n] for n in backup_settings.selected(backup_settings.load(base.ROOT/'_lab/backup-settings.json')))
        except (OSError,RuntimeError):targets=''
        return {'age':self._backup_age(),'targets':targets,'pause':backup_run.pause_estimate(record),'downtime':backup_run.downtimes(record),'running':self.busy()}

    def _wud(self):
        address,user,password=self.host._wud_login()
        if not address:raise wud_api.WudError("What's Up Docker is not running.")
        return address,user,password

    def updates(self):
        rows=wud_api.rows(wud_api.fetch(*self._wud()))
        for row in rows:row['self']=row['container'] in ('mlsk-wud','wud')
        return rows

    def check_updates(self):
        address,user,password=self._wud()
        try:wud_api.check_now(address,user,password)
        except wud_api.WudError as error:raise RuntimeError(str(error)) from None
        return self.updates()

    def watch_report(self):
        readings,_=watch.snapshot(self.host)
        return watching.answers(readings)

    def logs(self,slug):
        if slug not in {a['slug'] for a in self._listed()}:raise RuntimeError('There is no such service.')
        result=base.compose(slug,'logs','--no-color','--timestamps','--tail',str(bot_device.LOG_LINES),capture_output=True,text=True)
        return bot_device.trim_logs(bot_device.recent_lines((result.stdout or '')+(result.stderr or ''),time.strftime('%Y-%m-%d')))

    def apps(self):
        import app_registry,backup_selection
        rows=[];states=dict(self.services())
        for entry in self._listed():
            user=app_registry.is_user_app(entry)
            rows.append({'slug':entry['slug'],'name':entry['name'],'kind':'user' if user else 'core','state':states.get(entry['name'],'UNKNOWN'),
                         'url':entry.get('url') or '','deployment':entry.get('deployment') if user else '',
                         'backup':{'everything':'everything','partial':'all but some folders','nothing':'not included'}[backup_selection.mode(entry)] if user else ''})
        return rows

    def net(self):
        return bot_device.net_facts(self.host)

    def backup_sizes(self):
        return bot_device.backup_sizes(self._backup_record())

    def history(self):
        return notify_history.read(base.ROOT)

    @staticmethod
    def _pihole(ask,*values,**options):
        from catalogue import read_env
        address=notifications.container_address('mlsk-pihole',80)
        password=read_env(base.ROOT/'pihole/.env').get('FTLCONF_webserver_api_password','')
        try:return ask(address or '',password,*values,**options)
        except bot_device.PiholeError as error:raise RuntimeError(str(error)) from None

    def dns(self):return self._pihole(bot_device.pihole_stats)

    def blocking(self):return self._pihole(bot_device.pihole_blocking)

    def set_blocking(self,on,seconds=None):self._pihole(bot_device.pihole_blocking,change=(on,seconds))

    def recent_blocked(self):return self._pihole(bot_device.pihole_blocked)

    def allow_domain(self,domain):return self._pihole(bot_device.pihole_allow,domain)

    def signups_until(self):
        from catalogue import read_env
        if read_env(base.ROOT/'vaultwarden/.env').get('SIGNUPS_ALLOWED')=='false':return None
        return vault_admin.read_window(base.ROOT) or 0

    def mute_state(self):
        return notify_mute.active(base.ROOT)

    def set_mute(self,seconds,everything):
        notify_mute.start(base.ROOT,seconds,everything)

    def clear_mute(self):
        notify_mute.stop(base.ROOT)

    def busy(self):
        """The host checks do not count: they end in seconds and every command waits for them."""
        try:
            with backup_manager.operation_lock(checks=True,wait=0):return False
        except RuntimeError as error:return not getattr(error,'checks',False)

    @staticmethod
    def _result_line(text,ok):
        """The line with the result of a command: the last one with the mark for it, without the mark (the reply has its own). What
        stands below it, such as an address or the command for the next step, is for a terminal. Without a mark: the last line."""
        lines=[re.sub(r'\x1b\[[0-9;]*m','',line).strip() for line in (text or '').splitlines() if line.strip()]
        found=[line for line in lines if re.match(r'(?:✓|\[OK\]) ' if ok else r'(?:✗|!|\[X\]|\[!\]) ',line)] or [line for line in lines if not re.fullmatch(r'https?://\S+',line)] or lines
        if not found:return ''
        # `... Start it with:` and the command below it belong together.
        below=lines[lines.index(found[-1])+1:][:1] if found[-1].endswith(':') and not ok else []
        return ' '.join([re.sub(r'^(?:[✓✗!i]|\[(?:OK|X|!|i)\]) ','',found[-1]),*below])[:200]

    def _mlsk(self,args,timeout):
        # The command knows that the bot asked: the bot answers in the chat, so no second message goes there.
        try:result=subprocess.run([self.MLSK,*args],capture_output=True,text=True,timeout=timeout,env={**os.environ,'MLSK_ACTOR':'telegram-bot'})
        except (OSError,subprocess.TimeoutExpired) as error:return False,type(error).__name__
        ok=result.returncode==0
        return ok,self._result_line(result.stdout if ok else (result.stderr or result.stdout),ok)

    def run_backup(self):
        ok,text=self._mlsk(['backup','now'],4*3600)
        return ok,'The backup is finished.' if ok else text or 'The backup failed. See why: mlsk doctor'

    def run_restart(self,slug):
        if slug not in {a['slug'] for a in self._listed()}:return False,'There is no such service.'
        ok,text=self._mlsk(['restart',slug],600)
        text=re.sub(r' \(([^()]*)\)$',r' in \1',text) if ok else text  # the time it took; the reply ends with the time of day
        return ok,text or (app_registry.names(base.ROOT).get(slug,slug)+' was restarted.' if ok else 'It was not restarted. See why: mlsk logs '+slug)

    def _service_action(self,verb,slug,timeout,done):
        if slug not in {a['slug'] for a in self._listed()}:return False,'There is no such service.'
        ok,text=self._mlsk([verb,slug],timeout)
        text=re.sub(r'(?<! was) stopped$',' was stopped',re.sub(r' \([^()]*\)$','',text)) if ok else text
        return ok,text or (done if ok else f'It did not {verb}. See why: mlsk logs {slug}')

    def run_start(self,slug):return self._service_action('start',slug,600,app_registry.names(base.ROOT).get(slug,slug)+' was started.')

    def run_stop(self,slug):return self._service_action('stop',slug,600,app_registry.names(base.ROOT).get(slug,slug)+' was stopped.')

    def run_selftest(self):
        # Wide enough that every result stays on its line.
        try:result=subprocess.run([self.MLSK,'selftest'],capture_output=True,text=True,timeout=900,env={**os.environ,'COLUMNS':'1000'})
        except (OSError,subprocess.TimeoutExpired) as error:return False,type(error).__name__
        ok=result.returncode==0
        return ok,self._selftest_text(result.stdout or '') or self._result_line(result.stderr or result.stdout,ok) or 'The test did not run. See why: sudo mlsk selftest'

    @staticmethod
    def _selftest_text(output):
        """The number of tests, and only what failed or needs a look. Empty when the test did not come to its end."""
        import redact
        lines=[re.sub(r'\x1b\[[0-9;]*m','',line).strip() for line in output.splitlines()]
        total=next((found for found in (re.fullmatch(r'(\d+) passed(?:, (\d+) warnings?)?, (\d+) failed\.',line) for line in reversed(lines)) if found),None)
        if not total:return ''
        passed,warned,failed=(int(number or 0) for number in total.groups())
        if failed:first=f'{failed} of {passed+warned+failed} tests failed'
        elif warned:first=f'{passed} tests passed, {warned} '+('needs' if warned==1 else 'need')+' a look'
        else:return f'All {passed} tests passed'
        wrong=[re.sub(r'^\[X\]','✗',re.sub(r'^\[!\]','!',line)) for line in lines if re.match(r'(?:✗|!|\[X\]|\[!\]) ',line)]
        return redact.redact_secrets('\n'.join([first,*wrong]))[:1500]+'\nEvery test, on the server: sudo mlsk selftest --all'

    def run_reboot(self):
        try:subprocess.run(['shutdown','-r','+1','melSanKel: restart asked from Telegram'],check=True,capture_output=True,timeout=20)
        except (OSError,subprocess.SubprocessError) as error:return False,type(error).__name__
        return True,'The server restarts in one minute. To stop it: /cancel_reboot'

    def cancel_reboot(self):
        if not Path('/run/systemd/shutdown/scheduled').exists():return False,'No restart or shutdown is waiting.'
        try:subprocess.run(['shutdown','-c'],check=True,capture_output=True,timeout=20)
        except (OSError,subprocess.SubprocessError):return False,'It could not be cancelled. On the server: sudo shutdown -c'
        return True,'Cancelled, the server keeps running.'

    def open_signups(self,minutes):
        return self._mlsk(['vault','signups','open',str(minutes)],300)

    def close_signups(self):
        return self._mlsk(['vault','signups','close'],300)

    def _wait(self,done,seconds):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            time.sleep(10)
            if done():return True
        return False

    def run_update(self,row):
        address,user,password=self._wud()
        service=row['container'].removeprefix('mlsk-')
        history_versions.started(base.ROOT,service)
        try:ok,text=self._update_wud(address,user,password,row) if row.get('self') else self._update(address,user,password,row)
        finally:history_versions.look_quietly(base.ROOT)
        if not ok:history.add('service.not_updated',id=service,name=row['app'],to='' if row['kind']=='digest' else str(row['new'] or ''),ok=False)
        return ok,text

    @staticmethod
    def _update(address,user,password,row):
        try:wud_api.run_update(address,user,password,row['id'])
        except wud_api.WudError as error:return False,str(error)
        # WUD answers when the update is done (the call returns), and sends its own notice.
        return True,f"{row['app']} was updated: {wud_api.change(row)}."

    def _update_wud(self,address,user,password,row):
        before=wud_api.app_version(address,user,password)
        record=wud_selfupdate.load(base.ROOT)
        if record['version'] is None:wud_selfupdate.save(base.ROOT,{'version':before,'helper':(self.host.wud_helper() or (None,))[0]})
        try:wud_api.run_update(address,user,password,row['id'])
        except wud_api.WudError:pass  # WUD may close the call while it replaces itself; the result is read below
        outcome={}
        def finished():
            new_address=notifications.container_address('mlsk-wud',wud_api.PORT)
            if not new_address:return False
            record_now,message=wud_selfupdate.evaluate(wud_selfupdate.load(base.ROOT),wud_api.app_version(new_address,user,password),self.host.wud_helper())
            if message:
                wud_selfupdate.save(base.ROOT,record_now);outcome['message']=message
            return bool(message)
        if not self._wait(finished,self.WUD_WAIT):return False,"What's Up Docker did not answer for 15 minutes. See why: docker logs wud-self-update"
        message=outcome['message']
        try:notifications.notify(message['level'],message['title'],message['body'],strict=False)
        except (OSError,RuntimeError):pass
        return message['level']=='info',message['title']+('' if message['level']=='info' else '. '+message['body'])

def telegram_owner():
    record=notifications.telegram_record()
    if not record or record.get('user_id') is None or not record.get('token'):return None
    return record

def telegram_bot_run():
    """The service `melsankel-telegram` (as root): answers the one person who connected Telegram."""
    base.require_root()
    record=telegram_owner()
    if record is None:
        print('  Telegram is not connected. Run: mlsk telegram setup',file=sys.stderr);sys.exit(1)
    os.environ[history.ACTOR]='Telegram'  # also for the commands that the bot starts
    api=telegram_bot.Api(record['token'],notifications.telegram_request)
    telegram_bot.run(api,BotSystem(),{'user_id':record['user_id'],'chat_id':record['chat_id']},lambda:telegram_bot.settings(base.ROOT),log=lambda text:print(text,flush=True))

UNIT_TELEGRAM=Path('/etc/systemd/system/'+telegram_setup.SERVICE)

# 42.5 asks for ProtectHome=true as well; it is left out because `/backup_now` writes to the local backup folder, which is
# in the home folder by default (43.1).
TELEGRAM_UNIT=("[Unit]\nDescription=melSanKel Telegram bot\nAfter=network-online.target docker.service\nWants=network-online.target\n"
               "[Service]\nExecStart=/usr/local/bin/mlsk internal telegram-bot\nRestart=always\nRestartSec=10\n"
               "NoNewPrivileges=true\nPrivateTmp=true\nProtectSystem=full\n"
               "[Install]\nWantedBy=multi-user.target\n")

def _telegram_unit_write():
    import change_journal
    change_journal.before_file(str(UNIT_TELEGRAM))
    if not UNIT_TELEGRAM.exists() or UNIT_TELEGRAM.read_text()!=TELEGRAM_UNIT:
        UNIT_TELEGRAM.write_text(TELEGRAM_UNIT);UNIT_TELEGRAM.chmod(0o644)
    change_journal.after_file(str(UNIT_TELEGRAM))
    quiet(['systemctl','daemon-reload'])

def telegram_connect():
    if telegram_setup.service_installed() and telegram_setup.service_active() and os.geteuid()!=0:
        base.abort('The Telegram bot is on. Connecting Telegram again stops it for a moment, so it needs sudo.','sudo mlsk telegram setup')
    before=notifications.telegram_record()
    done=notifications.setup_telegram()
    # During the installation the next phases send the alerts to Telegram and say so once.
    installing=bool(os.environ.get('MLSK_PHASE'))
    if not done:
        if installing:raise interaction.Paused()
        blank_line();print('  Try again with:');blank_line();_commands(_again());sys.exit(3)
    if not installing:
        from phase_state import is_done
        record=notifications.telegram_record()
        moved,problems=record!=before,[]  # another bot, or the first one on a server that was installed without Telegram
        if moved:history.add('telegram.connected')
        if is_done('kuma-channels'):
            changed,problems=_hand_over(record,'the old bot' if before and moved else '',announce=not moved)
            if moved:
                if telegram_setup.service_installed() and telegram_bot.settings(base.ROOT)['enabled']:  # it was started again with the new record
                    if telegram_setup.service_active():changed.append('the bot')
                    else:_bot_is_silent(stop=False)
                _who_uses_it(changed)
            _still_to_do(problems)
        # Not while somebody still sends through it.
        if before and moved and not problems and telegram_setup.bot_id(record['token'])!=telegram_setup.bot_id(before['token']):
            blank_line();print('  The old bot gets no more messages. If you do not need it, delete it in @BotFather with /deletebot.')
            if not telegram_bot.settings(base.ROOT)['enabled']:blank_line()
        notifications.bot_hint()
    sys.exit(0)

def _again():
    return ('sudo ' if os.geteuid()==0 else '')+'mlsk telegram setup'

def _hand_over(record,old='',announce=False):
    """What's Up Docker and Uptime Kuma send through this connection (T4). `old`: what they keep when it fails, empty when they had
    none. `announce`: the connection is the same as before and is only set once more, so just the line of Uptime Kuma. Returns
    (who has it, [(what is wrong, commands)])."""
    changed,problems=[],[]
    keeps=f'keeps {old}' if old else 'does not send to Telegram yet'
    reason=lambda error:str(error).split('\n')[0].rstrip('.')+'.'
    try:
        with base.no_line("Updating What's Up Docker"):
            notifications.configure_wud();notifications.set_wud_telegram(record)
            # Also when the file was right already: an earlier try may have ended before the container was replaced.
            if services.is_running('wud'):base.compose('wud','up','-d','--pull','never')
        changed.append("What's Up Docker")
    except (RuntimeError,OSError,subprocess.CalledProcessError) as error:problems.append((f"What's Up Docker {keeps}: {reason(error)}",[_again()]))
    if services.is_running('uptime-kuma'):
        try:kuma.kuma_channels(replace=['melSanKel Telegram'],announce=announce);changed.append('Uptime Kuma')
        except (RuntimeError,OSError,subprocess.CalledProcessError) as error:problems.append((f'Uptime Kuma {keeps}: {reason(error)}',[_again()]))
    elif not announce:problems.append((f'Uptime Kuma is not running, so it {keeps}.',['mlsk start uptime-kuma',_again()]))
    return changed,problems

def _who_uses_it(changed):
    if changed:_status('',(', '.join(changed[:-1])+' and '+changed[-1] if len(changed)>1 else changed[0])+(' use' if len(changed)>1 else ' uses')+' it','success')

def _still_to_do(problems):
    for text,_ in problems:_status('',text,'warning')
    if problems:
        blank_line();print('  Try again with:');blank_line()
        _commands(*dict.fromkeys(command for _,commands in sorted(problems,key=lambda item:-len(item[1])) for command in commands));blank_line()

def telegram_rotate():
    """A new bot token in all four places (T4): the saved connection, the notices of WUD, Uptime Kuma and the bot."""
    base.require_root()
    saved=notifications.telegram_record()
    if not saved:base.abort('Telegram is not connected yet.','mlsk telegram setup')
    _heading('NEW TELEGRAM BOT TOKEN')
    print('  In Telegram, message @BotFather, send /revoke and choose your bot. It answers with a new token.')
    blank_line()
    while True:
        token=ask('New token',secret=True)
        try:record=telegram_setup.new_token(notifications.telegram_request,saved,token);break
        except (ValueError,RuntimeError) as error:_status('',str(error),'error')
    notifications.save_telegram(record)
    history.add('telegram.token')
    blank_line()
    _status('','The new token works and is saved','success')
    changed,problems=_hand_over(record,'the old token')
    if telegram_setup.service_installed() and telegram_bot.settings(base.ROOT)['enabled']:
        if telegram_setup.service_control('restart'):changed.append('the bot')
        else:_bot_is_silent(stop=False)
    _who_uses_it(changed)
    _still_to_do(problems)
    print('  The old token no longer works. A test message is in Telegram now.')

def telegram_bot_resume():
    """After a restore: the service of the bot, when the settings have it on. False when it is off or Telegram is not connected."""
    if not telegram_bot.settings(base.ROOT)['enabled'] or telegram_owner() is None:return False
    _telegram_unit_write()
    quiet(['systemctl','enable',telegram_setup.SERVICE]);quiet(['systemctl','restart',telegram_setup.SERVICE])
    return True

def telegram_bot_status(values,running):
    """What the three switches allow, and the next one that makes sense. The dangerous one is never suggested."""
    _heading('TELEGRAM BOT')
    if values['enabled'] and not running:
        _status('','The bot is on, but it does not run. Start it again with:','error')
        blank_line();_commands('sudo mlsk telegram bot enable');blank_line()
    dangerous='reboot, all updates at once, stopping Pi-hole and the proxy, asks twice'
    if values['danger'] and not values['actions']:dangerous+='. Works only while actions are on'
    columns([(f'{name:<10}  {"on" if values[key] else "off":<3}',text) for name,key,text in (
        ('Bot','enabled','answers commands in the chat, such as /status'),
        ('Actions','actions','backup, restart and updates, after a confirmation'),
        ('Dangerous','danger',dangerous))])
    if not values['enabled']:
        blank_line();print('  Alerts reach Telegram also without the bot. Turn it on with:')
        blank_line();_commands('sudo mlsk telegram bot enable')
    elif running and not values['actions']:
        blank_line();print('  Turn on actions with:')
        blank_line();_commands('sudo mlsk telegram bot actions enable')

def _bot_is_silent(stop=True):
    """The setting is saved, but the service of the bot does not run."""
    _status('','The bot does not run. See why with:','error')
    blank_line();_commands('sudo journalctl -n 30 -u '+telegram_setup.SERVICE);blank_line()
    if stop:raise SystemExit(1)

def _actions_hint(values):
    if values['actions']:return
    print('  Turn on actions with:')
    blank_line();_commands('sudo mlsk telegram bot actions enable')

def telegram_bot_command(args):
    """mlsk telegram bot enable|disable|status and mlsk telegram bot actions enable|disable."""
    action=args[0] if args else ''
    if action=='status' and len(args)==1:
        telegram_bot_status(telegram_bot.settings(base.ROOT),telegram_setup.service_installed() and telegram_setup.service_active())
        return
    base.require_root()
    values=telegram_bot.settings(base.ROOT)
    running=lambda:telegram_setup.service_installed() and telegram_setup.service_active()
    if action=='enable' and len(args)==1:
        record=telegram_owner()
        if record and values['enabled'] and running():
            _status('','The Telegram bot is on already. Send /help to it.','info')
            _actions_hint(values)
            return
        if record is None:
            print('  Telegram is not connected to you yet. Connecting it first.')
            if not notifications.setup_telegram():sys.exit(3)
            record=telegram_owner()
        _telegram_unit_write()
        values['enabled']=True;telegram_bot.save_settings(base.ROOT,values)
        quiet(['systemctl','enable',telegram_setup.SERVICE])
        if not telegram_setup.service_control('restart'):_bot_is_silent()
        try:
            telegram_bot.Api(record['token'],notifications.telegram_request).set_commands(telegram_bot.menu(values['actions'],values['danger']))
        except (RuntimeError,ValueError):pass
        _status('','The Telegram bot is on. Send /help to it.','success')
        _actions_hint(values)
    elif action=='disable' and len(args)==1:
        if not values['enabled'] and not running():
            _status('','The Telegram bot was off already.','info');return
        values['enabled']=False;telegram_bot.save_settings(base.ROOT,values)
        if telegram_setup.service_installed():telegram_setup.service_off()
        record=telegram_owner()
        if record:
            try:telegram_bot.Api(record['token'],notifications.telegram_request).set_commands([])
            except (RuntimeError,ValueError):pass
        _status('','The Telegram bot is off. Notifications keep coming.','success')
    elif action=='actions' and len(args)==2 and args[1] in ('enable','disable'):
        if values['actions']==(args[1]=='enable') and (not values['enabled'] or running()):
            _status('','Actions through the bot '+('are on already.' if values['actions'] else 'were off already.'),'info');return
        values['actions']=args[1]=='enable';telegram_bot.save_settings(base.ROOT,values)
        # A running bot reads its settings in every round, so it is not restarted.
        runs=not values['enabled'] or telegram_setup.service_active() or telegram_setup.service_control('restart')
        _status('','Actions through the bot are '+('on. Every action asks for a confirmation.' if values['actions'] else 'off.'),'success')
        if not runs:_bot_is_silent()
    elif action=='danger' and len(args)==2 and args[1] in ('enable','disable'):
        if values['danger']==(args[1]=='enable') and (not values['enabled'] or running()):
            _status('','Dangerous actions through the bot '+('are on already.' if values['danger'] else 'were off already.'),'info');return
        values['danger']=args[1]=='enable';telegram_bot.save_settings(base.ROOT,values)
        # A running bot reads its settings in every round, so it is not restarted.
        runs=not values['enabled'] or telegram_setup.service_active() or telegram_setup.service_control('restart')
        _status('','Dangerous actions through the bot are '+('on. Each one asks twice.' if values['danger'] else 'off.'),'success')
        if values['danger'] and not values['actions']:print('  They work only while actions are on as well. Turn those on with:');blank_line();_commands('sudo mlsk telegram bot actions enable')
        if not runs:_bot_is_silent()
    else:
        base.abort('Use one of:','mlsk telegram bot enable','mlsk telegram bot disable','mlsk telegram bot status','mlsk telegram bot actions enable','mlsk telegram bot actions disable','mlsk telegram bot danger enable','mlsk telegram bot danger disable')

def telegram_command(args):
    if args==['setup']:telegram_connect()
    elif args==['rotate']:telegram_rotate()
    elif args[:1]==['bot']:
        telegram_bot_command(args[1:])
        with contextlib.suppress(OSError,RuntimeError,ValueError,KeyError):changes_report.again(base.load_setup())  # what it may do is in that file
    else:base.abort('Use one of:','mlsk telegram setup','mlsk telegram rotate','mlsk telegram bot enable|disable|status','mlsk telegram bot actions enable|disable','mlsk telegram bot danger enable|disable')

def _setup_telegram(q):
    q.add_argument('args', nargs='*')

@registry.command('telegram',also=('bot',),setup=_setup_telegram, rows=[('NOTIFICATIONS AND CHECKS', 400, 'mlsk telegram setup', 'Connect Telegram with a link and a one-time code, or change to another bot'), ('NOTIFICATIONS AND CHECKS', 410, 'sudo mlsk telegram rotate', 'Put a new bot token everywhere after /revoke in BotFather'), ('NOTIFICATIONS AND CHECKS', 420, 'sudo mlsk telegram bot enable|disable', 'Turn the Telegram bot (commands in a chat with the bot) on or off'), ('NOTIFICATIONS AND CHECKS', 430, 'sudo mlsk telegram bot actions enable|disable', 'Let the bot start a backup, a restart or an update after a confirmation'), ('NOTIFICATIONS AND CHECKS', 435, 'sudo mlsk telegram bot danger enable|disable', 'Let the bot also reboot the device or stop Pi-hole and the proxy (each asks twice)'), ('NOTIFICATIONS AND CHECKS', 440, 'mlsk telegram bot status', 'Show whether the bot, its actions and the dangerous ones are on')])
def _run_telegram(a):
    telegram_command(a.args)

@registry.command('telegram-bot', internal=True)
def _run_telegram_bot(a):
    telegram_bot_run()
