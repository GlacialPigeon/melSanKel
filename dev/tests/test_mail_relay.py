"""`mlsk mail`: mail for the people on the list leaves the server. The way through real servers: dev/experiments/p8_mail.sh."""
import contextlib
import re
import smtplib
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'src'), str(Path(__file__).parent)]
import catalogue
import mail_relay
import people
import watch
import watch_settings
from _sample_config import sample_config
from cli import mail
from test_output_rules import shown

LISTED = {'people': [{'name': 'Ana Example', 'email': 'ana@example.com', 'roles': ['owner']}, {'name': 'Bor Example', 'email': 'Bor+x@example.com'}]}


class Server:
    """What a mail provider answers. `refuse`: the exception of one step."""
    def __init__(self, features=None, **refuse):
        self.features, self.refuse, self.sent, self.encrypted = {'starttls': '', 'auth': ' PLAIN LOGIN'} if features is None else features, refuse, [], False

    def __call__(self, name, port, timeout, context=None):
        self.name, self.port, self.encrypted = name, port, context is not None
        self.step('connect')
        self.esmtp_features = self.features
        return self

    def step(self, name):
        if name in self.refuse:
            raise self.refuse[name]

    def ehlo(self):
        pass

    def has_extn(self, name):
        return name in self.features

    def starttls(self, context):
        self.step('starttls')
        self.encrypted = True

    def login(self, user, password):
        assert self.encrypted, 'a password never leaves without encryption'
        self.step('login')

    def send_message(self, message):
        self.step('send')
        self.sent.append(message)

    def quit(self):
        pass


class Recipients(unittest.TestCase):
    def test_exactly_these_people(self):
        expression = mail_relay.recipients(['Ana.B@example.com', "o'neil+1@example.com", 'a|b@example.com'])
        for address, wanted in (('ana.b@example.com', True), ('ANA.B@EXAMPLE.COM', True), ("o'neil+1@example.com", True), ('a|b@example.com', True), ('anaxb@example.com', False),
                                ('ana.b@example.com.evil.org', False), ('xana.b@example.com', False), ('o', False), ('b@example.com', False)):
            self.assertEqual(bool(re.search(expression, address)), wanted, address)
        self.assertNotIn('\\', expression)
        self.assertIsNone(re.search(mail_relay.recipients([]), 'ana@example.com'), 'an empty list means nobody, not everybody')

    def test_the_expression_survives_the_env_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path, value = Path(folder) / '.env', mail_relay.recipients(["a$b'c^d+e@example.com"])
            catalogue.write_env(path, {'X': value})
            self.assertEqual(catalogue.read_env(path)['X'], value)


class TryOut(unittest.TestCase):
    def go(self, server, port=587):
        with patch.object(smtplib, 'SMTP', server), patch.object(smtplib, 'SMTP_SSL', server):
            return mail_relay.try_out('smtp.example.com', port, 'user', 'SECRET', 'noreply@example.com', 'ana@example.com')

    def test_it_is_sent_encrypted(self):
        for port in (587, 465):
            server = Server({'auth': ' LOGIN', **({'starttls': ''} if port == 587 else {})})
            self.assertEqual(self.go(server, port), 'login')
            self.assertEqual((server.sent[0]['From'], server.sent[0]['To'], server.encrypted), ('melSanKel <noreply@example.com>', 'ana@example.com', True))
        self.assertEqual(self.go(Server()), 'plain')

    def test_an_address_that_is_not_confirmed(self):
        for server, name in ((Server(send=smtplib.SMTPRecipientsRefused({'a': (550, b'5.7.1 recipient denied')})), 'smtp.mx.cloudflare.net'),
                             (Server(send=smtplib.SMTPRecipientsRefused({'a': (554, b'5.7.1 destination address is not a verified address')})), 'smtp.example.com'),
                             (Server(send=smtplib.SMTPDataError(554, b'sending only to verified addresses')), 'smtp.example.com')):
            with patch.object(smtplib, 'SMTP', server), self.assertRaises(mail_relay.Unconfirmed):
                mail_relay.try_out(name, 587, 'user', 'SECRET', 'noreply@example.com', 'ana@example.com')

    def test_every_refusal_is_one_sentence(self):
        sender = 'The mail server does not accept noreply@example.com as the sender'
        for server, said in ((Server(connect=OSError()), 'The mail server does not answer'), (Server({'auth': 'PLAIN'}), 'The mail server offers no encryption on this port, so the password is not sent'),
                             (Server(login=smtplib.SMTPAuthenticationError(535, b'no')), 'The mail server did not accept the username or the password'),
                             (Server(send=smtplib.SMTPSenderRefused(550, b'no', 'x')), sender),
                             (Server(send=smtplib.SMTPRecipientsRefused({'a': (554, b'<x>: Sender address rejected')})), sender),
                             (Server(send=smtplib.SMTPRecipientsRefused({'a': (550, b'no such user')})), 'The mail server does not accept mail for ana@example.com'),
                             (Server(send=smtplib.SMTPDataError(550, b'limit\r\nreached')), 'The mail server refused the message: limit reached'),
                             (Server(send=smtplib.SMTPServerDisconnected()), 'The mail server does not answer')):
            with self.assertRaises(mail_relay.Refused) as caught:
                self.go(server)
            self.assertEqual(str(caught.exception), said)


