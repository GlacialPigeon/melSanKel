#!/usr/bin/env python3
"""`mlsk logs`: the local time, the container only where there are several, no secrets, Ctrl+C ends it quietly."""
import contextlib
import io
import json
import os
import signal
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
os.environ['LC_ALL'] = 'C.UTF-8'
os.environ['TZ'] = 'Europe/Ljubljana'
time.tzset()
import service_log
import terminal_format

TOKEN = '11111111-2222-4333-8444-555555555555'


def followed(script, containers):
    """What the person sees when Compose writes the output of this shell script."""
    stream = io.StringIO()
    with patch.dict(os.environ, {'COLUMNS': '80'}), contextlib.redirect_stdout(stream):
        terminal_format.output('  before')
        service_log.follow('Homepage', ['sh', '-c', script], containers)
    return stream.getvalue().partition('  before\n')[2]


class Lines(unittest.TestCase):
    def test_the_time_is_local_and_the_container_is_left_out(self):
        self.assertEqual(service_log.readable('mlsk-homepage  | 2026-12-25T13:55:31.291234567Z \u2713 Ready in 0ms\n'), '2026-12-25 14:55  \u2713 Ready in 0ms')
        self.assertEqual(service_log.readable('mlsk-homepage  | 2026-07-01T23:30:00Z   deeper'), '2026-07-02 01:30    deeper')
        self.assertEqual(service_log.readable('mlsk-homepage  | 2026-12-25T13:55:31Z'), '2026-12-25 14:55  ')

    def test_several_containers_stand_in_a_column(self):
        line = 'mlsk-beszel        | 2026-12-25T13:55:31.291234567Z started'
        self.assertEqual(service_log.readable(line, 17), '2026-12-25 14:55  mlsk-beszel        started')

    def test_a_line_of_compose_itself_stays(self):
        self.assertEqual(service_log.readable('mlsk-homepage exited with code 0\n'), 'mlsk-homepage exited with code 0')

    def test_a_line_without_a_time_keeps_its_column(self):
        self.assertEqual(service_log.readable('mlsk-homepage  | second line'), ' ' * 18 + 'second line')

    def test_secrets_are_never_shown(self):
        stamp = 'mlsk-nginx-proxy-manager  | 2026-12-25T13:55:31.2Z '
        for text in (f"echo 'dns_duckdns_token={TOKEN}' > /etc/letsencrypt/credentials", f'"dns_provider_credentials":"dns_duckdns_token={TOKEN}"',
                     f'GET https://www.duckdns.org/update?domains=x&token={TOKEN}&txt=y', f'\x1b[36mtoken\x1b[0m=\x1b[32m{TOKEN}\x1b[0m'):
            shown = service_log.readable(stamp + text)
            self.assertNotIn(TOKEN, shown)
            self.assertIn('<redacted>', shown)

    def test_a_service_cannot_move_the_cursor_or_colour_the_terminal(self):
        self.assertEqual(service_log.readable('a  | 2026-12-25T13:55:31Z \x1b[2J\x1b[31mred\x1b[0m\x07\x1b]0;title\x07 end\tx\r\n'), '2026-12-25 14:55  red end\tx')

    def test_the_names_come_from_both_forms_of_compose(self):
        rows = [{'Name': 'mlsk-beszel'}, {'Name': 'mlsk-beszel-agent'}]
        for text in (json.dumps(rows), '\n'.join(map(json.dumps, rows)) + '\n'):
            self.assertEqual(service_log.containers(text), ['mlsk-beszel', 'mlsk-beszel-agent'])
        self.assertEqual(service_log.containers(''), [])


class Follow(unittest.TestCase):
    def test_the_whole_screen(self):
        script = "echo 'mlsk-homepage  | 2026-12-25T13:55:31.291234567Z ready'"
        self.assertEqual(followed(script, ['mlsk-homepage']),
                         '\nHOMEPAGE LOG\n────────────\n\n  The last 100 lines, new ones follow. Stop with Ctrl+C.\n\n  2026-12-25 14:55  ready\n')
        self.assertIn('  The last 100 lines of every container, new ones follow. Stop with Ctrl+C.\n', followed(script, ['mlsk-beszel', 'mlsk-beszel-agent']))

    def test_into_another_program_it_ends(self):
        """Found on the Debian VM: `mlsk logs vaultwarden | tail -3` never ended."""
        import cli.services as services
        for terminal in (True, False):
            asked = []
            with patch.object(services.base, 'app', lambda _slug: {'name': 'X'}), patch.object(services.base, 'compose', lambda *_a, **_k: subprocess.CompletedProcess([], 0, '')), \
                    patch.object(services.base, 'compose_command', lambda _slug, *args: list(args)), patch.object(services.service_log, 'follow', lambda *args: asked.append(args)), \
                    patch.object(services.sys, 'stdout', type('S', (io.StringIO,), {'isatty': lambda _self: terminal})()):
                services.show_logs('x')
            self.assertEqual(('-f' in asked[0][1], asked[0][3]), (terminal, terminal))
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream):
            service_log.follow('X', ['true'], [], False)
        self.assertIn('  The last 100 lines.\n', stream.getvalue())

    def test_a_failure_of_compose_is_not_hidden(self):
        with self.assertRaises(subprocess.CalledProcessError):
            followed('echo "no such project" >&2; exit 1', [])

    def test_ctrl_c_and_a_closed_pipe_end_it_quietly(self):
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import service_log\n"
                "service_log.follow('Homepage', ['sh', '-c', sys.argv[2]], ['mlsk-homepage']); print('  after')\n")
        endless = "while :; do echo 'mlsk-homepage  | 2026-12-25T13:55:31Z line'; sleep 0.02; done"
        for stop in ('ctrl-c', 'pipe'):
            process = subprocess.Popen([sys.executable, '-c', code, str(ROOT / 'src'), endless], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                       text=True, start_new_session=True)
            for _ in range(12):
                last = process.stdout.readline()
            if stop == 'pipe':
                process.stdout.close()
                error = process.stderr.read()
                process.wait(20)
            else:
                os.killpg(process.pid, signal.SIGINT)
                rest, error = process.communicate(timeout=20)
                self.assertTrue((last + rest).endswith('line\n\n  after\n'), (last + rest)[-60:])
            self.assertEqual((process.returncode, error), (0, ''), stop)


if __name__ == '__main__':
    unittest.main()
