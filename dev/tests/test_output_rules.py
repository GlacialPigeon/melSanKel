#!/usr/bin/env python3
"""The common look of every screen (dev/plan/output-review.md): one test class for each rule."""
import ast
import contextlib
import datetime
import io
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(ROOT / 'dev/tests')]
os.environ['LC_ALL'] = 'C.UTF-8'
import terminal_format as tf


def shown(call, *args, **kwargs):
    """What a function prints, stdout and stderr together, without colours at 80 columns."""
    stream = io.StringIO()
    with patch.dict(os.environ, {'COLUMNS': '80', 'LC_ALL': 'C.UTF-8'}), contextlib.redirect_stdout(stream), contextlib.redirect_stderr(stream):
        call(*args, **kwargs)
    return stream.getvalue()


def shell(script, **env):
    full = {**os.environ, 'COLUMNS': '80', 'LC_ALL': 'C.UTF-8', 'TERM': 'dumb', **env}
    full.pop('MLSK_OUT_STATE', None)
    return subprocess.run(['bash', '-c', f'source {ROOT}/scripts/terminal.sh\n{script}'], env=full, capture_output=True, text=True)


class Indentation(unittest.TestCase):
    """Rule 1: only headings start at the edge; text and results two columns in, commands four."""

    def test_results_are_indented_whatever_the_caller_gives(self):
        for mark in ('', '✓', '  ✓'):
            self.assertEqual(shown(tf.status, mark, 'Docker is ready', 'success'), '  ✓ Docker is ready\n')
        self.assertEqual(shown(tf.info, 'Nothing changed'), '  i Nothing changed\n')

    def test_a_long_result_goes_on_below_its_text(self):
        lines = shown(tf.status, '', 'word ' * 40, 'warning').splitlines()
        self.assertTrue(len(lines) > 2 and lines[0].startswith('  ! word'))
        self.assertTrue(all(line.startswith('    word') and len(line) <= 80 for line in lines[1:]), lines)

    def test_the_output_of_a_failed_tool_stands_below_the_message(self):
        self.assertEqual(shown(tf.status, '', 'It failed.\nline one\n  line two', 'error'), '  ✗ It failed.\n    line one\n      line two\n')

    def test_commands_stand_two_columns_further_in(self):
        self.assertEqual(shown(tf.command_block, 'exit', where='server'), '  Run on the server:\n    exit\n')
        self.assertEqual(shown(tf.error, 'It failed.', log='/x.log', resume='bash install.sh continue'),
                         '  ✗ It failed.\n  Details: /x.log\n  Resume:\n    bash install.sh continue\n')

    def test_a_command_is_never_wrapped(self):
        long = 'sudo ' + 'x' * 100
        self.assertEqual(shown(tf.command_block, long), '    ' + long + '\n')

    def test_a_long_list_item_goes_on_below_its_text(self):
        for mark in ('- ', '2. ', '[2] '):
            lines = shown(tf.output, '  ' + mark + 'word ' * 30).splitlines()
            self.assertTrue(len(lines) > 1 and lines[1].startswith(' ' * (2 + len(mark)) + 'word'), lines)

    def test_shell_messages(self):
        result = shell("msg 'Plain text'\nmsg '    deeper'\nok 'Done'\nwarn 'Careful'\ncommand_block_at server 'exit'\ndie 'Stop.'")
        self.assertEqual(result.stdout, '  Plain text\n    deeper\n  ✓ Done\n  Run on the server:\n    exit\n')
        self.assertEqual(result.stderr, '  ! Careful\n  ✗ Stop.\n')

    # Text that a program or a developer reads, not the person: it starts at the edge on purpose.
    AT_THE_EDGE = {'pin_images.py', 'release_notes.py', 'os_support.py', 'core_images.py', 'change_journal.py', 'paperless_django.py'}

    def test_no_text_starts_at_the_edge(self):
        found = []
        for path in sorted((ROOT / 'src').rglob('*.py')):
            if path.name in self.AT_THE_EDGE:
                continue
            for node in ast.walk(ast.parse(path.read_text())):
                if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ('print', 'output') and node.args):
                    continue
                first = node.args[0]
                while isinstance(first, (ast.BinOp, ast.JoinedStr)):
                    first = first.left if isinstance(first, ast.BinOp) else first.values[0] if first.values else ast.Constant('')
                if isinstance(first, ast.Constant) and isinstance(first.value, str):
                    text = first.value.lstrip('\n')
                    if text and not text.startswith('  ') and not text.startswith('usage: '):
                        found.append(f'{path.name}:{node.lineno}: {text[:60]}')
        self.assertEqual(found, [])


class States(unittest.TestCase):
    """Rule 2: a mark for what has just happened, a word at the start of the row in a table."""

    def test_the_state_comes_first_and_the_columns_line_up(self):
        self.assertEqual(shown(tf.table, [('RUNNING', 'Pi-hole', 'fine'), ('STOPPED', 'ntfy', '')]),
                         '  RUNNING  Pi-hole  fine\n  STOPPED  ntfy\n')
        self.assertEqual(shown(tf.table, [('OK', 'a', 'b')], head=('STATE', 'SERVICE', 'ADDRESS')).splitlines(),
                         ['  STATE  SERVICE  ADDRESS', '  OK     a        b'])

    def test_a_long_detail_goes_on_below_itself(self):
        lines = shown(tf.table, [('WARNING', 'Heat limit', 'word ' * 30)]).splitlines()
        self.assertTrue(len(lines) > 1 and all(len(line) <= 80 for line in lines))
        self.assertTrue(all(line.startswith(' ' * lines[0].index('word') + 'word') for line in lines[1:]), lines)

    def test_an_address_is_never_broken(self):
        address = 'https://' + 'a' * 60 + '.duckdns.org/admin/'
        lines = shown(tf.table, [('RUNNING', "What's Up Docker", address)]).splitlines()
        self.assertEqual([line.strip() for line in lines][-1], address)

    def test_all_checks_use_the_same_words(self):
        import selftest
        text = selftest.render_plain([selftest.Result('DNS', 'x', selftest.PASS, 'y'), selftest.Result('DNS', 'x', selftest.FAIL, 'y')])
        self.assertEqual([line.split()[0] for line in text.splitlines()[:2]], ['OK', 'FAILED'])

    def test_no_message_starts_with_a_state_word_and_a_colon(self):
        for path in sorted((ROOT / 'src').rglob('*.py')):
            self.assertIsNone(re.search(r"color_status\(['\"](WARNING|ERROR|Error|error|failed):", path.read_text()), path.name)


SERVICES = [{'slug': 'autokuma', 'name': 'AutoKuma'}, {'slug': 'uptime-kuma', 'name': 'Uptime Kuma'}, {'slug': 'wud', 'name': "What's Up Docker"}]


