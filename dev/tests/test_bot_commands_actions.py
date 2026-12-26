"""The actions of phase 5 (5.2, 5.3): each one is off by default, asks first, and the dangerous ones ask twice behind their own switch."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'src'), str(Path(__file__).parent)]
from _bot_fakes import Chat


def confirm_and_run(chat, command):
    chat.say(command)
    chat.press(chat.confirm_button())


class Switches(unittest.TestCase):
    ACTIONS = ('/mute 2h', '/signups 1h', '/stop_service vaultwarden', '/selftest', '/start_service vaultwarden')
    DANGER = ('/reboot', '/update_all')

    def test_everything_is_off_by_default(self):
        chat = Chat()
        for command in self.ACTIONS + self.DANGER:
            self.assertIn('Actions are off', chat.say(command), command)
        self.assertEqual(chat.device.ran, [])

    def test_actions_on_danger_off(self):
        chat = Chat(actions=True)
        for command in self.DANGER:
            self.assertIn('Dangerous actions are off', chat.say(command), command)
        self.assertEqual(chat.device.ran, [])

    def test_danger_on_but_actions_off_is_still_off(self):
        chat = Chat(actions=False, danger=True)
        self.assertIn('Actions are off', chat.say('/reboot'))

    def test_nothing_runs_before_the_button(self):
        chat = Chat(actions=True, danger=True)
        for command in ('/mute 2h', '/signups 1h', '/stop_service vaultwarden', '/selftest', '/start_service vaultwarden', '/reboot'):
            chat.say(command)
        self.assertEqual(chat.device.ran, [])


class Mute(unittest.TestCase):
    def test_mute_after_confirm(self):
        chat = Chat(actions=True)
        text = chat.say('/mute 2h')
        self.assertIn('Mute messages for 2 h?', text)
        self.assertIn('Critical ones still come', text)
        chat.press(chat.confirm_button())
        self.assertEqual(chat.device.ran, ['mute 7200'])
        self.assertIn('Muted, only critical ones still come', chat.api.edited[-1][2])

    def test_mute_all_says_what_it_means(self):
        chat = Chat(actions=True)
        self.assertIn('Critical ones too', chat.say('/mute 30m all'))
        chat.press(chat.confirm_button())
        self.assertEqual(chat.device.ran, ['mute 1800 all'])

    def test_a_wrong_time_is_explained_and_nothing_is_asked(self):
        chat = Chat(actions=True)
        for bad in ('/mute soon', '/mute 99h', '/mute 0m', '/mute 2h all all'):
            self.assertTrue(chat.say(bad).startswith(('Use minutes', 'The time is', 'Say for how long')), bad)
        self.assertEqual(chat.device.ran, [])

    def test_off_needs_no_confirmation_and_works_while_a_backup_runs(self):
        chat = Chat(actions=True)
        chat.device.is_busy = True
        chat.device.muted = {'until': 9999, 'all': False}
        self.assertEqual(chat.say('/mute off'), 'Messages come again.')
        self.assertEqual(chat.device.ran, ['unmute'])

    def test_mute_works_while_a_backup_runs(self):
        chat = Chat(actions=True)
        chat.device.is_busy = True
        chat.say('/mute 1h')
        chat.press(chat.confirm_button())
        self.assertEqual(chat.device.ran, ['mute 3600'])

    def test_without_an_argument_it_says_the_state(self):
        chat = Chat(actions=True)
        self.assertIn('Messages are not muted.', chat.say('/mute'))


class OneWord(unittest.TestCase):
    """Telegram ends a command at a space, so a tap on `/signups 1h` sent `/signups`. With `_` the whole command is sent."""

    def test_the_value_is_part_of_the_word(self):
        for word, ran in (('/signups_1h', 'signups open 60'), ('/signups_close', 'signups close'), ('/mute_2h', 'mute 7200'), ('/mute_2h_all', 'mute 7200 all'),
                          ('/restart_vaultwarden', 'restart vaultwarden'), ('/stop_service_vaultwarden', 'stop vaultwarden'), ('/update_mailpit', 'update mlsk-mailpit'),
                          ('/restart_vaultwarden@melsankel_x1y2_bot', 'restart vaultwarden'), ('/RESTART_Vaultwarden', 'restart vaultwarden')):
            with self.subTest(word=word):
                chat = Chat(actions=True, danger=True)
                chat.device.until = 5000 if 'close' in word else None
                chat.say(word)
                self.assertEqual(chat.device.ran, [], 'a tap still asks first')
                chat.press(chat.confirm_button())
                self.assertEqual(chat.device.ran, [ran])

    def test_a_command_of_its_own_stays_whole(self):
        chat = Chat(actions=True, danger=True)
        chat.device.rows = []
        self.assertIn('There are no patch updates', chat.say('/update_all'))
        self.assertIn('Make a backup now?', chat.say('/backup_now'))
        for unknown in ('/status_x', '/backup_x', '/start_x', '/signup_1h', '/_', '/mutes_2h'):
            self.assertIn('There is no such command', chat.say(unknown), unknown)

    def test_a_name_with_a_dash(self):
        chat = Chat()
        chat.device.app_rows.append({'slug': 'uptime-kuma', 'name': 'Uptime Kuma', 'kind': 'core', 'state': 'RUNNING', 'url': '', 'deployment': '', 'backup': ''})
        chat.device.app_rows.append({'slug': 'my-blog', 'name': 'Diary', 'kind': 'user', 'state': 'RUNNING', 'url': '', 'deployment': 'deployed', 'backup': ''})
        self.assertIn('Logs: /logs_uptime_kuma', chat.say('/app_uptime_kuma'))
        self.assertIn('<b>Diary</b>', chat.say('/app_my_blog'))
        chat.say('/logs_uptime_kuma')
        self.assertEqual(chat.device.ran, ['logs uptime-kuma'])

    def test_a_name_that_is_too_long_for_a_tap(self):
        import bot_text
        self.assertEqual(bot_text.command('logs', 'a' * 27), '/logs_' + 'a' * 27)
        self.assertEqual(bot_text.command('logs', 'a-b' * 10), '/logs ' + 'a-b' * 10)

    def test_the_buttons_of_mute(self):
        chat = Chat(actions=True)
        self.assertIn('Messages are not muted.\nMute them for how long?', chat.say('/mute'))
        self.assertEqual([[button['text'] for button in row] for row in chat.api.sent[-1][2]], [['30 minutes'], ['2 hours'], ['8 hours']])
        chat.press('pick:mute:2h')
        chat.press(chat.confirm_button())
        self.assertEqual(chat.device.ran, ['mute 7200'])
        chat.say('/mute')
        self.assertEqual(chat.api.sent[-1][2][0][0]['text'], 'End it now')
        chat.press('pick:mute:off')  # needs no confirmation, as `/mute_off`
        self.assertEqual((chat.device.ran[-1], chat.api.edited[-1][2]), ('unmute', 'Messages come again.'))


class Blocking(unittest.TestCase):
    def test_a_pause_from_the_buttons(self):
        chat = Chat(actions=True)
        self.assertEqual(chat.say('/blocking'), 'Pi-hole blocks ads and trackers.\nPause it for how long?')
        self.assertEqual([[button['text'] for button in row] for row in chat.api.sent[-1][2]], [['5 minutes'], ['30 minutes'], ['2 hours']])
        chat.press('pick:blocking:5m')
        self.assertEqual(chat.api.edited[-1][2], 'Pause blocking for 5 minutes?\nUntil then ads and trackers come through on all devices.')
        self.assertEqual(chat.device.ran, [])
        chat.press(chat.confirm_button())
        self.assertEqual(chat.device.ran, ['blocking off 300'])
        self.assertRegex(chat.api.edited[-1][2], r'^✅ Blocking is paused for 5 minutes, then it turns on by itself \(\d\d:\d\d\)\nTurn it on now: /blocking_on$')

    def test_while_it_is_paused(self):
        chat = Chat(actions=True)
        chat.device.block = {'on': False, 'left': 130.4}
        self.assertEqual(chat.say('/blocking'), 'Blocking is paused for 3 minutes more.\nTurn it on, or pause it from now:')
        chat.press('pick:blocking:on')  # needs no confirmation
        self.assertEqual((chat.device.ran, chat.api.edited[-1][2]), (['blocking on'], 'Pi-hole blocks ads and trackers again.'))
        chat.device.block = {'on': False, 'left': None}  # turned off in Pi-hole itself
        self.assertTrue(chat.say('/blocking').startswith('Blocking is off.\n'))
        chat.device.block = {'on': True, 'left': None}
        self.assertEqual(chat.say('/blocking_on'), 'Pi-hole was blocking already.')

    def test_a_typed_time(self):
        chat = Chat(actions=True)
        for typed, said in (('/blocking_10m', '10 minutes'), ('/blocking 1h', '1 hour'), ('/blocking_90m', '90 minutes'), ('/blocking_120m', '2 hours')):
            self.assertIn(f'for {said}?', chat.say(typed))
        for bad in ('/blocking_0m', '/blocking_25h', '/blocking_soon', '/blocking_5'):
            self.assertIn('from 1 minute to 24 hours', chat.say(bad), bad)
        chat.device.dns_error = 'Pi-hole is not running.'
        self.assertEqual(chat.say('/blocking'), 'Pi-hole is not running.')


class Allow(unittest.TestCase):
    def test_the_names_that_were_blocked_last_are_buttons(self):
        chat = Chat(actions=True)
        chat.device.blocked = ['ads.example.com', 'x' * 60 + '.example.com', *(f'n{number}.example.com' for number in range(20))]
        self.assertEqual(chat.say('/allow'), 'Which of these should open? They were blocked last.\nAnother one: /allow example.com')
        names = [row[0]['text'] for row in chat.api.sent[-1][2]]
        self.assertEqual((names[:2], len(names)), (['ads.example.com', 'n0.example.com'], 8))
        self.assertTrue(all(len(row[0]['callback_data'].encode()) <= 64 for row in chat.api.sent[-1][2]))
        chat.press('pick:allow:ads.example.com')
        self.assertEqual(chat.api.edited[-1][2], 'Allow <b>ads.example.com</b> on all devices?')
        chat.press(chat.confirm_button())
        self.assertEqual(chat.device.ran, ['allow ads.example.com'])
        self.assertRegex(chat.api.edited[-1][2], r'^✅ ads\.example\.com is allowed \(\d\d:\d\d\)\nUndo it in Pi-hole, under Domains\.$')

    def test_a_typed_name_or_the_address_of_a_page(self):
        chat = Chat(actions=True)
        for typed in ('/allow shop.example.com', '/allow https://Shop.example.com/cart?id=1', '/allow shop.example.com.'):
            self.assertIn('Allow <b>shop.example.com</b>', chat.say(typed))
        for bad in ('/allow example', '/allow_example_com', '/allow a b.com; rm', '/allow -x.com', '/allow <b>.com'):
            self.assertEqual(chat.say(bad), 'Write the name of the page, for example: /allow example.com', bad)
        confirm_and_run(chat, '/allow known.example.com')
        self.assertIn('known.example.com was allowed already', chat.api.edited[-1][2])

    def test_nothing_was_blocked(self):
        chat = Chat(actions=True)
        chat.device.blocked = []
        self.assertEqual(chat.say('/allow'), 'Nothing was blocked lately.\nTo allow a page: /allow example.com')


class Signups(unittest.TestCase):
    def test_open_for_hours(self):
        chat = Chat(actions=True)
        self.assertIn('for 3 hours', chat.say('/signups 3h'))
        chat.press(chat.confirm_button())
        self.assertEqual(chat.device.ran, ['signups open 180'])

    def test_the_limits(self):
        chat = Chat(actions=True)
        for bad in ('/signups 0h', '/signups 5h', '/signups 25h', '/signups', '/signups 30m', '/signups x'):
            self.assertIn('for how long?', chat.say(bad), bad)
            self.assertEqual('1 to 4 hours' in chat.api.sent[-1][1], bad != '/signups', bad)
            # one below the other, as at /restart and /logs
            self.assertEqual([[button['text'] for button in row] for row in chat.api.sent[-1][2]], [['1 hour'], ['2 hours'], ['4 hours']])
        self.assertEqual(chat.device.ran, [])

    def test_the_state_comes_first_and_close_only_when_it_is_open(self):
        import vault_admin
        chat = Chat(actions=True)
        self.assertEqual(chat.say('/signups'), 'Vaultwarden does not accept new accounts.\nOpen it for how long?')
        self.assertEqual(chat.say('/signups_close'), 'Registration was closed already.')
        self.assertIsNone(chat.api.sent[-1][2], 'nothing to confirm')
        for until, text in ((5000, f'Vaultwarden accepts new accounts until {vault_admin.clock(5000)}.'), (0, 'Vaultwarden accepts new accounts.')):
            chat.device.until = until
            self.assertEqual(chat.say('/signups'), text + '\nClose it, or open it again from now:')
            self.assertEqual([row[0]['text'] for row in chat.api.sent[-1][2]], ['Close now', '1 hour', '2 hours', '4 hours'])
        chat.press('pick:signups:close')
        chat.device.until = None  # its time was over before the button was pressed
        chat.press('pick:signups:close')
        self.assertEqual((chat.api.edited[-1][2], chat.device.ran), ('Registration was closed already.', []))

    def test_close(self):
        chat = Chat(actions=True)
        chat.device.until = 5000
        chat.say('/signups close')
        chat.press(chat.confirm_button())
        self.assertEqual(chat.device.ran, ['signups close'])


class StartStop(unittest.TestCase):
    def test_stop_and_start_ask_first(self):
        chat = Chat(actions=True)
        confirm_and_run(chat, '/stop_service vaultwarden')
        confirm_and_run(chat, '/start_service pihole')
        self.assertEqual(chat.device.ran, ['stop vaultwarden', 'start pihole'])

    def test_what_is_so_already_is_only_said(self):
        chat = Chat(actions=True, danger=True)
        for command, text in (('/start_service_vaultwarden', 'Vaultwarden runs already.'), ('/stop_service_pihole', 'Pi-hole was stopped already.'), ('/mute_off', 'Messages were not muted.')):
            self.assertEqual(chat.say(command), text)
            self.assertIsNone(chat.api.sent[-1][2])
        self.assertEqual(chat.device.ran, [])

    def test_only_the_services_it_is_about(self):
        chat = Chat(actions=True)
        names = lambda: [row[0]['text'] for row in chat.api.sent[-1][2]]
        chat.say('/start_service')
        self.assertEqual(names(), ['Pi-hole'])
        chat.say('/stop_service')
        self.assertEqual(names(), ['Vaultwarden', 'Blog'])
        for state, start, stop in (('RUNNING', 'All services run already.', None), ('NOT READY', 'All services run already.', None), ('STOPPED', None, 'All services are stopped already.'), ('ERROR', None, None)):
            for row in chat.device.app_rows:
                row['state'] = state
            for command, text in (('/start_service', start), ('/stop_service', stop)):
                reply = chat.say(command)
                self.assertEqual(reply if text else len(names()), text or 3, (state, command))

    def test_buttons_without_a_name(self):
        chat = Chat(actions=True)
        chat.say('/stop_service')
        self.assertEqual(chat.api.sent[-1][1], 'Stop which service?')
        chat.press('pick:stop_service:vaultwarden')
        self.assertIn('Stop <b>Vaultwarden</b>?', chat.api.edited[-1][2])
        self.assertEqual(chat.device.ran, [])

    def test_start_alone_is_help_as_telegram_sends_it(self):
        chat = Chat(actions=True)
        self.assertIn('<b>Look</b>', chat.say('/start'))
        self.assertEqual(len(chat.api.sent), 1, 'only the help, nothing is started or asked')
        self.assertEqual(chat.device.ran, [])

    def test_the_old_start_with_a_name_points_to_the_new_command(self):
        chat = Chat(actions=True)
        self.assertIn('To start a service: /start_service.', chat.say('/start vaultwarden'))
        self.assertEqual(chat.device.ran, [])

    def test_cancel_reboot_is_one_press_and_says_when_nothing_waits(self):
        chat = Chat(actions=True)
        self.assertEqual(chat.say('/cancel_reboot'), 'The restart is cancelled.')
        self.assertEqual(chat.device.ran, ['cancel_reboot'])
        chat = Chat(actions=True)
        chat.device.waiting = False
        self.assertEqual(chat.say('/cancel_reboot'), 'No restart or shutdown is waiting.')
        chat = Chat(actions=False)
        self.assertIn('Actions are off', chat.say('/cancel_reboot'))
        self.assertEqual(chat.device.ran, [])

    def test_pihole_needs_danger_and_two_presses(self):
        chat = Chat(actions=True)
        chat.device.app_rows[1]['state'] = 'RUNNING'
        self.assertIn('Dangerous actions are off', chat.say('/stop_service pihole'))
        chat = Chat(actions=True, danger=True)
        chat.device.app_rows[1]['state'] = 'RUNNING'
        chat.say('/stop_service pihole')
        chat.press(chat.confirm_button())
        self.assertIn('Dangerous.', chat.api.edited[-1][2])
        self.assertIn('no device in your network finds websites', chat.api.edited[-1][2])
        self.assertEqual(chat.device.ran, [])
        chat.press(chat.confirm_button())
        self.assertEqual(chat.device.ran, ['stop pihole'])

    def test_the_proxy_is_dangerous_too(self):
        chat = Chat(actions=True, danger=True)
        chat.device.app_rows.append({'slug': 'nginx-proxy-manager', 'name': 'Nginx Proxy Manager', 'kind': 'core', 'state': 'RUNNING', 'url': '', 'deployment': '', 'backup': ''})
        chat.say('/stop_service nginx-proxy-manager')
        chat.press(chat.confirm_button())
        self.assertEqual(chat.device.ran, [])
        self.assertIn('none of your services can be opened', chat.api.edited[-1][2])


class Selftest(unittest.TestCase):
    def test_selftest(self):
        chat = Chat(actions=True)
        confirm_and_run(chat, '/selftest')
        self.assertEqual(chat.device.ran, ['selftest'])
        self.assertIn('Result: 12 passed', chat.api.edited[-1][2])

    def test_refused_while_a_backup_runs(self):
        chat = Chat(actions=True)
        chat.device.is_busy = True
        self.assertIn('A backup or other work is running on the server', chat.say('/selftest'))


class Dangerous(unittest.TestCase):
    def test_reboot_asks_twice(self):
        chat = Chat(actions=True, danger=True)
        chat.say('/reboot')
        chat.press(chat.confirm_button())
        self.assertEqual(chat.device.ran, [])
        self.assertIn('restarts in one minute', chat.api.edited[-1][2])
        chat.press(chat.confirm_button())
        self.assertEqual(chat.device.ran, ['reboot'])

    def test_cancel_at_the_second_question(self):
        chat = Chat(actions=True, danger=True)
        chat.say('/reboot')
        chat.press(chat.confirm_button())
        data = chat.api.edited[-1][3][0][1]['callback_data']
        chat.press(data)
        self.assertEqual(chat.device.ran, [])
        self.assertEqual(chat.api.edited[-1][2], 'Cancelled, nothing was done.')

    def test_reboot_is_refused_while_a_backup_runs(self):
        chat = Chat(actions=True, danger=True)
        chat.device.is_busy = True
        self.assertIn('A backup or other work is running on the server', chat.say('/reboot'))

    def test_the_switch_turned_off_between_the_presses(self):
        chat = Chat(actions=True, danger=True)
        chat.say('/reboot')
        chat.robot.danger = False
        chat.press(chat.confirm_button())
        self.assertEqual(chat.device.ran, [])
        self.assertIn('Dangerous actions are off', chat.api.edited[-1][2])

    def test_update_all_updates_patch_only(self):
        chat = Chat(actions=True, danger=True)
        text = chat.say('/update_all')
        self.assertIn('There are no patch updates', text)  # the only patch update is What's Up Docker itself
        chat.device.rows.append({'app': 'Ntfy', 'container': 'mlsk-ntfy', 'id': 'c4', 'current': '2.1.0', 'new': '2.1.1', 'kind': 'patch', 'link': '', 'self': False})
        chat.device.rows.append({'app': 'Beszel', 'container': 'mlsk-beszel', 'id': 'c5', 'current': '1.0', 'new': '1.0.1', 'kind': 'patch', 'link': '', 'self': False})
        chat.say('/update_all')
        self.assertIn('Update 2 services with a patch update?', chat.api.sent[-1][1])
        self.assertNotIn('Mailpit', chat.api.sent[-1][1])
        chat.press(chat.confirm_button())
        self.assertEqual(chat.device.ran, [])
        chat.press(chat.confirm_button())
        self.assertEqual(chat.device.ran, ['update mlsk-ntfy', 'update mlsk-beszel'])
        self.assertIn('2 of 2 updated', chat.api.edited[-1][2])

    def test_update_all_stops_at_the_first_failure(self):
        chat = Chat(actions=True, danger=True)
        chat.device.rows.append({'app': 'Ntfy', 'container': 'mlsk-ntfy', 'id': 'c4', 'current': '2.1.0', 'new': '2.1.1', 'kind': 'patch', 'link': '', 'self': False})
        chat.device.rows.append({'app': 'Beszel', 'container': 'mlsk-beszel', 'id': 'c5', 'current': '1.0', 'new': '1.0.1', 'kind': 'patch', 'link': '', 'self': False})
        chat.device.run_update = lambda row: (chat.device.ran.append('update ' + row['container']) or False, 'broke')
        chat.say('/update_all')
        chat.press(chat.confirm_button())
        chat.press(chat.confirm_button())
        self.assertEqual(chat.device.ran, ['update mlsk-ntfy'])
        self.assertIn('Ntfy failed, so the others were not touched', chat.api.edited[-1][2])


class Menu(unittest.TestCase):
    def test_dangerous_commands_are_in_the_menu_only_with_both_switches(self):
        import telegram_bot as bot
        names = lambda a, d: [c['command'] for c in bot.menu(a, d)]  # noqa: E731
        self.assertNotIn('reboot', names(True, False))
        self.assertNotIn('reboot', names(False, True))
        self.assertIn('reboot', names(True, True))
        self.assertNotIn('mute', names(False, False))
        self.assertIn('mute', names(True, False))


if __name__ == '__main__':
    unittest.main()
