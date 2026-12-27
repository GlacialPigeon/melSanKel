"""mlsk config."""
import difflib, subprocess
from terminal_format import blank_line, color, columns, heading as _heading, status as _status
from terminal_format import output as print
import backup_manager
import history
import watch_settings
import cli.registry as registry
import cli.base as base

def _config_values():
    """The settings of the checks, with the upstream DNS read from Pi-hole's own settings (the truth)."""
    values=watch_settings.load(base.ROOT)
    import final_summary
    values['dns.upstream']=final_summary.pihole_upstream(base.ROOT).replace(';',',')
    return values

def config_show():
    """The limits as a table: the row and the column together are the name of the setting. The others by subject, one value per line."""
    values=_config_values()
    shown={key:(value,'*' if changed else '',text) for key,value,text,changed in watch_settings.rows(values)}
    parts=('warning','critical','recover')
    _heading('LIMITS')
    table=[('SETTING',*(part.upper() for part in parts),'WHAT IS CHECKED')]
    for name,(unit,what) in watch_settings.LIMITS.items():
        cells=[shown.pop(f'{name}.{part}',None) for part in parts]
        table.append((name,*(f'{cell[0]} {unit}{cell[1]}' if cell else '-' for cell in cells),what))
    widths=[max(len(row[index]) for row in table)+2 for index in range(4)]
    for row in table:print('  '+(''.join(cell.ljust(width) for cell,width in zip(row,widths))+row[4]).rstrip())
    blank_line()
    columns([(title.ljust(widths[0]-2),text) for title,text in (
        ('WARNING','you get a message'),('CRITICAL','you get an urgent message'),('RECOVER','the problem counts as solved'))])
    _heading('OTHER SETTINGS')
    width=max(len(key) for key in shown)
    for title,keys in watch_settings.GROUPS:
        blank_line()
        print('  '+title)
        lines={key:(value+mark).split(',') for key,(value,mark,_) in ((key,shown[key]) for key in keys)}
        wide=max(5,*(len(line) for part in lines.values() for line in part))
        for key,(first,*more) in lines.items():
            print(f'    {key:{width}}  {first:{wide}}  {shown[key][2]}')
            for line in more:print(f'    {"":{width}}  {line}')
    _heading('CHANGE A SETTING')
    columns([(color('sudo mlsk config set disk.warning 85','cyan'),'a new value'),(color('sudo mlsk config set disk.warning default','cyan'),'back to the default')])
    if any(changed for *_,changed in watch_settings.rows(values)):
        blank_line()
        print('  * is a value you changed.')

def _said(key,value):
    """A value with its unit: `85 %`, `14 days`."""
    unit=watch_settings.LIMITS.get(key.split('.')[0],('',))[0] if key.split('.')[-1] in ('warning','critical','recover') else ''
    return (str(value)+' '+unit).rstrip()

def config_set(key,text):
    base.require_root()
    values=_config_values()
    if key not in watch_settings.SETTINGS:
        near=difflib.get_close_matches(key.lower(),list(watch_settings.SETTINGS),n=1,cutoff=0.6)
        base.abort("There is no setting '"+key+"'."+(' Did you mean '+near[0]+'?' if near else '')+' All settings:','mlsk config show')
    default=text.strip().lower()=='default'
    text=str(watch_settings.SETTINGS[key][0]) if default else text
    try:updated=watch_settings.change(values,key,text)
    except watch_settings.SettingError as error:base.abort(str(error),'mlsk config show')
    if updated[key]==values[key]:
        _status('',key+' is '+_said(key,values[key])+' already','info');return
    if key=='dns.upstream':
        with backup_manager.operation_lock():
            base.env_update('pihole',{'FTLCONF_dns_upstreams':updated[key].replace(',',';')})
            try:base.compose('pihole','up','-d','--pull','never')
            except subprocess.CalledProcessError:
                base.env_update('pihole',{'FTLCONF_dns_upstreams':values[key].replace(',',';')})
                base.abort('Pi-hole did not start with the new servers. The old ones are back.','mlsk logs pihole')
        history.add('setting.changed',id=key,name=key,to=updated[key].replace(',',', '),before=values[key].replace(',',', '))
        _status('','Pi-hole now asks '+updated[key].replace(',',', ')+'. It restarted; DNS was gone for a moment.','success')
    watch_settings.save(base.ROOT,updated)
    if key!='dns.upstream':_status('',key+' is '+_said(key,updated[key])+' now'+(', the default' if default else ''),'success')

def _setup_config(q):
    q.add_argument('action', choices=['show', 'set'])
    q.add_argument('key', nargs='?')
    q.add_argument('value', nargs='?')

@registry.command('config', setup=_setup_config, rows=[('NOTIFICATIONS AND CHECKS', 460, 'mlsk config show', 'Show the limits of the checks and the other settings, such as the upstream DNS'), ('NOTIFICATIONS AND CHECKS', 470, 'sudo mlsk config set KEY VALUE', 'Change one setting (the value default puts it back)')])
def _run_config(a):
    if a.action=='show' and a.key is None and a.value is None:config_show()
    elif a.action=='set' and a.key and a.value is not None:config_set(a.key,a.value)
    else:base.abort('Use one of:','mlsk config show','sudo mlsk config set KEY VALUE')