class Services(unittest.TestCase):
    """Rules 3 and 4: one line for one service, one list for several, names in the text and identifiers in commands."""

    def setUp(self):
        import tempfile
        import compose_files
        import cli.backup
        import cli.base
        self.base, self.backup = cli.base, cli.backup
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / '_lab').mkdir()
        (self.root / '_lab/apps.json').write_text(__import__('json').dumps(SERVICES))
        self.broken = set()

        def docker(args, **options):
            slug = next((item['slug'] for item in SERVICES if any(part == str(self.root / item['slug']) for part in args)), '')
            return subprocess.CompletedProcess(args, 1 if slug in self.broken else 0, 'app\n', 'the reason')
        for patcher in (patch.object(cli.base, 'ROOT', self.root), patch.object(compose_files, 'arguments', lambda folder, **_: [str(folder)]),
                        patch.object(cli.base.subprocess, 'run', docker), patch.object(cli.base.os, 'geteuid', lambda: 1000)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_one_service_is_one_line_that_ends_in_the_past(self):
        self.assertEqual(shown(self.base.compose, 'uptime-kuma', 'up', '-d'), '  ✓ Uptime Kuma is running\n')
        self.assertEqual(shown(self.base.compose, 'wud', 'stop'), "  ✓ What's Up Docker stopped\n")

    def test_several_services_are_one_list_with_only_the_names(self):
        host = self.backup.BackupHost()
        tf.output('  text')
        text = shown(host.stop, ['autokuma', 'uptime-kuma', 'wud'])
        self.assertEqual(text, "\n  Stopping services ...\n  ✓ AutoKuma (under 1 s)\n  ✓ Uptime Kuma (under 1 s)\n  ✓ What's Up Docker (under 1 s)\n\n")
        self.assertIn('  Starting services ...\n', shown(host.restart, {'autokuma': ['app'], 'wud': ['app']}))
        self.assertEqual(shown(host.stop, ['wud']), "  ✓ What's Up Docker stopped\n")

    def test_a_service_that_does_not_start_is_named_in_the_list(self):
        self.broken = {'uptime-kuma'}
        text = shown(self.backup.BackupHost().restart, {'autokuma': ['app'], 'uptime-kuma': ['app']})
        self.assertIn('  ✗ Uptime Kuma did not start. Look at: mlsk logs uptime-kuma\n', text)

    def test_the_output_of_a_failed_command_is_in_the_error(self):
        self.broken = {'wud'}
        with self.assertRaises(RuntimeError) as caught:
            shown(self.base.compose, 'wud', 'up')
        self.assertIn("Starting What's Up Docker failed.", str(caught.exception))
        self.assertIn('the reason', str(caught.exception))

    def test_a_restart_is_one_line(self):
        import cli.services
        with patch.object(cli.services, 'is_running', lambda slug: True):
            self.assertEqual(shown(cli.services.restart, 'wud'), "  ✓ What's Up Docker was restarted\n")

    def test_the_repair_of_dns_asks_pihole_for_an_address(self):
        import cli.services as services
        import selftest
        ran = []
        good, other, silent = ['192.0.2.13'], ['192.0.2.99'], OSError('timeout')

        def answers(*values):
            left = list(values)

            def query(server, name):
                self.assertEqual((server, name), ('192.0.2.13', 'vault.lab.example.org'))
                value = left.pop(0) if len(left) > 1 else left[0]
                if isinstance(value, Exception):
                    raise value
                return value
            return patch.object(selftest, 'dns_query', query)
        with patch.object(services.base, 'HOST', '192.0.2.13'), patch.object(services.base, 'DOMAIN', 'lab.example.org'), \
                patch.object(services.base, 'compose', lambda *args, **_: ran.append(args)), patch.object(services.time, 'sleep', lambda _: None):
            with answers(silent, [], good):  # right after the start it does not answer yet
                self.assertEqual(shown(services.repair_dns), '  ✓ Pi-hole is running, your addresses lead to this server\n')
            self.assertEqual(ran, [('pihole', 'up', '-d', '--wait', '--wait-timeout', '180', '--pull', 'never')])
            for answer, text in ((silent, '  ✗ Pi-hole is running but does not answer. Look at its log:\n\n    mlsk logs pihole\n'),
                                 (other, '  ✗ vault.lab.example.org leads to 192.0.2.99, not to this server (192.0.2.13).\n    Look at:\n\n    mlsk doctor\n'),
                                 ([], '  ✗ vault.lab.example.org leads to nothing, not to this server (192.0.2.13).\n    Look at:\n\n    mlsk doctor\n')):
                def failing():
                    with self.assertRaises(SystemExit) as caught:
                        services.repair_dns()
                    self.assertEqual(caught.exception.code, 1)
                with answers(answer):
                    self.assertEqual(shown(failing), text)

    def test_a_started_service_shows_its_address_on_its_own(self):
        import cli.services
        entry = {**SERVICES[1], 'url': 'https://kuma.example.org/'}
        with patch.object(cli.services.base, 'app', lambda slug: entry), patch.object(cli.services.base, 'network', lambda: None), \
                patch.object(cli.services, 'pin_restored_images', lambda slug: None), patch.object(cli.services, 'ensure_images', lambda slug: None), \
                patch.object(cli.services, '_remember_intent', lambda *_: None), patch.object(cli.services.kuma, 'monitor', lambda *_: None), \
                patch.object(cli.services, 'read_env', lambda path: {}), patch.object(cli.services, 'is_running', lambda slug: False), \
                patch.object(cli.services.shutil, 'disk_usage', lambda path: __import__('types').SimpleNamespace(free=9 * 1024 ** 3)):
            self.assertEqual(shown(cli.services.start.__wrapped__, 'uptime-kuma'), '  ✓ Uptime Kuma is running\n\n    https://kuma.example.org\n\n')

    def test_an_unknown_service_is_answered_with_the_names_that_the_commands_know(self):
        def answer(slug):
            with self.assertRaises(SystemExit) as caught:
                self.base.app(slug)
            self.assertEqual(caught.exception.code, 1)
        self.assertEqual(shown(answer, 'nekaj'), "  ✗ There is no service 'nekaj'. The names are:\n\n    " + '   '.join(sorted(item['slug'] for item in SERVICES)) + '\n\n')
        self.assertIn("There is no service 'uptimekuma'. Did you mean uptime-kuma? The names are:\n", shown(answer, 'uptimekuma'))
        self.assertEqual(shown(tf.grid, ['a' * 40, 'b' * 40, 'c']), '    ' + 'a' * 40 + '   c\n    ' + 'b' * 40 + '\n')
        self.assertEqual(shown(tf.grid, ['a' * 90]), '    ' + 'a' * 90 + '\n')

    def test_the_bot_repeats_the_line_without_its_mark_and_without_an_address(self):
        from cli.telegram import BotSystem
        for mark in ('✓', '[OK]'):
            self.assertEqual(BotSystem._result_line(f'  {mark} ntfy is running (4 s)\n\n    https://ntfy.example.org\n\n', mark in ('✓', '[OK]')), 'ntfy is running (4 s)')
        self.assertEqual(BotSystem._result_line('', True), '')


class Durations(unittest.TestCase):
    """Rule 6: one form for the time, and only for work that did not wait for the person."""

    def test_the_form(self):
        self.assertEqual([tf.format_duration(n) for n in (0, 2.4, 42.4, 59.7, 178, 3720)], ['0 s', '2 s', '42 s', '1 min', '2 min 58 s', '1 h 2 min'])

    def test_a_finished_step_is_in_the_past(self):
        self.assertEqual(tf.done_text('Downloading x/y:1'), 'Downloaded x/y:1')
        self.assertEqual(tf.done_text('Docker is ready'), 'Docker is ready')

    def test_every_installation_step_has_a_past_form(self):
        for path in sorted((ROOT / 'scripts').glob('*.sh')):
            for label in re.findall(r"""^\s*(?:MLSK_PHASE=\S+ )?run_step ["']([^"']+)""", path.read_text(), re.M):
                if not label.startswith('$'):  # common.sh passes on the label of its caller
                    self.assertNotEqual(tf.done_text(label), label, f'{path.name}: {label}')

    def run_step(self, script):
        import tempfile
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / 'src').symlink_to(ROOT / 'src')
            # Only the functions of common.sh: the file itself needs a configuration.
            text = (ROOT / 'scripts/common.sh').read_text()
            function = text[text.index('run_step() {'):]
            function = function[:function.index('\n}\n') + 3]
            return shell(f'set -eu\nROOT={temp}\n{function}\n{script}')

    def test_run_step_shows_the_done_text_or_the_past_form(self):
        self.assertEqual(self.run_step("run_step 'Updating package lists' true").stdout, '  ✓ Updated package lists\n')
        self.assertEqual(self.run_step("run_step --done 'Docker is ready' 'Checking Docker' true").stdout, '  ✓ Docker is ready\n')

    def test_a_failed_step_shows_the_output_and_the_log(self):
        # a line about what happens from now on has no duration: the step itself is hidden, however long it takes
        script = (ROOT / 'scripts/watch-timer.sh').read_text()
        line = next(line for line in script.splitlines() if 'Server checks run every' in line)
        shown = self.run_step("run_step --hidden 'Starting' sleep 1.2; " + line).stdout
        self.assertEqual(shown, '  ✓ Server checks run every 5 minutes and warn you if something is wrong\n')
        result = self.run_step("run_step --done 'x' 'Checking Docker' sh -c 'echo the reason; exit 4'")
        self.assertEqual(result.returncode, 4)
        self.assertEqual(result.stdout, '')
        self.assertTrue(result.stderr.startswith('  ✗ Checking Docker failed\n    the reason\n  Details: '), result.stderr)

    def test_a_phase_that_waited_is_recorded_but_not_shown(self):
        import tempfile
        import events
        import steps
        with tempfile.TemporaryDirectory() as temp:
            self.assertEqual(shown(steps.phase_done, temp, 'split-dns', 466, quiet=True), '')
            self.assertEqual(shown(steps.phase_done, temp, 'images', 466), '  Took 7 min 46 s.\n')
            self.assertEqual([event['duration_s'] for event in events.read_events(Path(temp))], [466, 466])