class Command(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        apps = catalogue.render(self.root, permissions=False, config=sample_config())
        self.sender = catalogue.EMAIL
        self.starts, self.broken = [], ()
        for item in (patch.object(mail.base, 'ROOT', self.root), patch.object(mail.base, 'require_root'), patch.object(mail.base, 'apps', lambda: apps),
                     patch.object(mail.base, 'compose', self.compose), patch.object(mail.backup_manager, 'operation_lock', contextlib.nullcontext),
                     patch.object(sys, 'stdin', types.SimpleNamespace(isatty=lambda: True))):
            item.start()
            self.addCleanup(item.stop)

    def compose(self, slug, *_arguments):
        self.starts.append(slug)
        if slug in self.broken and self.env('mailpit')['MP_SMTP_RELAY_HOST']:
            raise RuntimeError('not healthy')

    def env(self, slug):
        return catalogue.read_env(self.root / slug / '.env')

    def go(self, action, typed=(), passwords=(), refuse=()):
        typed, passwords, refuse = list(typed), list(passwords), list(refuse)

        def answer(*_arguments):
            if refuse and (problem := refuse.pop(0)):
                raise problem if isinstance(problem, Exception) else mail_relay.Refused(problem)
            return 'plain'
        with patch('builtins.input', lambda _p='': typed.pop(0)), patch('getpass.getpass', lambda _p: passwords.pop(0)), patch.object(mail_relay, 'try_out', answer):
            text = shown(mail._run, types.SimpleNamespace(action=action, value=None))
        self.assertEqual((typed, passwords), ([], []))
        self.assertNotIn('SECRET', text)
        return text

    ON = ('2', 'smtp.example.net', '', 'user@example.net', 'noreply@test-lab.duckdns.org')

    def test_on_and_off(self):
        people.save(self.root, LISTED)
        text = self.go('on', [*self.ON, '1', '1'], ['SECRET$1'])
        self.assertIn('MAIL\n────\n\n  Mail goes only to the people on your list. Everything else stays in Mailpit.\n  A mail provider sends it for this server.\n\n  Which one do you want to use?\n\n'
                      '  [1] Gmail\n      Mail comes from your Gmail address.\n  [2] Another provider, also with your own domain\n\n', text)
        self.assertIn('  Look in the help of your provider for "SMTP" or "outgoing mail".\n', text)
        self.assertIn('  Who gets the test message?\n\n  [1] Ana Example, ana@example.com\n  [2] Bor Example, Bor+x@example.com\n  [3] Everybody\n', text)
        self.assertIn('  ✓ The test message was sent to ana@example.com\n\n  Did it arrive? Look in the spam folder too.\n\n  [1] Yes, turn it on\n  [2] No, change the settings\n  [3] Not now, save nothing\n', text)
        self.assertIn('  ✓ Mail goes to the 2 people on your list\n', text)
        env = self.env('mailpit')
        self.assertEqual({name: env['MP_SMTP_RELAY_' + name] for name in ('HOST', 'PORT', 'TLS', 'STARTTLS', 'AUTH', 'USERNAME', 'PASSWORD')},
                         {'HOST': 'smtp.example.net', 'PORT': '587', 'TLS': 'false', 'STARTTLS': 'true', 'AUTH': 'plain', 'USERNAME': 'user@example.net', 'PASSWORD': 'SECRET$1'})
        self.assertTrue(re.search(env['MP_SMTP_RELAY_MATCHING'], 'bor+X@example.com'))
        self.assertEqual(self.starts, ['mailpit'], 'the sender did not change, so Vaultwarden is left alone')
        self.assertIn('Server  smtp.example.net:587', self.go(None))
        self.assertIn('All mail stays on this server', self.go('off'))
        self.assertEqual(mail_relay.saved(self.root), {})
        self.assertEqual({self.env('mailpit')[name] for name in mail_relay.OFF}, {''}, 'the password is gone too')

    def test_the_address_of_the_mailbox_is_offered_as_the_sender(self):
        people.save(self.root, LISTED)
        self.go('on', [*self.ON[:4], '', '1', '1'], ['SECRET'])
        self.assertEqual(self.env('mailpit')['MAIL_SENDER'], 'user@example.net')

    def test_gmail_needs_only_the_address_and_an_app_password(self):
        people.save(self.root, LISTED)
        text = self.go('on', ['1', 'me@gmail.com', '1', '1'], ['abcd efgh  ijkl mnop'])
        self.assertIn('  Your usual password does not work here. Create an app password:\n\n    https://myaccount.google.com/apppasswords\n', text)
        env = self.env('mailpit')
        self.assertEqual([env['MP_SMTP_RELAY_' + name] for name in ('HOST', 'PORT', 'USERNAME', 'PASSWORD')], ['smtp.gmail.com', '587', 'me@gmail.com', 'abcdefghijklmnop'])
        self.assertEqual(env['MAIL_SENDER'], 'me@gmail.com')

    def test_the_provider_of_the_domain_needs_only_a_token(self):
        people.save(self.root, LISTED)
        with patch.object(catalogue, 'PROVIDER', 'cloudflare'):
            text = self.go('on', ['1', 'me@gmail.com', '', '1', '1'], [' SECRET '])
            self.assertIn('  [1] Cloudflare\n      Mail comes from your own domain.', text)
            self.assertIn('  [2] Gmail\n      Mail comes from your Gmail address.\n  [3] Another provider\n', text)
            self.assertIn('\n\n    https://dash.cloudflare.com/?to=/:account/email-service/sending\n\n  2. On the free plan', text)
            self.assertIn('✗', text, 'the sender has to be in the domain')
            self.assertNotIn('Server for outgoing mail', text)
        env = self.env('mailpit')
        self.assertEqual([env['MP_SMTP_RELAY_' + name] for name in ('HOST', 'PORT', 'USERNAME', 'PASSWORD')], ['smtp.mx.cloudflare.net', '465', 'api_token', 'SECRET'])
        self.assertEqual(env['MAIL_SENDER'], 'noreply@' + catalogue.DOMAIN)
        self.assertTrue(mail_relay.through_cloudflare(self.root))

    def test_everybody_and_who_has_not_confirmed_the_address(self):
        people.save(self.root, LISTED)
        not_yet = mail_relay.Unconfirmed('Your mail provider sends only to confirmed addresses, and x is not confirmed yet')
        text = self.go('on', [*self.ON, '3', '1'], ['SECRET'], ['', not_yet])
        self.assertIn('  ✓ Ana Example  sent\n  ✗ Bor Example  has not confirmed the address yet, so no mail goes there\n', text)
        self.assertNotIn('Change the settings', text)
        self.assertIn('Bor Example gets no mail until the address is confirmed.', ' '.join(text.split()))
        self.assertTrue(mail_relay.saved(self.root), 'one that is not confirmed does not stop the others')
        self.go('off')
        text = self.go('on', [*self.ON, '2', '2', '2', '1'], ['SECRET'], [not_yet, not_yet])
        self.assertTrue(mail_relay.saved(self.root), 'the settings are right, so they can be kept')
        self.assertIn('  The settings are right.', text)
        self.assertIn('  [1] Turn it on\n  [2] Try again\n  [3] Not now, save nothing\n', text, 'the password is asked only once')
        logs = ['', '[relay] error: 554 "5.7.1 destination address is not a verified address"']

        def run(argv, **_options):
            return types.SimpleNamespace(stdout='127.0.0.1:1025\n' if argv[1] == 'port' else logs.pop(0), stderr='')
        with patch.object(mail.subprocess, 'run', run), patch.object(mail.smtplib, 'SMTP') as smtp:
            text = self.go('test', ['3'])
        self.assertEqual(smtp.return_value.__enter__.return_value.send_message.call_count, 2)
        self.assertIn('  ✓ Ana Example  sent\n  ✗ Bor Example  has not confirmed', text)

    def test_another_sender_reaches_every_service_that_sends(self):
        people.save(self.root, LISTED)
        self.go('on', [*self.ON[:4], 'office@example.net', '1', '1'], ['SECRET'])
        self.assertEqual((self.env('vaultwarden')['SMTP_FROM'], self.starts), ('office@example.net', ['mailpit', 'vaultwarden']))
        self.go('off')
        self.assertEqual(self.env('vaultwarden')['SMTP_FROM'], self.sender)

    def test_what_did_not_work_can_be_changed(self):
        people.save(self.root, {'people': LISTED['people'][:1]})
        text = self.go('on', [*self.ON, '1', '', '', '', '', '2', '', '', '', '', '3'], ['wrong', 'SECRET', 'SECRET'], ['The mail server does not answer', '', ''])
        self.assertIn('  ✗ The mail server does not answer\n\n  [1] Change the settings\n  [2] Not now, save nothing\n', text)
        self.assertEqual((mail_relay.saved(self.root), self.starts), ({}, []), 'nothing is saved before the person says that it arrived')

    def test_mailpit_that_does_not_start_leaves_everything_as_it_was(self):
        people.save(self.root, LISTED)
        before, self.broken = self.env('mailpit'), ('mailpit',)
        with self.assertRaises(RuntimeError):
            self.go('on', [*self.ON, '1', '1'], ['SECRET'])
        self.assertEqual(self.env('mailpit'), before)

    def test_nobody_is_on_the_list(self):
        with self.assertRaises(SystemExit):
            self.go('on')

    def test_the_list_changes(self):
        people.save(self.root, LISTED)
        mail.refresh()
        self.assertEqual(self.starts, [], 'mail is off')
        self.go('on', [*self.ON, '1', '1'], ['SECRET'])
        people.save(self.root, {'people': LISTED['people'][:1]})
        mail.refresh()
        mail.refresh()
        self.assertEqual(self.starts, ['mailpit'] * 2)
        self.assertIsNone(re.search(self.env('mailpit')['MP_SMTP_RELAY_MATCHING'], 'bor+x@example.com'))

    def test_the_checks_of_the_server_find_a_refused_message(self):
        import watch as module
        host = module.Host(self.root)
        log = ['time="x" level=info msg="[relay] enabling message relaying"']
        host.run = lambda args, timeout=20: (0, '\n'.join(log))
        ctx = module.Context(host, watch_settings.defaults(), module.new_state(), 0, readonly=True)
        self.assertEqual(watch.check_mail(ctx), [], 'mail is off')
        people.save(self.root, LISTED)
        self.go('on', [*self.ON, '1', '1'], ['SECRET'])
        self.assertEqual(watch.check_mail(ctx)[0].state, 'ok')
        for line, why in (('[relay] error: error response to AUTH command: 535 \\"5.7.8 Error: authentication failed\\"', 'it does not accept the username or the password'),
                          ('error response to RCPT command: 554 Sender address rejected"\nmsg="[relay] error: error response to DATA command: 554', 'it does not accept the sender'),
                          ('[relay] error: error connecting to x:587: dial tcp: no such host', 'it does not answer'), ('[relay] error: something else', 'it refused the message')):
            log.append(f'msg="{line}"')
            reading = watch.check_mail(ctx)[0]
            self.assertEqual((reading.state, reading.detail), ('warning', f'The mail server did not take a message, {why}. The message is still in Mailpit.'))
        log.append('msg="[relay] error: error response to DATA command: 554 \\"5.7.1 destination address is not a verified address; sending only to verified addresses\\""')
        reading = watch.check_mail(ctx)[0]
        self.assertIn('one of the people has not confirmed theirs yet', reading.detail)
        self.assertEqual(reading.advice, 'See who it is: sudo mlsk mail test, then Everybody')
        self.assertIn('mail', watch.TEXT)


if __name__ == '__main__':
    unittest.main()
