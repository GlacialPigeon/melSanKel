"""Tab completion, `mlsk help TOPIC` and NO_COLOR (7.7)."""
import importlib
import argparse
import io
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
import completion  # noqa: E402
import cli.registry as registry  # noqa: E402
main = importlib.import_module('cli.main')
PARSER, _ = main.build_parser()
SLUGS = ['pihole', 'nginx-proxy-manager', 'wiki']
TOPICS = [registry.topic_of(t) for t, _ in registry.help_sections(advanced=True)]


def words(*typed):
    return completion.candidates(PARSER, list(typed), SLUGS, TOPICS)


class Completion(unittest.TestCase):
    def test_first_word_is_a_visible_command_and_never_an_internal_one(self):
        found = words('')
        self.assertIn('start', found)
        self.assertIn('self-update', found)
        for command in registry.internal():
            self.assertNotIn(command.name, found)
        self.assertNotIn('internal', found)

    def test_prefix_filters(self):
        self.assertEqual(words('st'), ['start', 'status', 'stop'])

    def test_service_argument_offers_the_services(self):
        self.assertEqual(words('start', ''), sorted(SLUGS))
        self.assertEqual(words('logs', 'n'), ['nginx-proxy-manager'])

    def test_nothing_more_after_the_service(self):
        self.assertEqual(words('start', 'pihole', ''), [])

    def test_app_actions_and_their_service(self):
        self.assertIn('deploy', words('app', ''))
        self.assertEqual(words('app', 'deploy', 'w'), ['wiki'])
        self.assertEqual(words('app', 'wizard', ''), [])

    def test_options(self):
        self.assertIn('--delete-data', words('app', 'remove', '--'))
        self.assertIn('--check', words('self-update', '--'))

    def test_help_offers_commands_and_topics(self):
        found = words('help', '')
        self.assertIn('start', found)
        self.assertIn('maintenance', found)
        self.assertEqual(words('help', 'start', ''), [])

    def test_a_missing_registry_gives_no_services(self):
        with tempfile.TemporaryDirectory() as temp:
            self.assertEqual(completion.slugs(temp), [])

    def test_slugs_are_read_from_the_registry(self):
        import json
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / '_lab').mkdir()
            (Path(temp) / '_lab/apps.json').write_text(json.dumps([{'slug': 'b'}, {'slug': 'a'}, {'nope': 1}]))
            self.assertEqual(completion.slugs(temp), ['a', 'b'])

    def test_the_shell_script_asks_the_hidden_command(self):
        script = (ROOT / 'scripts/mlsk.bash-completion').read_text()
        self.assertIn('mlsk internal complete --', script)
        self.assertIn('complete -o default -F _mlsk_complete mlsk', script)
        result = subprocess.run(['bash', '-n', str(ROOT / 'scripts/mlsk.bash-completion')], capture_output=True)
        self.assertEqual(result.returncode, 0)

    def test_the_script_is_installed_with_a_journal_entry(self):
        generate = (ROOT / 'scripts/generate.sh').read_text()
        self.assertIn('/etc/bash_completion.d/mlsk', generate)
        self.assertIn('journal file-before /etc/bash_completion.d/mlsk', generate)
        self.assertIn('journal file-after /etc/bash_completion.d/mlsk', generate)

    def test_the_command_runs_end_to_end(self):
        result = subprocess.run([sys.executable, str(ROOT / 'src/labctl.py'), 'internal', 'complete', '--', 'star'],
                                capture_output=True, text=True, env={**os.environ, 'RPI_LAB_ROOT': tempfile.gettempdir()})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.split(), ['start'])