class Times(unittest.TestCase):
    """Rule 7: local time, ages without decimals."""

    def test_the_age(self):
        day = 86400
        self.assertEqual([tf.format_age(n) for n in (0, 89, 720, 3 * 3600 + 5, 1.9 * day, 5.6 * day)],
                         ['just now', 'just now', '12 min ago', '3 h ago', '1 day ago', '5 days ago'])

    def test_local_time_without_zone_and_seconds(self):
        import datetime
        import time
        with patch.dict(os.environ, {'TZ': 'Europe/Ljubljana'}):
            time.tzset()
            try:
                self.assertEqual(tf.format_time(datetime.datetime.fromisoformat('2027-03-24T18:02:11+00:00')), '2027-03-24 19:02')
            finally:
                os.environ.pop('TZ')
                time.tzset()

    def test_no_age_with_decimals(self):
        for path in sorted((ROOT / 'src').rglob('*.py')):
            self.assertIsNone(re.search(r':\.[1-9]f\} days', path.read_text()), path.name)

    def test_the_certificate(self):
        import datetime
        from cli import proxy
        expiry = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=89, hours=1)).isoformat()

        class Client:
            def authenticate(self, timeout=0, quiet=False):
                pass
        with patch.object(proxy, 'Npm', Client), patch.object(proxy, 'existing_wildcard', lambda client: {'expires_on': expiry}):
            with patch.object(proxy.base, 'WILDCARD', '*.lab.duckdns.org'):
                text = shown(proxy.cert_check)
        self.assertRegex(text, r'The certificate is valid, it renews by itself\n\n  For    \*\.lab\.duckdns\.org\n  Until  \d{4}-\d\d-\d\d \d\d:\d\d \(in 89 days\)\n')

    def test_a_continued_installation_speaks_only_of_a_certificate_with_a_problem(self):
        import datetime
        from cli import proxy

        class Client:
            def authenticate(self, timeout=0, quiet=False):
                pass
        now = datetime.datetime.now(datetime.timezone.utc)
        for days, ok, expected in ((89, True, ''), (10, True, 'ends soon'), (-2, False, 'no valid certificate'), (None, False, 'no valid certificate')):
            found = None if days is None else {'expires_on': (now + datetime.timedelta(days=days, hours=1)).isoformat()}
            result = []
            with patch.object(proxy, 'Npm', Client), patch.object(proxy, 'existing_wildcard', lambda client: found):
                text = shown(lambda: result.append(proxy.cert_check(quiet=True)))
            self.assertEqual(result, [ok], days)
            self.assertIn(expected, text)
            self.assertEqual(text == '', days == 89, text)
        self.assertIn("'cert-check','--quiet'", (ROOT / 'src/phase_state.py').read_text())


class SystemTools(unittest.TestCase):
    """Rule 8: the output of the tools of the system is hidden, and shown when one fails."""

    def test_quiet(self):
        from system_command import quiet
        self.assertEqual(shown(quiet, ['sh', '-c', 'echo Created symlink; echo more >&2']), '')
        with self.assertRaises(RuntimeError) as caught:
            quiet(['sh', '-c', 'for i in $(seq 30); do echo line $i; done; exit 1'])
        lines = str(caught.exception).splitlines()
        self.assertEqual((len(lines), lines[-1]), (21, 'line 30'))
        quiet(['false'], check=False)

    def test_no_script_lets_systemctl_or_docker_info_talk(self):
        for path in sorted((ROOT / 'scripts').glob('*.sh')):
            for line in path.read_text().splitlines():
                self.assertIsNone(re.match(r'\s*(systemctl (enable|disable|start|stop|restart)|docker info) ?(?!.*2>&1)', line), f'{path.name}: {line}')

    def test_no_python_file_lets_systemctl_talk(self):
        loud = re.compile(r"(?<!_)run\(\['systemctl', ?'(?:enable|disable|start|stop|restart)'[^)]*\)")
        for path in sorted((ROOT / 'src').rglob('*.py')):
            for call in loud.findall(path.read_text()):
                self.assertIn('capture_output', call, path.name)


