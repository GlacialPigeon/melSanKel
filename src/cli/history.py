"""mlsk history: what changed on this server. The same for the people is `mlsk people history` (src/history.py). With --json for a program."""
import datetime, json, shutil, socket, sys
from terminal_format import blank_line, display_width, format_time, heading as _heading, wrap_text
from terminal_format import output as print
import history
import people
import cli.registry as registry
import cli.base as base

SHOWN=20  # lines without --all

def _when(entry):return format_time(datetime.datetime.strptime(entry['time'],'%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=datetime.timezone.utc))

def _rows(rows,wrapped):
    """Columns below each other. Only the text, column number `wrapped`, goes on below itself when the terminal is narrow."""
    widths=[max(map(display_width,column)) for column in zip(*rows)]
    room=max(40,shutil.get_terminal_size((80,24)).columns)-2-sum(widths)-2*(len(widths)-1)+widths[wrapped]
    fits=room>=min(widths[wrapped],24)
    widths[wrapped]=min(widths[wrapped],room) if fits else widths[wrapped]
    pad=lambda text,width:text+' '*(width-display_width(text))
    for row in rows:
        if not fits:  # too narrow for columns: the text below its line
            print('  '+'  '.join(pad(cell,width) for index,(cell,width) in enumerate(zip(row,widths)) if index!=wrapped).rstrip())
            print('    '+row[wrapped]);continue
        first,*more=wrap_text(row[wrapped],width=max(12,widths[wrapped])).split('\n')
        print('  '+'  '.join(pad(first if index==wrapped else cell,width) for index,(cell,width) in enumerate(zip(row,widths))).rstrip())
        for line in more:print('  '+' '*(sum(widths[:wrapped])+2*wrapped)+line)

def _show(title,entries,row,wrapped,everything,command):
    _heading(title)
    if not entries:
        print('  There is nothing yet.');return
    _rows([row(entry) for entry in (entries if everything else entries[-SHOWN:])],wrapped)
    if not everything and len(entries)>SHOWN:
        blank_line();print('  Everything: '+command)

def _json(journal,entries):
    """Everything about one history in one object. The server says who it is, because a company can have more of them. Only ASCII, so it does
    not matter which language the terminal has."""
    sys.stdout.write(json.dumps({'version':history.VERSION,'server':{'name':socket.gethostname(),'domain':base.DOMAIN},'journal':journal,'entries':entries},indent=2)+'\n')

def show_changes(everything=False,as_json=False):
    entries=history.load(base.ROOT,history.CHANGES)
    if as_json:return _json(history.CHANGES,entries)
    _show('CHANGES ON THIS SERVER',entries,lambda entry:(_when(entry),entry['actor']['name'],entry['text']),2,everything,'mlsk history --all')

def show_people(name='',everything=False,as_json=False):
    entries=history.load(base.ROOT,history.PEOPLE)
    if name:
        try:listed=people.load(base.ROOT)['people']
        except people.Problems:listed=[]
        entries=history.of_person(entries,name,listed)
        if not entries and not as_json:base.abort(f'There is nothing about {name} in the history. All of it:','mlsk people history --all')
    if as_json:return _json(history.PEOPLE,entries)
    _show('HISTORY OF PEOPLE',entries,lambda entry:(_when(entry),entry['subject']['name'],entry['text'],entry['actor']['name']),2,everything or bool(name),'mlsk people history --all')

def _setup(q):
    q.add_argument('--all',action='store_true');q.add_argument('--json',action='store_true')

@registry.command('history',also=('journal',),setup=_setup,rows=[('ACCOUNTS AND SERVICES',379,'mlsk history [--all]','What changed on this server, when and who did it (--json: for another program)')])
def _run_history(a):
    show_changes(a.all,a.json)
