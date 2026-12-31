#!/usr/bin/env python3
"""Step 10: what was checked, then one short section for every topic that was chosen; a problem hides everything else."""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
import backup_settings
import final_summary
import telegram_bot

NAMES = ('Vaultwarden', 'Uptime Kuma', 'AutoKuma', 'ntfy', "What's Up Docker", 'Beszel', 'Pi-hole', 'Nginx Proxy Manager', 'Mailpit', 'Homepage')
COMPLETE = """
  ✓ All 10 services are running
  ✓ The backups are verified and run every day at 03:00

melSanKel - INSTALLATION COMPLETE
─────────────────────────────────

  Open the start page. It has a link to every service:

    https://home.lab.duckdns.org

  Everybody in your network can open Homepage, there is no login.
  Keep guests on a Wi-Fi of their own.

  Your logins are in Vaultwarden, in the folder melSanKel.
  Turn on two-step login there: Settings > Security > Two-step login

PHONES
──────

  At home a phone reaches your services by itself. Away from home it needs
  Tailscale.

    bash install.sh phones

YOUR OWN APPS
─────────────

  melSanKel starts the app and gives it an address and monitoring.

    sudo mlsk app wizard

AD BLOCKING
───────────

  Pi-hole can block ads on every device at home.
  In your router, set the DNS server to 192.0.2.13.
  Your services work without this too.

OTHER PEOPLE
────────────

  To let someone else use your services:

  1. Invite the person in the Tailscale admin console, page Users.
  2. Add them to the list, melSanKel makes their accounts:

       mlsk people

TELEGRAM BOT
────────────

  Your bot can also answer and do things.
  Turn on only what you need, from the top down:

    sudo mlsk telegram bot enable          answers, for example to /status
    sudo mlsk telegram bot actions enable  stop, restart or update a service
    sudo mlsk telegram bot danger enable   reboot the server, update everything

  Before it changes anything, the bot asks you to confirm.

COMMANDS
────────

  mlsk status   The state of the server on one page
  mlsk list     Your services and their addresses
  mlsk doctor   Finds out why something does not work
  mlsk updates  Shows which services have an update
  mlsk help     All commands
""".lstrip('\n')