class HelpPages(unittest.TestCase):
    """Rule 5 on the help pages: one blank line around a title, nothing broken in the middle of a word."""

    def test_the_help_of_the_installer(self):
        for topic, columns in ((topic, columns) for topic in ('', 'restore', 'answers', 'checks', 'remove', 'dev', 'all') for columns in ('80', '140')):
            result = subprocess.run(['bash', str(ROOT / 'install.sh'), 'help', *([topic] if topic else [])], capture_output=True, text=True,
                                    env={**{k: v for k, v in os.environ.items() if k != 'MLSK_OUT_STATE'}, 'COLUMNS': columns, 'LC_ALL': 'C.UTF-8'})
            lines = result.stdout.splitlines()
            self.assertEqual(result.returncode, 0)
            self.assertTrue(all(len(line) <= int(columns) for line in lines), [line for line in lines if len(line) > int(columns)])
            for number, line in enumerate(lines):
                if line.startswith('───'):
                    self.assertEqual((lines[number - 2], lines[number + 1]), ('', ''), lines[number - 1])
            self.assertNotIn('\n\n\n', result.stdout)
            found = [re.match(r'  (?:bash|mlsk|sudo) .*?  +(?=\S)', line) for line in lines]
            starts = {match.end() for match in found if match}
            self.assertLessEqual(len(starts), 1, 'the descriptions of a page start in one column')

    def test_every_command_of_the_installer_is_on_the_page_of_all(self):
        def page(*topic):
            return subprocess.run(['bash', str(ROOT / 'install.sh'), 'help', *topic], capture_output=True, text=True).stdout
        everything, script = page('all'), (ROOT / 'install.sh').read_text()
        cases = script[script.index('case "${1:-setup}"'):]
        names = {name for line in cases.splitlines() if re.fullmatch(r'  [a-z|-]+\)', line) for name in line.strip(' )').split('|')}
        hidden = {'setup', 'auto', 'help', '--help', '-h', 'system', 'session', 'tailscale', 'tailscale-route', 'generate', 'dns-core', 'domain-cert', 'core', 'vault-cli', 'pull', 'monitoring'}
        self.assertGreater(len(names - hidden), 12)
        for name in names - hidden:
            self.assertIn('bash install.sh ' + name, everything)
        self.assertLess(len(page().splitlines()), 26)
        self.assertNotIn('refresh-cli', page(), 'a person updates with one command, this one is for developers')
        wrong = subprocess.run(['bash', str(ROOT / 'install.sh'), 'help', 'nothing'], capture_output=True, text=True)
        self.assertEqual(wrong.returncode, 1)
        self.assertIn('Topics: restore, answers, checks, remove, dev, all.', ' '.join(wrong.stderr.split()))

    def test_the_example_of_prepared_answers_can_be_used(self):
        import tempfile, answers
        def page(topic):
            return subprocess.run(['bash', str(ROOT / 'install.sh'), 'help', topic], capture_output=True, text=True).stdout
        text = page('answers')
        example, _, rest = text.partition('  answers.yaml\n')[2].partition('  secrets.yaml')
        secrets = rest.partition('\n')[2].partition('\n\n')[0]
        with tempfile.TemporaryDirectory() as name:
            files = [Path(name) / 'answers.yaml', Path(name) / 'secrets.yaml']
            for path, lines in zip(files, (example, secrets)):
                path.write_text('\n'.join(line.strip() for line in lines.splitlines()) + '\n')
                path.chmod(0o600)
            self.assertEqual(answers.load_answers(files[0])['domain'], 'mylab.duckdns.org')
            self.assertEqual(answers.load_secrets(files[1], {}), {'domain_token': 'YOUR-TOKEN'})
        self.assertTrue(text.endswith('\n\n    less docs/answers.md\n'), 'a command, not only the name of a file')
        self.assertTrue((ROOT / 'docs/answers.md').is_file())
        self.assertNotIn('EXAMPLE', page('all'))

    def test_description_below_the_command_on_a_narrow_terminal(self):
        rows = [('sudo mlsk ' + 'x' * 50, 'What it does')]
        self.assertEqual(shown(tf.help_rows, rows), '  ' + rows[0][0] + '\n      What it does\n')


class Questions(unittest.TestCase):
    """A question is its own text: only what may stay empty and what is not shown while typing is marked."""

    def prompt(self, what, answer='x', **options):
        import interaction
        seen = []
        with patch('builtins.input', lambda text: seen.append(text) or answer), patch('getpass.getpass', lambda text: seen.append(text) or answer):
            interaction.ask(what, **options)
        return seen[0]

    def test_the_forms(self):
        for expected, what, options in (
                ('  DuckDNS domain: ', 'DuckDNS domain', {}),
                ('  Samba username [default: guest]: ', 'Samba username', {'default': 'guest'}),
                ('  DuckDNS token (hidden): ', 'DuckDNS token', {'secret': True}),
                ('  Subfolder (optional): ', 'Subfolder', {'optional': True}),
                ('  Samba password (leave empty for none) (hidden): ', 'Samba password (leave empty for none)', {'secret': True, 'optional': True}),
                ('  Type RESTORE to replace all data now: ', 'type RESTORE to replace all data now', {})):
            self.assertEqual(self.prompt(what, **options), expected)


class SentMessages(unittest.TestCase):
    def test_every_channel_says_whether_the_message_was_sent(self):
        import cli.notify as notify
        for answer, code, expected in (({'ntfy': 'SENT', 'telegram': 'SENT'}, None, '  ✓ Sent to ntfy\n  ✓ Sent to Telegram\n'),
                                       ({'ntfy': 'SENT', 'telegram': 'FAILED'}, 1, '  ✓ Sent to ntfy\n  ✗ Not sent to Telegram\n'),
                                       ({'ntfy': 'MUTED', 'telegram': 'MUTED'}, None, '  ! Not sent to ntfy and Telegram, messages are muted until 22:09. End it in the\n    Telegram bot: /mute_off\n')):
            seen = []

            def run():
                try:
                    notify.notify('Title', 'Text')
                    seen.append(None)
                except SystemExit as stop:
                    seen.append(stop.code)
            until = datetime.datetime(2026, 12, 25, 22, 9).timestamp()
            with patch.object(notify.notifications, 'notify', lambda level, title, body, strict: answer), patch('notify_mute.active', lambda root: {'until': until, 'all': False}):
                self.assertEqual(shown(run), expected)
            self.assertEqual(seen, [code])