class HelpTopic(unittest.TestCase):
    def run_help(self, name):
        out = io.StringIO()
        with redirect_stdout(out):
            main.help_topic(name)
        return out.getvalue()

    def test_a_command_shows_its_rows_and_the_options_they_do_not_name(self):
        text = self.run_help('start')
        self.assertIn('mlsk start SERVICE', text)
        self.assertNotIn('usage:', text)
        self.assertNotIn('Other options', text)
        self.assertIn('Other options: --full, --redact-identifiers', self.run_help('report'))
        for command in registry.visible():  # whatever a command takes, its help says it
            if command.rows:
                text = self.run_help(command.name)
                parser = argparse.ArgumentParser(add_help=False)
                if command.setup:
                    command.setup(parser)
                for option in (o for a in parser._actions for o in a.option_strings if o.startswith('--')):
                    self.assertIn(option, text, command.name)

    def test_a_section_shows_its_commands(self):
        text = self.run_help('services')
        self.assertIn('mlsk logs SERVICE', text)
        self.assertNotIn('mlsk backup', text)

    def test_every_section_has_a_topic_and_none_clashes_with_a_command(self):
        commands = {c.name for c in registry.visible()}
        self.assertEqual(len(set(TOPICS)), len(TOPICS))
        for topic in TOPICS:
            self.assertNotIn(topic, commands)

    def test_an_unknown_name_lists_the_topics(self):
        with self.assertRaises(SystemExit):
            with redirect_stdout(io.StringIO()), mock.patch('sys.stderr', new=io.StringIO()) as err:
                main.help_topic('nothing-like-it')
        self.assertIn('Topics:', err.getvalue())

    def test_the_main_help_is_short_and_leads_to_everything(self):
        out = io.StringIO()
        with redirect_stdout(out):
            main.help_message()
        text = out.getvalue()
        self.assertLess(len(text.splitlines()), 26)
        for topic in [*TOPICS, 'all']:
            self.assertIn('mlsk help ' + topic, text)
        self.assertEqual(set(registry.TOPIC_TEXT), set(TOPICS))
        usages = [usage for c in registry.visible() for _, _, usage, _ in c.rows]
        for command, _ in registry.EVERY_DAY:
            self.assertTrue(any(usage == command or usage.startswith(command + ' [') for usage in usages), command)

    def test_all_shows_every_command(self):
        text = ' '.join(self.run_help('all').split())
        for command in registry.visible():
            for _, _, usage, description in command.rows:
                self.assertIn(usage, text)
                self.assertIn(' '.join(description.split()), text)


class NoColor(unittest.TestCase):
    def test_no_color_wins_over_a_terminal(self):
        import terminal_format
        stream = mock.Mock()
        stream.isatty.return_value = True
        with mock.patch.dict(os.environ, {'TERM': 'xterm', 'NO_COLOR': '1'}):
            self.assertFalse(terminal_format.colors_enabled(stream))
            self.assertEqual(terminal_format.color('x', 'green', file=stream), 'x')
        env = {k: v for k, v in os.environ.items() if k != 'NO_COLOR'}
        env['TERM'] = 'xterm'
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertTrue(terminal_format.colors_enabled(stream))

    def test_an_empty_no_color_is_ignored(self):
        import terminal_format
        stream = mock.Mock()
        stream.isatty.return_value = True
        with mock.patch.dict(os.environ, {'TERM': 'xterm', 'NO_COLOR': ''}):
            self.assertTrue(terminal_format.colors_enabled(stream))

    def test_a_pipe_has_no_colour_or_spinner_codes(self):
        result = subprocess.run([sys.executable, str(ROOT / 'src/labctl.py'), 'help'], capture_output=True, text=True)
        self.assertNotIn('\033', result.stdout)


class AdvancedCommands(unittest.TestCase):
    ADVANCED = ('kuma-setup', 'kuma-channels', 'autokuma-login', 'ntfy-test', 'cert-check', 'validate')

    def test_the_main_help_leaves_them_out(self):
        out = io.StringIO()
        with redirect_stdout(out):
            main.help_message()
        text = out.getvalue()
        for name in self.ADVANCED:
            self.assertNotIn('mlsk ' + name, text)
        self.assertIn('mlsk help advanced', text)

    def test_the_advanced_topic_lists_them(self):
        out = io.StringIO()
        with redirect_stdout(out):
            main.help_topic('advanced')
        for name in self.ADVANCED:
            self.assertIn('mlsk ' + name, out.getvalue())

    def test_they_still_run_under_their_own_name(self):
        names = {c.name for c in registry.visible()}
        self.assertTrue(set(self.ADVANCED) <= names)

    def test_only_the_advanced_section_is_hidden(self):
        shown = [title for title, _ in registry.help_sections()]
        self.assertNotIn(registry.HIDDEN_SECTION, shown)
        self.assertEqual(shown[:1], ['GET STARTED'])
        self.assertIn(registry.HIDDEN_SECTION, [t for t, _ in registry.help_sections(advanced=True)])


if __name__ == '__main__':
    unittest.main()