class Summary(unittest.TestCase):
    def show(self, *, channel='both', outside='tailscale', provider='duckdns', stopped=(), local=True, bot=None, sleep=None, done=lambda name: True, targets=None, columns='80', tty=False, report=False):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / '_lab').mkdir()
            apps = [{'slug': 'homepage' if name == 'Homepage' else name, 'name': name, 'always': True,
                     'url': f'https://{"home" if name == "Homepage" else "x"}.lab.duckdns.org/'} for name in NAMES]
            apps.append({'slug': 'own', 'name': 'Own', 'always': False, 'url': ''})
            (root / '_lab/apps.json').write_text(json.dumps(apps))
            (root / '_lab/backup-result.json').write_text(json.dumps({'targets': targets or {'local': 'VERIFIED'}}))
            (root / '_lab/backup-settings.json').write_text(backup_settings.dump(
                backup_settings.new_settings(local={'path': '/srv/copies', 'mount': {}} if local else None)))
            cfg = {'paths': {'stacks_dir': temp}, 'network': {'host_ip': '192.0.2.13'}, 'domain': {'provider': provider}, 'notifications': {'channel': channel}, 'access': {'outside': outside}}
            if report:(root / 'melSanKel-changes.txt').write_text('x')
            out = io.StringIO()
            out.isatty = lambda: tty
            with patch.object(final_summary, 'load', lambda: cfg), patch.object(final_summary, 'is_done', done), \
                    patch.object(final_summary.subprocess, 'run', return_value=SimpleNamespace(stdout='')), \
                    patch.object(final_summary, 'service_state', lambda _root, app, _live: 'STOPPED' if app['name'] in stopped else 'RUNNING'), \
                    patch.object(final_summary, '_sleep_warning', lambda: sleep), patch.object(final_summary.Path, 'home', lambda: root), \
                    patch.object(telegram_bot, 'settings', lambda _root: bot or {'enabled': False, 'actions': False, 'danger': False}), \
                    patch.dict(os.environ, {'COLUMNS': columns, 'LC_ALL': 'C.UTF-8', 'TERM': 'xterm'}), redirect_stdout(out):
                code = final_summary.main()
        return code, out.getvalue()

    def test_the_whole_text(self):
        code, text = self.show()
        self.assertEqual(code, 0)
        self.assertEqual(text, COMPLETE)
        self.assertTrue(all(len(line) < 80 for line in text.splitlines()))

    def test_the_file_with_the_changes(self):
        self.assertEqual(self.show(report=True)[1], COMPLETE + '\n  Everything that was changed on this server is in a text file. Read it with:\n\n'
                                                               '    cat ~/melSanKel-changes.txt\n\n')

    def test_without_tailscale_it_is_not_named(self):
        _, text = self.show(outside='none')
        self.assertNotIn('Tailscale', text)
        self.assertIn('  A phone in your network reaches your services by itself.\n', text)
        self.assertIn('  Add them to the list, melSanKel makes their accounts:\n\n    mlsk people\n', text)

    def test_the_dns_of_a_local_domain_is_no_choice(self):
        text = self.show(provider='lan', outside='none')[1]
        self.assertNotIn('AD BLOCKING', text)
        self.assertIn('A phone in your network needs the certificate and the DNS of this server.', ' '.join(text.split()))

    def test_colours_do_not_move_the_columns(self):
        with patch.dict(os.environ):
            os.environ.pop('NO_COLOR', None)
            _, text = self.show(tty=True)
        self.assertIn('\033[36msudo mlsk telegram bot enable\033[0m          answers', text)

    def test_what_the_bot_may_do_is_said_at_the_right_switch(self):
        import plugins
        kinds = {module.ID: module.KIND for module in plugins.load('bot_commands')}
        self.assertEqual({kinds[name] for name in ('stop_service', 'restart', 'update')}, {'action'})
        self.assertEqual({kinds[name] for name in ('reboot', 'update_all')}, {'danger'})
        self.assertEqual(kinds['status'], 'read')

    def test_only_what_was_chosen(self):
        _, text = self.show(channel='ntfy')
        self.assertNotIn('TELEGRAM', text)
        self.assertNotIn('ntfy for the alerts', text)
        _, text = self.show(channel='telegram')
        self.assertIn('TELEGRAM BOT', text)
        self.assertNotIn('ntfy', text)
        self.assertIn('bash install.sh phones', text)
        _, text = self.show(bot={'enabled': True, 'actions': False, 'danger': False})
        self.assertNotIn('telegram bot enable', text)
        self.assertIn('telegram bot actions enable', text)
        _, text = self.show(bot={'enabled': True, 'actions': True, 'danger': True})
        self.assertNotIn('TELEGRAM', text)

    def test_no_backups_is_a_warning(self):
        code, text = self.show(local=False)
        self.assertEqual(code, 0)
        self.assertIn('! Backups are not set up. Without a backup your data cannot be restored', text)
        self.assertIn('mlsk backup configure', text)
        self.assertNotIn('verified', text)

    def test_a_desktop_that_sleeps_is_a_warning(self):
        self.assertIn('  ! It may go to sleep.\n\nmelSanKel - INSTALLATION COMPLETE', self.show(sleep='It may go to sleep.')[1])

    def test_a_problem_is_the_only_thing_shown(self):
        code, text = self.show(stopped=('Uptime Kuma',))
        self.assertEqual(code, 1)
        self.assertEqual(text, """
  ✓ The backups are verified and run every day at 03:00

melSanKel - INSTALLATION NEEDS ATTENTION
────────────────────────────────────────

  ! Services not running: Uptime Kuma (STOPPED)

    mlsk doctor

""".lstrip('\n'))
        for extra in ({'targets': {'local': 'FAILED'}}, {'done': lambda name: name != 'backup-timer'}):
            code, text = self.show(**extra)
            self.assertEqual(code, 1)
            self.assertNotIn('The backups are verified', text)
            self.assertIn('✓ All 10 services are running', text)


if __name__ == '__main__':
    unittest.main()