class NtfyRotate(unittest.TestCase):
    """`sudo mlsk ntfy-rotate`: the old token goes when every sender has the new one, whatever happens with Vaultwarden."""

    def rotate(self, *, vault=True, kuma_error=None, wud_error=None):
        import cli.kuma as kuma
        import cli.notify as notify
        import ntfy_admin
        self.steps = steps = []
        env = {'NTFY_PUBLISHER_TOKEN': 'tk_old', 'NTFY_READER_PASSWORD': 'old', 'NTFY_READER_USER': 'reader', 'NTFY_PUBLISHER_USER': 'publisher'}

        def step(name, error=None, value=None):
            def call(*args, **options):
                steps.append(name)
                if error:
                    raise error
                return value
            return call
        with patch.object(notify.base, 'require_root', lambda: None), patch.object(notify.services, 'is_running', lambda slug: True), \
                patch.object(notify, 'read_env', lambda path: dict(env)), patch.object(notify.base, 'env_update', step('saved')), \
                patch.object(ntfy_admin, 'new_password_for_reader', step('password')), patch.object(ntfy_admin, 'add_token', step('token', value='tk_new')), \
                patch.object(ntfy_admin, 'remove_other_tokens', step('old token removed')), patch.object(notify.notifications, 'set_wud_ntfy_token', lambda token: True), \
                patch.object(notify.base, 'compose', step('wud', wud_error)), patch.object(kuma, 'kuma_channels', step('kuma', kuma_error)), \
                patch.object(sys.stdin, 'isatty', lambda: vault, create=True), patch.object(notify.base.subprocess, 'run', lambda args: step('vault')() or subprocess.CompletedProcess(args, 0)):
            return shown(notify.ntfy_rotate)

    def test_the_whole_way(self):
        text = self.rotate()
        self.assertEqual(text, "  ✓ ntfy has a new token, and the phones a new password\n  ✓ What's Up Docker and Uptime Kuma use the new token\n"
                               '  ✓ The old token no longer works\n\n  On every phone, change the password of the user reader in ntfy.\n'
                               '  It is in Vaultwarden, entry "ntfy (phones)".\n')
        self.assertEqual(self.steps, ['password', 'token', 'saved', 'wud', 'kuma', 'old token removed', 'vault'])

    def test_without_vaultwarden_the_old_token_goes_all_the_same(self):
        text = self.rotate(vault=False)
        self.assertIn('old token removed', self.steps)
        self.assertIn('  ! The new phone password is not in Vaultwarden yet. Save it with:\n\n    mlsk vault sync\n\n  On every phone', text)
        self.assertNotIn('It is in Vaultwarden', text)

    def test_a_sender_with_the_old_token_keeps_it_valid(self):
        text = self.rotate(kuma_error=RuntimeError('no answer\nmore'))
        self.assertIn("  ✓ What's Up Docker uses the new token\n  ! Uptime Kuma keeps the old token: no answer\n  The old token stays valid.", text)
        self.assertNotIn('old token removed', self.steps)
        self.rotate(wud_error=RuntimeError('failed'))
        self.assertNotIn('old token removed', self.steps)

    def test_vaultwarden_is_opened_as_the_regular_user(self):
        import cli.base as base
        calls = []
        later = '  ! The password is not in Vaultwarden yet. Save it with:\n\n    mlsk vault sync\n'
        terminal = lambda yes: patch.object(base.sys, 'stdin', __import__('types').SimpleNamespace(isatty=lambda: yes))

        def run(args):
            calls.append(args)
            if self.answer is KeyboardInterrupt:
                raise KeyboardInterrupt
            return subprocess.CompletedProcess(args, self.answer)
        with patch.object(base.catalogue, 'USER', 'rpi'), patch.object(base.subprocess, 'run', run), patch.object(base.os, 'geteuid', lambda: 0):
            with terminal(False):
                self.assertTrue(shown(base.save_in_vaultwarden).endswith(later), 'nobody can type')
            self.assertEqual(calls, [])
            with terminal(True):
                for self.answer in (1, KeyboardInterrupt):
                    self.assertTrue(shown(base.save_in_vaultwarden).endswith(later))
                self.answer = 0
                self.assertEqual(shown(base.save_in_vaultwarden), '')
                with patch.object(base.os, 'geteuid', lambda: 1000):
                    base.save_in_vaultwarden()
        command = ['/usr/local/bin/mlsk', 'vault', 'sync']
        self.assertEqual(calls, [['sudo', '-H', '-u', 'rpi', *command]] * 3 + [command])

    def test_a_new_account_of_kuma_is_saved_at_once(self):
        import cli.kuma as kuma
        for phase, expected in (('', ['start', 'save']), ('kuma-connected', ['start'])):
            steps, values = [], {}
            with patch.object(kuma, 'read_env', lambda path: values), patch.object(kuma, 'kuma_login_valid', lambda _values: False), \
                    patch.object(kuma, '_kuma_saved_login_recovers', lambda _values: False), patch.object(kuma.kuma_api, 'need_setup', lambda _runner: True), \
                    patch.object(kuma.kuma_api, 'create_account', lambda *_: None), patch.object(kuma.kuma_api, 'configure', lambda *_: None), \
                    patch.object(kuma.base, 'env_update', lambda _slug, new: values.update(new)), patch.object(kuma.base, 'IN_LIST', False), \
                    patch.object(kuma.services, 'start', lambda slug: steps.append('start')), patch.object(kuma.services, 'is_running', lambda slug: True), \
                    patch.object(kuma.base, 'save_in_vaultwarden', lambda: steps.append('save')), patch.dict(os.environ, {'MLSK_PHASE': phase}):
                shown(kuma.kuma_setup)
            self.assertEqual(steps, expected)

    def test_one_blank_line_around_what_the_other_command_writes(self):
        import cli.notify as notify

        def child(args):
            print('\n  sign in\n\n  ✓ Changed')  # a process of its own: it starts with its own blank line
            return subprocess.CompletedProcess(args, 0)
        with patch.object(notify.catalogue, 'USER', 'rpi'), patch.object(notify.subprocess, 'run', child), \
                patch.object(sys, 'stdin', __import__('types').SimpleNamespace(isatty=lambda: True)):
            text = shown(lambda: (tf.output('  before'), notify.base.save_in_vaultwarden(), tf.blank_line(), tf.output('  after')))
        self.assertEqual(text, '  before\n\n  sign in\n\n  ✓ Changed\n\n  after\n')


class BotHint(unittest.TestCase):
    def test_the_command_stands_on_its_own(self):
        import notifications
        import telegram_bot
        for enabled, expected in ((True, ''), (False, '  The bot that answers commands, such as /status, is off. Turn it on with:\n\n    sudo mlsk telegram bot enable\n')):
            with patch.object(telegram_bot, 'settings', lambda root: {'enabled': enabled}), patch.object(notifications, 'root', lambda: Path('/x')):
                self.assertEqual(shown(notifications.bot_hint), expected)


class BotStatus(unittest.TestCase):
    ROWS = ('  Bot         {}  answers commands in the chat, such as /status\n'
            '  Actions     {}  backup, restart and updates, after a confirmation\n'
            '  Dangerous   {}  reboot, all updates at once, stopping Pi-hole and the proxy,\n                   asks twice{}\n')

    def screen(self, enabled, actions, danger, running=True):
        import cli.telegram as telegram
        return shown(telegram.telegram_bot_status, {'enabled': enabled, 'actions': actions, 'danger': danger}, running)

    def test_the_switches_say_what_they_allow_and_what_comes_next(self):
        title = '\nTELEGRAM BOT\n────────────\n\n'
        self.assertEqual(self.screen(False, False, False, False).partition('\nTEL')[2], (title + self.ROWS.format('off', 'off', 'off', '')
                         + '\n  Alerts reach Telegram also without the bot. Turn it on with:\n\n    sudo mlsk telegram bot enable\n').partition('\nTEL')[2])
        self.assertTrue(self.screen(True, False, False).endswith('\n\n  Turn on actions with:\n\n    sudo mlsk telegram bot actions enable\n'))
        everything = self.screen(True, True, False)
        self.assertTrue(everything.endswith(self.ROWS.format('on ', 'on ', 'off', '')), 'the dangerous switch is never suggested')

    def test_a_bot_that_does_not_run_is_said_first(self):
        text = self.screen(True, True, True, False)
        self.assertIn('  ✗ The bot is on, but it does not run. Start it again with:\n\n    sudo mlsk telegram bot enable\n\n  Bot         on ', text)
        self.assertIn('Works only while actions', self.screen(False, False, True, False))


class ClosedPipe(unittest.TestCase):
    """`mlsk help | head`: the command ends without a word when nobody reads any more. Other broken connections stay errors."""

    def test_the_command_ends_quietly(self):
        for topic in ('all', 'services'):  # more and less than one buffer
            reader, writer = os.pipe()
            os.close(reader)  # nobody reads from the start: how fast `head` would be plays no part
            try:
                result = subprocess.run([sys.executable, str(ROOT / 'src/labctl.py'), 'help', topic], stdout=writer, stderr=subprocess.PIPE, text=True)
            finally:
                os.close(writer)
            self.assertEqual((result.returncode, result.stderr), (141, ''))
        full = subprocess.run([sys.executable, str(ROOT / 'src/labctl.py'), 'help', 'all'], capture_output=True, text=True)
        self.assertEqual((full.returncode, full.stderr), (0, ''))

    def test_a_broken_connection_of_the_command_is_still_an_error(self):
        script = ("import sys; sys.path.insert(0, sys.argv[1]); import cli.main as main\n"
                  "def broken(): raise BrokenPipeError(32, 'Broken pipe')\n"
                  "main.main = broken; main.entry()")
        result = subprocess.run([sys.executable, '-c', script, str(ROOT / 'src')], capture_output=True, text=True, env={**os.environ, 'LC_ALL': 'C.UTF-8'})
        self.assertEqual((result.returncode, result.stderr), (1, '  ✗ [Errno 32] Broken pipe\n'))


