"""5.10: the same contract for EVERY command in src/bot_commands/: owner, stranger, actions off, backup lock,
wrong argument, long output and a secret in the output. A new command file is picked up without a change here."""
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _bot_fakes as fakes
import bot_text
import telegram_bot as bot

SECRETS = ('hunter2secret', 'tk_abcdef123456', '123456789:AAHdqTcvCH1vGWJxfSeofSAs0K5PALDsaw0', 'AGE-SECRET-KEY-1QQQQQQQQQQQQQQQQQQQQQQQQQQ')
ALL = [c for c in bot.COMMANDS]


def everything_on(device=None):
    return fakes.Chat(actions=True, danger=True, device=device)


class Contract(unittest.TestCase):
    def test_every_command_has_the_parts_the_bot_needs(self):
        self.assertGreaterEqual(len(ALL), 20)
        for command in ALL:
            with self.subTest(command=command.name):
                module = command.module
                self.assertIn(command.kind, ('read', 'action', 'danger'))
                self.assertTrue(command.description and not command.description.endswith('.'), 'a short description without a full stop')
                self.assertTrue(callable(module.run))
                if command.kind != 'read':
                    self.assertTrue(hasattr(module, 'confirm') and hasattr(module, 'execute') or command.name in ('mute', 'signups', 'cancel_reboot'),
                                    'an action asks before it runs')

    def test_owner_gets_an_answer_to_every_command_with_everything_on(self):
        for command in ALL:
            with self.subTest(command=command.name):
                chat = everything_on()
                reply = chat.say('/' + command.name)
                self.assertTrue(reply, 'a reply, never silence')
                self.assertEqual([line for line in chat.log if 'failed' in line], [], 'no handler crashed')

    def test_a_stranger_gets_nothing_and_nothing_runs(self):
        for command in ALL:
            for argument in ('', ' vaultwarden', ' 2h'):
                with self.subTest(command=command.name, argument=argument):
                    chat = everything_on()
                    chat.say('/' + command.name + argument, user=7)
                    self.assertEqual(chat.api.sent, [])
                    self.assertEqual(chat.device.ran, [])

    def test_actions_off_closes_actions_and_danger_with_the_right_words(self):
        for command in ALL:
            if command.kind == 'read':
                continue
            with self.subTest(command=command.name, switch='actions'):
                chat = fakes.Chat(actions=False, danger=True)
                self.assertEqual(chat.say('/' + command.name + ' vaultwarden'), bot_text.ACTIONS_OFF)
                self.assertEqual(chat.device.ran, [])
            if command.kind == 'danger':
                with self.subTest(command=command.name, switch='danger'):
                    chat = fakes.Chat(actions=True, danger=False)
                    self.assertEqual(chat.say('/' + command.name), bot_text.DANGER_OFF)
                    self.assertEqual(chat.device.ran, [])

    def test_a_running_backup_holds_back_what_needs_the_machine_idle(self):
        for command in ALL:
            if not getattr(command.module, 'NEEDS_IDLE', True) or command.name in ('help',):
                continue
            with self.subTest(command=command.name):
                device = fakes.FakeDevice()
                device.is_busy = True
                device.rows.append({'app': 'Blog', 'container': 'mlsk-blog', 'id': 'c4', 'current': '1.0.0', 'new': '1.0.1', 'kind': 'patch', 'link': '', 'self': False})
                chat = everything_on(device)
                argument = {'update': ' mailpit', 'signups': ' 1h'}.get(command.name, ' vaultwarden' if command.name in ('restart', 'start_service', 'stop_service') else '')
                reply = chat.say('/' + command.name + (argument if command.kind != 'read' else ''))
                if command.kind == 'read':
                    self.assertTrue(reply)   # reading is allowed during a backup
                else:
                    self.assertIn('backup', reply.lower())
                    self.assertEqual(device.ran, [])

    def test_a_wrong_argument_never_runs_anything(self):
        wrong = ('zz-no-such-thing', 'vaultwarden; rm -rf /', '$(reboot)', '-1', '99999h', 'x' * 500)
        for command in ALL:
            if command.kind == 'read':
                continue
            for argument in wrong:
                with self.subTest(command=command.name, argument=argument[:20]):
                    chat = everything_on()
                    reply = chat.say(f'/{command.name} {argument}')
                    self.assertTrue(reply)
                    self.assertEqual(chat.device.ran, [], 'only a confirmed button may run something')

    def test_every_read_command_survives_a_wrong_argument(self):
        for command in ALL:
            if command.kind != 'read':
                continue
            with self.subTest(command=command.name):
                chat = everything_on()
                self.assertTrue(chat.say(f'/{command.name} no-such-thing; rm -rf /'))

    def test_long_output_is_split_below_the_limit(self):
        device = fakes.FakeDevice()
        device.log_text = '\n'.join(f'{n:05d} ' + 'y' * 90 for n in range(400))
        device.rows = [{'app': f'App{n}', 'container': f'mlsk-app{n}', 'id': f'c{n}', 'current': '1.0.0', 'new': '1.0.1', 'kind': 'patch', 'link': '', 'self': False}
                       for n in range(150)]
        device.app_rows = [{'slug': f'app{n}', 'name': f'Application number {n}', 'kind': 'user', 'state': 'RUNNING', 'url': f'https://app{n}.example.org',
                            'deployment': 'deployed', 'backup': 'everything'} for n in range(150)]
        device.history_rows = [{'time': 1000 - n, 'level': 'info', 'channel': 'ntfy', 'result': 'SENT', 'title': 'Message number %d with a long title' % n}
                               for n in range(200)]
        device.alerts = [('disk-%d' % n, 'warning', 1000.0, 'Something is wrong with number %d' % n) for n in range(80)]
        for command in ALL:
            with self.subTest(command=command.name):
                chat = everything_on(device)
                argument = ' vaultwarden' if command.name in ('logs', 'app') else ''
                chat.say(f'/{command.name}{argument}')
                self.assertTrue(chat.api.sent)
                for _, text, _ in chat.api.sent:
                    self.assertLessEqual(len(text), 4096)
                    self.assertEqual(text.count('<pre>'), text.count('</pre>'))

    def test_every_command_in_a_message_is_a_command_of_the_bot(self):
        import watch
        known = {command.name for command in ALL}
        for group, text in watch.COMMAND_FOR.items():
            self.assertTrue(text.startswith('/'), group)
            self.assertEqual(len(text.split()), 1, 'a tap sends only one word')
            self.assertIn(bot.split_command(text[1:], {command.name: command.module for command in ALL})[0], known, group)

    def test_no_reply_shows_a_command_that_a_tap_would_cut(self):
        names = '|'.join(command.name for command in ALL)
        for command in ALL:
            for word in ('', ' vaultwarden', ' blog', ' x', ' 2h', '_all'):
                chat = everything_on()
                chat.device.alerts = [('disk-system', 'warning', 1000.0, 'The disk is filling up')]
                chat.say('/' + command.name + word)
                for text in [*chat.api.texts(), *(edit[2] for edit in chat.api.edited)]:
                    self.assertNotRegex(text, rf'/({names}) (NAME|all|off|close|\d+[mh]|vaultwarden|blog)\b')

    def test_the_last_message_is_the_newest_of_all_not_only_of_the_checks(self):
        import cli.telegram as device_module
        system = device_module.BotSystem.__new__(device_module.BotSystem)
        system.host = type('Host', (), {'clock': lambda self: 5000})()
        rows = [{'time': 4900, 'result': 'MUTED'}, {'time': 4800, 'result': 'SENT'}, {'time': 100, 'result': 'SENT'}]
        for history, checked, expected in ((rows, 300, 4800), ([], 300, 300), (rows, 4850, 4850), ([], None, None)):
            with patch.object(device_module.watch, 'load_state', return_value={'last_sent': checked}), patch.object(device_module.watch, 'open_alerts', return_value=[]), \
                    patch.object(device_module.watch_settings, 'load', return_value={}), patch.object(device_module.watch, 'Context'), patch.object(device_module.watch, 'facts', return_value={}), \
                    patch.object(device_module.BotSystem, 'services', return_value=[]), patch.object(device_module.BotSystem, 'busy', return_value=False), \
                    patch.object(device_module.BotSystem, '_backup_age', return_value=None), patch.object(device_module.BotSystem, 'history', return_value=history):
                self.assertEqual(system.status()['last_sent'], expected)

    def test_the_result_of_the_selftest_names_what_failed(self):
        from cli.telegram import BotSystem
        good = '\n  Access\n    ✓ DNS  fine\n\n  36 passed, 0 failed.\n  Details: sudo mlsk selftest --all\n'
        self.assertEqual(BotSystem._selftest_text(good), 'All 36 tests passed')
        for cross, mark in (('✗', '!'), ('[X]', '[!]')):
            bad = f'\n  {cross} DNS: Pi-hole did not answer.\n  {mark} Backups: the last one is old.\n' + '\n  Server\n' + '    ✓ A line\n' * 20 + '\n  34 passed, 1 warning, 1 failed.\n  Details: sudo mlsk selftest --all\n'
            self.assertEqual(BotSystem._selftest_text(bad), '1 of 36 tests failed\n✗ DNS: Pi-hole did not answer.\n! Backups: the last one is old.\nEvery test, on the server: sudo mlsk selftest --all')
        self.assertTrue(BotSystem._selftest_text('  ! Backups: old\n  35 passed, 1 warning, 0 failed.\n').startswith('35 tests passed, 1 needs a look\n! Backups: old\n'))
        self.assertEqual(BotSystem._selftest_text('  ✗ A backup is running.\n'), '', 'it did not come to its end')

    def test_the_first_line_of_a_result_has_the_time(self):
        chat = everything_on()
        chat.device.run_selftest = lambda: (False, '1 of 36 tests failed\n✗ DNS: <no> answer.\nEvery test, on the server: sudo mlsk selftest --all')
        chat.say('/selftest')
        chat.press(chat.confirm_button())
        self.assertRegex(chat.api.edited[-1][2], r'^⚠️ 1 of 36 tests failed \(\d\d:\d\d\)\n✗ DNS: &lt;no&gt; answer\.\nEvery test, on the server: <code>sudo mlsk selftest --all</code>$')

    def test_the_time_a_restart_took_is_not_a_second_bracket(self):
        from cli.telegram import BotSystem
        system = BotSystem.__new__(BotSystem)
        with patch.object(BotSystem, '_listed', return_value=[{'slug': 'mailpit'}]):
            for call, output, text in ((system.run_restart, '  ✓ Mailpit was restarted (3 s)\n', 'Mailpit was restarted in 3 s'), (system.run_restart, '  ✓ Mailpit was restarted\n', 'Mailpit was restarted'),
                                       (system.run_start, '  ✓ Mailpit is running (4 s)\n', 'Mailpit is running'), (system.run_stop, '  ✓ Mailpit stopped (1 min 2 s)\n', 'Mailpit was stopped')):
                with patch('cli.telegram.subprocess.run', return_value=type('Done', (), {'returncode': 0, 'stdout': output, 'stderr': ''})()):
                    self.assertEqual(call('mailpit'), (True, text))

    def test_a_command_for_the_server_can_be_copied(self):
        for text, marked in (('See why: mlsk logs ntfy', 'See why: <code>mlsk logs ntfy</code>'),
                             ('Turn that off: sudo systemctl mask a.target b.target. Also set the power.', 'Turn that off: <code>sudo systemctl mask a.target b.target</code>. Also set the power.'),
                             ('Do this, then: mlsk repair dns\nmore', 'Do this, then: <code>mlsk repair dns</code>\nmore'), ('Set it up again: bash install.sh continue', 'Set it up again: <code>bash install.sh continue</code>'),
                             ('See why: docker logs wud-self-update', 'See why: <code>docker logs wud-self-update</code>'), ('sudo mlsk config set smart.usb on', '<code>sudo mlsk config set smart.usb on</code>'),
                             ('<pre>mlsk logs x</pre>', '<pre>mlsk logs x</pre>'), ("What's Up Docker logs in, /logs_mlsk stays", "What's Up Docker logs in, /logs_mlsk stays")):
            self.assertEqual(bot_text.copyable(text), marked)
            self.assertEqual(bot_text.copyable(marked), marked, 'a second time changes nothing')

    def test_a_secret_in_the_log_never_reaches_the_chat(self):
        """The real device layer: Compose output goes through trim_logs, then through the bot."""
        import cli.telegram as device_module
        lines = '\n'.join(['starting', 'DB_PASSWORD=' + SECRETS[0], 'Authorization: Bearer ' + SECRETS[1] + 'ZZZZZZZZZZ',
                           'bot ' + SECRETS[2], SECRETS[3], 'ready'])

        class Result:
            stdout, stderr, returncode = lines, '', 0

        system = device_module.BotSystem.__new__(device_module.BotSystem)
        with patch.object(device_module.BotSystem, '_listed', return_value=[{'slug': 'vaultwarden', 'name': 'Vaultwarden'}]), \
                patch.object(device_module.base, 'compose', return_value=Result()), \
                patch.object(device_module.BotSystem, 'busy', return_value=False):
            chat = fakes.Chat(actions=True, danger=True)
            chat.robot.system = system
            chat.robot.handle(fakes.message(42, '/logs vaultwarden'))
        shown = '\n'.join(chat.api.texts())
        self.assertIn('starting', shown)
        for secret in SECRETS:
            self.assertNotIn(secret, shown)


if __name__ == '__main__':
    unittest.main()
