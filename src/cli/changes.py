"""mlsk changes: the text file with everything that melSanKel changed on the server (src/changes_report.py)."""
from terminal_format import blank_line, command_block, status as _status
from terminal_format import output as print
import backup_manager
import changes_report
import cli.registry as registry
import cli.base as base

@registry.command('changes',docker=True,rows=[('BACKUP AND MAINTENANCE',593,'sudo mlsk changes','Write a text file with everything that melSanKel changed on this server')])
def _run_changes(a):
    base.require_root()
    path=changes_report.write(base.load_setup())
    _status('',f'Everything that melSanKel changed on this server is in {path}','success')
    print('  Read it with:');blank_line();command_block(f'cat ~/{path.name}')

@registry.command('changes-write',internal=True)
def _run_changes_write(a):
    """At the end of the installation. The report never stops it."""
    base.require_root()
    try:changes_report.write(base.load_setup())
    except (*backup_manager.FAILS,KeyError) as error:_status('',f'The file with the changes could not be written: {error}','warning')