class WebAddress(unittest.TestCase):
    def test_an_address_for_the_browser_stands_on_its_own(self):
        text = shown(lambda: (tf.output('  Open the admin console:'), tf.web_address('https://example.org'), tf.output('  Then sign in.')))
        self.assertEqual(text, '  Open the admin console:\n\n    https://example.org\n\n  Then sign in.\n')


class Interrupted(unittest.TestCase):
    """Ctrl+C at a question: what follows starts on a line of its own, below one blank line."""

    def test_the_line_of_the_question_is_ended(self):
        import interaction

        def stop(error):
            def read(prompt=''):
                sys.stdout.write(prompt + '^C')
                raise error
            return read
        for error in (KeyboardInterrupt(), EOFError()):
            stream = io.StringIO()
            with patch.dict(os.environ, {'COLUMNS': '80', 'LC_ALL': 'C.UTF-8'}), contextlib.redirect_stdout(stream), patch('builtins.input', stop(error)):
                tf.output('  [2] Pause installation\n')
                with self.assertRaises(type(error)):
                    interaction.choice(('1', '2'))
                interaction.paused()
            self.assertIn('  Choice: ^C\n\n  Installation paused. Resume with:\n', stream.getvalue())

    def test_the_first_questions_pause_once_and_tell_how_to_go_on(self):
        """Found on the Debian VM: Ctrl+C said `Interrupted.` twice, and nothing about the answers that are saved."""
        import pty
        import select
        import shutil
        import tempfile
        for configured, command, expected in ((False, 'setup', 'bash install.sh'), (True, 'ready', 'bash install.sh continue'), (True, 'reconfigure', 'bash install.sh continue')):
            with self.subTest(command=command), tempfile.TemporaryDirectory() as temp:
                root = Path(temp) / 'clone'
                for name in ('src', 'scripts'):
                    shutil.copytree(ROOT / name, root / name)
                shutil.copy(ROOT / 'install.sh', root)
                # The real entry point; only the questions before the one that is interrupted are left out.
                with_question = {
                    'setup': '_setup_once = lambda *rest: _menu(("a", "b"))',
                    'ready': 'setup = lambda: {}',
                    'reconfigure': 'setup = lambda: {}\nready = lambda: 4\ninstallation_started = lambda: False\n'
                                   f'sys.path.insert(0, {str(ROOT / "dev/tests")!r})\nfrom _sample_config import sample_config\n'
                                   'load = lambda path=None: {**sample_config(), "notifications": {"channel": "ntfy"}}'}[command]
                code, start = (root / 'src/setup_config.py').read_text(), 'if __name__ == "__main__":'
                self.assertEqual(code.count(start), 1)
                (root / 'src/setup_config.py').write_text(code.replace(start, with_question + '\n\n' + start))
                if configured:  # the settings are there from the second look on
                    script = (root / 'install.sh').read_text()
                    (root / 'install.sh').write_text(script.replace("check_config_state() {\n", 'check_config_state() {\n  [[ -e "$ROOT/seen" ]] && return 0; touch "$ROOT/seen"; return 1\n', 1))
                pid, terminal = pty.fork()
                if pid == 0:
                    os.environ.update(COLUMNS='80', LC_ALL='C.UTF-8', TERM='dumb', NO_COLOR='1')
                    # As root install.sh stops, so the test says that it is somebody else.
                    os.execvp('bash', ['bash', '-c', f'sed -i \'s/"$EUID" -eq 0/1 -eq 0/\' {root}/install.sh; exec bash {root}/install.sh'])
                text, sent = '', False
                while True:
                    if sent and not select.select([terminal], [], [], 10)[0]:  # a busy computer lost the first one
                        os.write(terminal, b'\x03')
                        continue
                    try:
                        data = os.read(terminal, 4096)
                    except OSError:
                        break
                    if not data:
                        break
                    text += data.decode(errors='replace')
                    if not sent and 'Choice: ' in text:
                        sent = True
                        os.write(terminal, b'\x03')
                status = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
                os.close(terminal)
                text = text.replace('\r', '')
                self.assertEqual(status, 130, text)
                self.assertNotIn('Interrupted', text)
                self.assertNotIn('Traceback', text)
                self.assertTrue(text.endswith(f'  Choice: ^C\n\n  Installation paused. Resume with:\n    {expected}\n'), repr(text))
                self.assertEqual(text.count('Installation paused'), 1, text)

    def test_only_a_step_of_the_installation_tells_how_to_resume(self):
        import cli.main as main
        import interaction
        for argv, phase, paused in ((['mlsk', 'app', 'wizard'], '', False), (['mlsk', 'telegram', 'setup'], 'telegram', True), (['mlsk', 'internal', 'cert'], '', True)):
            for error in (EOFError(), interaction.Paused()):
                stream = io.StringIO()
                with self.subTest(argv=argv, error=error), patch.dict(os.environ, {'COLUMNS': '80', 'MLSK_PHASE': phase}), patch.object(sys, 'argv', argv), \
                        patch.object(main, 'main', side_effect=error), contextlib.redirect_stdout(stream):
                    with self.assertRaises(SystemExit) as ended:
                        main.entry()
                    self.assertEqual(ended.exception.code, 3)
                    self.assertEqual('bash install.sh continue' in stream.getvalue(), paused)
                    self.assertEqual('  Stopped.\n' in stream.getvalue(), not paused)


class StepOne(unittest.TestCase):
    """The start of the installation says nothing about what is in order, and every step has a blank line below its note."""

    def run_script(self, *arguments, sudo='exit 0', groups='docker'):
        import tempfile
        from _shell_fixture import executable, fixture
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            env = {**fixture(root), 'COLUMNS': '80', 'LC_ALL': 'C.UTF-8', 'TERM': 'dumb'}
            env.pop('MLSK_OUT_STATE', None)
            with (root / 'scripts/common.sh').open('a') as stream:
                stream.write('check_host() { :; }\n')
            executable(root, 'sudo', sudo)
            executable(root, 'docker', 'exit 0')
            executable(root, 'getent', 'exit 0')
            executable(root, 'id', f'echo {groups}')
            return subprocess.run(['bash', str(ROOT / 'scripts/permissions.sh'), str(root), *arguments], env=env, capture_output=True, text=True)

    def test_the_installation_is_quiet_when_the_access_works(self):
        result = self.run_script('--quiet')
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, '', ''))
        self.assertIn('✓ Administrator access is ready', self.run_script().stdout)

    def test_a_problem_is_always_shown(self):
        result = self.run_script('--quiet', sudo='exit 1')
        self.assertEqual(result.returncode, 1)
        self.assertIn('has no working sudo access', result.stderr)

    def test_output_that_is_not_on_the_screen_does_not_add_a_blank_line(self):
        """Found on the Raspberry Pi: a hidden check between two headings left two blank lines."""
        hidden = f'python3 {ROOT}/src/terminal_format.py text "Host matches saved configuration."'
        for middle in (f'{hidden} >/dev/null', f'value="$({hidden})"', f'{hidden} | cat >/dev/null', f'bash -c \'source {ROOT}/scripts/terminal.sh; msg hidden >/dev/null\''):
            text = shell(f"section 'one'; {middle}; section 'two'").stdout
            self.assertIn('───\n\nTWO\n', text, middle)
        # What is on the screen still counts, on both streams.
        for middle in (hidden, f'{hidden} >&2'):
            result = shell(f"exec 2>&1; section 'one'; {middle}; section 'two'").stdout
            self.assertIn('configuration.\n\nTWO\n', result, middle)

    def test_a_part_that_runs_as_root_shares_the_last_line(self):
        """Found on the Raspberry Pi: sudo empties the environment, so the heading after `sudo ...` did not know what that part
        had printed last and lost its blank line."""
        line = f'python3 {ROOT}/src/terminal_format.py text'
        fake = '''mkdir -p "$T/bin"; printf '%s\\n' '#!/bin/bash' '[[ "$1" != -* ]] || exit 0' 'exec /usr/bin/env -i PATH="$PATH" LC_ALL=C.UTF-8 COLUMNS=80 TERM=dumb "$@"' >"$T/bin/sudo"; chmod +x "$T/bin/sudo"; PATH="$T/bin:$PATH"; '''
        before = "T=$(mktemp -d); " + fake + "section 'one'; note 'About 1 minute.'; msg ''; "
        for part, expected in ((f'sudo {line} "  Done"', '\n\n  Done\n\nTWO\n'),
                               (f'sudo {line} "  Done" ""', '  Done\n\nTWO\n'),
                               (f'sudo bash -c "source {ROOT}/scripts/terminal.sh; msg \'  Done\'"', '\n\n  Done\n\nTWO\n'),
                               (f'sudo NAME=value {line} "  Done"', '\n\n  Done\n\nTWO\n'),
                               (f'sudo {line} "  hidden" >/dev/null', 'About 1 minute.\n\nTWO\n')):
            text = shell(before + part + "; section 'two'; rm -rf \"$T\"").stdout
            self.assertIn(expected, text, part)
            self.assertNotIn('\n\n\n', text, part)

    def test_the_last_line_is_written_without_creating_the_file(self):
        """Root may not open a file of another user in /tmp for creation (fs.protected_regular), only an existing one."""
        import tempfile
        with tempfile.NamedTemporaryFile() as state, patch.dict(os.environ, {'MLSK_OUT_STATE': state.name}):
            flags, real = [], os.open
            with patch('os.open', lambda path, mode, *rest, **named: flags.append(mode) or real(path, mode, *rest, **named)):
                tf._remember(True)
            self.assertEqual(Path(state.name).read_text(), '1')
            self.assertEqual(len(flags), 1)
            self.assertFalse(flags[0] & os.O_CREAT)

    def test_a_heading_after_the_password_of_sudo_has_its_blank_line(self):
        once = "section 'one'; section 'two'"
        self.assertNotIn('\n\n\n', shell(once).stdout)
        asked = shell("section 'one'; echo '[sudo] password for rpi:'; after_prompt; section 'two'").stdout
        self.assertIn('[sudo] password for rpi:\n\nTWO\n', asked)

    def test_a_blank_line_below_the_note_of_a_step(self):
        text = (ROOT / 'scripts/common.sh').read_text()
        functions = text[text.index('MLSK_STEP_COUNT=10'):text.index('requires() {')]
        lines = shell(functions + "\nstep_heading 1 'About 1 minute.'\nok 'Done'").stdout.splitlines()
        self.assertEqual(lines[-3:], ['  About 1 minute.', '', '  ✓ Done'])


class StepTwo(unittest.TestCase):
    """What is installed is named first, with its source; then one line for each part, and the services by name."""

    def setUp(self):
        import tempfile
        from _shell_fixture import executable, fixture
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.env = {**fixture(self.root), 'COLUMNS': '80', 'LC_ALL': 'C.UTF-8', 'TERM': 'dumb'}
        self.env.pop('MLSK_OUT_STATE', None)
        self.executable = lambda name, text: executable(self.root, name, text)

    def run_shell(self, script):
        return subprocess.run(['bash', '-c', script], env=self.env, capture_output=True, text=True, stdin=subprocess.DEVNULL)

    def plan(self, installed, programs=()):
        self.executable('dpkg-query', 'for p; do :; done; case " ' + ' '.join(installed) + ' " in *" $p "*) printf installed;; esac')
        hide = 'command() { if [[ "$1" == -v ]]; then [[ " ' + ' '.join(programs) + ' " == *" $2 "* ]]; else builtin command "$@"; fi; }'
        return self.run_shell(f'set -eu\nROOT={ROOT}\nsource {ROOT}/scripts/terminal.sh\nsource {ROOT}/scripts/packages.sh\n{hide}\npackage_plan').stdout

    def test_the_plan_names_the_packages_their_source_and_what_is_here(self):
        text = self.plan(['ca-certificates', 'curl', 'gnupg', 'openssl', 'python3', 'python3-yaml', 'iproute2', 'util-linux', 'e2fsprogs'])
        self.assertEqual(text.strip('\n').splitlines(), [
            '  melSanKel will install these packages:', '',
            '  System        age, rclone, restic, openssh-client, smartmontools',
            '  Docker        docker-ce, docker-ce-cli, containerd.io, docker-buildx-plugin,',
            '                docker-compose-plugin (from download.docker.com)',
            '  Node.js       nodejs (from deb.nodesource.com)',
            '  Bitwarden     @bitwarden/cli (from npm)', '',
            '  Already here  ca-certificates, curl, gnupg, openssl, python3, python3-yaml,',
            '                iproute2, util-linux, e2fsprogs'])

    def test_what_is_here_already_moves_to_its_own_row(self):
        text = self.plan(['docker-ce'], programs=('node', 'bw'))
        self.assertNotIn('  Bitwarden ', text)
        self.assertRegex(text, r'Already here  docker-ce, nodejs, @bitwarden/cli')

    def test_nothing_is_said_when_nothing_is_missing(self):
        script = (ROOT / 'scripts/packages.sh').read_text()
        everything = ' '.join(re.search(name + r'_packages=\((.*)\)', script)[1] for name in ('base', 'docker')).split()
        self.assertEqual(self.plan(everything, programs=('node', 'bw')), '')

    def test_a_hidden_step_shows_only_a_failure(self):
        import steps
        import tempfile
        with tempfile.TemporaryDirectory() as temp:
            self.assertEqual(shown(steps.execute, temp, 'x', 'Updating package lists', ['true'], hidden=True), '')
            self.assertIn('✗ Updating package lists failed', shown(steps.execute, temp, 'x', 'Updating package lists', ['false'], hidden=True))

    def test_the_services_are_one_list_of_names(self):
        self.executable('docker', '[[ "$1" != image ]]')  # nothing is here yet
        with (self.root / 'scripts/common.sh').open('a') as stream:
            stream.write('check_host() { :; }\nneed_root() { :; }\ncomplete() { :; }\nrequires() { :; }\n')
        result = self.run_shell(f'bash {ROOT}/scripts/images.sh {self.root}')
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = result.stdout.strip('\n').splitlines()
        self.assertEqual(lines[0], '  Downloading services ...')
        self.assertIn("  ✓ What's Up Docker", lines)
        self.assertIn('  ✓ Beszel agent', lines)
        self.assertNotIn('louislam', result.stdout)

    def test_the_reconnect_notice_says_what_to_do_and_where(self):
        text = (ROOT / 'scripts/continue.sh').read_text()
        functions = text[text.index('reconnect_notice() {'):text.index('phase() {')]
        common = f'source {ROOT}/scripts/terminal.sh\ncfg() {{ case "$1" in system.username) echo rpi;; *) echo 192.0.2.20;; esac; }}\nHOME=/home/rpi\nROOT=/home/rpi/melSanKel\n'
        shown_lines = self.run_shell(common + functions + '\nreconnect_notice').stdout.splitlines()
        self.assertEqual(shown_lines[1], 'RECONNECT BEFORE THE NEXT STEP')
        self.assertEqual(shown_lines[4:], [
            '  Log in again to finish step 2.', '', '  Close this session:', '    exit',
            '  Connect again:', '    ssh rpi@192.0.2.20',
            '  After you log in, continue the installation:', '    cd ~/melSanKel && bash install.sh continue'])
        # What the restart does inside (updates, Docker, the memory count) says nothing to the owner (owner 26. 12. 2026).
        output = self.run_shell(common + functions + '\nreconnect_notice reboot').stdout
        self.assertIn('\n  The server needs one restart to finish step 2.\n\n  Restart the server:\n    sudo reboot\n', output)


class StepFour(unittest.TestCase):
    """DNS and the proxy: one line for the configuration, the services by name, one line for DNS."""

    def setUp(self):
        import tempfile
        from _shell_fixture import executable, fixture
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.env = {**fixture(self.root), 'COLUMNS': '80', 'LC_ALL': 'C.UTF-8', 'TERM': 'dumb'}
        self.env.pop('MLSK_OUT_STATE', None)
        with (self.root / 'scripts/common.sh').open('a') as stream:
            stream.write('need_root() { :; }\ncheck_host() { :; }\nrequires() { :; }\ncomplete() { echo "complete $1" >>"$ROOT/calls"; }\n')
        self.executable = lambda name, text: executable(self.root, name, text)

    def run_script(self, name):
        import shutil
        for copied in (name, 'lab-sources.sh'):
            shutil.copy(ROOT / 'scripts' / copied, self.root / 'scripts' / copied)
        return subprocess.run(['bash', str(self.root / 'scripts' / name), str(self.root)], env=self.env, capture_output=True, text=True, stdin=subprocess.DEVNULL)

    def test_the_configuration_is_one_line(self):
        with (self.root / 'scripts/common.sh').open('a') as stream:
            stream.write('run_step() { [[ "$1" == --done && "${@: -1}" == write ]] && ok "$2"; }\n')
        result = self.run_script('generate.sh')
        self.assertEqual((result.returncode, result.stderr), (0, ''))
        self.assertRegex(result.stdout, r'^  ✓ Configuration of \d+ services is ready\n$')
        self.assertEqual((self.root / 'calls').read_text(), 'complete generate\n')

    def test_a_configuration_that_failed_is_not_finished(self):
        with (self.root / 'scripts/common.sh').open('a') as stream:
            stream.write('run_step() { return 1; }\n')
        result = self.run_script('generate.sh')
        self.assertEqual((result.returncode, result.stdout, result.stderr), (1, '', ''))
        self.assertFalse((self.root / 'calls').exists())

    def test_nothing_is_said_about_dns_that_works(self):
        import dns_upstream
        works = lambda server, name='', **kw: True  # noqa: E731
        for quiet, expected in ((True, 0), (False, 1)):
            text = shown(dns_upstream.run, 'repair', str(ROOT), can=works, resolvers=[], upstreams=['9.9.9.9'], host_ip='192.0.2.20', quiet=quiet)
            self.assertEqual(text.count('resolves public names'), expected)
        script = (ROOT / 'scripts/dns-core.sh').read_text()
        self.assertTrue(script.index('repair "$ROOT" quiet') < script.index("ok 'DNS works for your services and the internet'") < script.index('complete dns-core'))


class StepSeven(unittest.TestCase):
    """All services of the core in one list, although every one is started by a command of its own."""

    def python(self, code, **env):
        full = {**os.environ, 'COLUMNS': '80', 'LC_ALL': 'C.UTF-8', 'TERM': 'dumb', 'PYTHONPATH': str(ROOT / 'src'), **env}
        full.pop('MLSK_OUT_STATE', None)
        result = subprocess.run([sys.executable, '-c', code], env=full, capture_output=True, text=True)
        self.assertEqual((result.returncode, result.stderr), (0, ''))
        return result.stdout

    def test_a_command_adds_only_the_name_of_its_service(self):
        code = ("import catalogue\nfrom cli import base\nfrom pathlib import Path\nimport tempfile\n"
                "base.ROOT=Path(tempfile.mkdtemp());(base.ROOT/'_lab').mkdir();catalogue.USER_UID=catalogue.USER_GID=0\n"
                "import os;os.fchown=lambda *a:None\n"
                "base.app=lambda slug:{'name':'Uptime Kuma','slug':slug}\nimport app_registry\napp_registry.is_user_app=lambda e:False\n"
                "import compose_files;compose_files.arguments=lambda *a,**k:[]\nimport subprocess\n"
                "subprocess.run=lambda *a,**k:subprocess.CompletedProcess(a,0,'','')\n"
                "%s")
        start = "base.compose('uptime-kuma','up','-d')"
        listed = code % ("with base.service_list('Starting services'):\n    " + start)
        self.assertIn('  ✓ Uptime Kuma is running\n', self.python(code % start))
        self.assertIn('Starting services ...', self.python(listed))
        for script in (code % start, listed):
            text = self.python(script, MLSK_SERVICE_LIST='1')
            self.assertIn('  ✓ Uptime Kuma (under 1 s)\n', text)
            self.assertNotIn('Starting services', text)
            self.assertNotIn('\n\n', text)

    def test_the_list_reaches_a_command_behind_sudo(self):
        script = ('command() { shift; "$@"; }; export MLSK_SERVICE_LIST=1; section one >/dev/null; '
                  "sudo bash -c 'echo \"list=$MLSK_SERVICE_LIST\"'")
        self.assertIn('list=1', shell(script).stdout)

    def test_the_parts_of_a_service_say_nothing_in_the_list(self):
        from cli import base, services
        import homepage_sync
        for in_list, expected in ((True, ''), (False, '  ✓ Homepage: 8 entries added\n')):
            with patch.object(base, 'IN_LIST', in_list), patch.object(homepage_sync, 'sync', lambda _root, _devices: ('ok', '', list(range(8)))):
                self.assertEqual(shown(services.homepage_repair, quiet=True), expected)
        for added, expected in (([], 'no entry is missing'), (['wud'], '1 entry added'), (['wud', 'ntfy'], '2 entries added')):
            with patch.object(homepage_sync, 'sync', lambda _root, _devices: ('ok', '', added)):
                self.assertEqual(shown(services.homepage_repair), f'  ✓ Homepage: {expected}\n')

    def test_the_repair_of_kuma_says_that_the_link_works(self):
        import cli.kuma as kuma
        account = {'AUTOKUMA__KUMA__USERNAME': 'someone', 'AUTOKUMA__KUMA__PASSWORD': 'x'}
        with patch.object(kuma, 'read_env', lambda path: account), patch.object(kuma, 'kuma_login_valid', lambda values: True), \
                patch.object(kuma.kuma_api, 'configure', lambda *_: None), patch.object(kuma.services, 'is_running', lambda slug: True), \
                patch.object(kuma.services, 'start', lambda slug: kuma.base.task(['true'], 'Starting AutoKuma', 'AutoKuma is running')), \
                patch.object(kuma.base, 'ROOT', self.logs()):
            self.assertEqual(shown(kuma.kuma_setup, repair=True), '  ✓ Uptime Kuma is connected, AutoKuma is running\n')
            self.assertEqual(shown(kuma.kuma_setup), '  ✓ AutoKuma is running\n')

    def logs(self):
        import tempfile
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        (Path(temp.name) / '_lab').mkdir()
        return Path(temp.name)


if __name__ == '__main__':
    unittest.main()
