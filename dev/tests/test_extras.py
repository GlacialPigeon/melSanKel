"""The optional services: the choice, Paperless, the folder for scanners, `mlsk extra` and `mlsk scanner`. With real containers: dev/experiments/p10 and p11."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'src'), str(Path(__file__).parent)]
import yaml
import catalogue
import cli.base as base
import cli.extra as command
import cli.services as services
import extras
import people
import plugins
import setup_config
from _sample_config import sample_config

ON = {'services': 'paperless', 'paperless_languages': 'slv,eng'}
paperless, scanner = plugins.get('services', 'paperless'), plugins.get('services', 'scanner')


def config(chosen=None):
    return {**sample_config(), **({'extras': dict(chosen)} if chosen else {})}


class Choice(unittest.TestCase):
    def test_what_is_saved(self):
        self.assertEqual(extras.chosen(config()), [])
        added = extras.with_added(config(), 'paperless', {'paperless_languages': 'slv'})
        self.assertEqual(added, {'services': 'paperless', 'paperless_languages': 'slv'})
        both = extras.with_added(config(added), 'scanner')
        self.assertEqual((extras.chosen({'extras': both}), extras.problem(config(both))), (['paperless', 'scanner'], None))
        self.assertEqual(extras.without(config(both), 'scanner', 'paperless'), {'services': 'none', 'paperless_languages': 'slv'}, 'the answer waits for the next time')

    def test_languages_as_a_person_types_them(self):
        import ocr_languages
        for typed, codes in (('Slovenian, English', 'slv,eng'), ('slv,ENG', 'slv,eng'), ('greek', 'ell'), ('Serbian Latin', 'srp_latn'), ('chi_sim', 'chi_sim'), ('Dutch', 'nld'), ('German, deu', 'deu')):
            self.assertEqual(ocr_languages.read(typed), (codes, None))
        self.assertIsNotNone(ocr_languages.read(' , ')[1])

    def test_what_is_wrong(self):
        for wrong in ({'services': 'other'}, {'services': 'paperless'}, {'services': 'scanner'}, {'services': 'paperless,paperless', 'paperless_languages': 'slv'},
                      {'services': 'paperless', 'paperless_languages': 'xyz'}, {'services': 'paperless', 'paperless_languages': ''}):
            self.assertIsNotNone(extras.problem(config(wrong)), wrong)
            with self.assertRaises(ValueError):
                setup_config.validate(config(wrong))
        setup_config.validate(config(ON))

    def test_the_file_of_the_settings_keeps_it(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / 'private/config.toml'
            setup_config.save(file, config(ON))
            self.assertEqual(setup_config.load(file)['extras'], ON)

    def test_a_restore_on_a_new_server_keeps_it(self):
        import restore_install
        old = config(ON)
        facts = {'config': {**old, 'notifications': {'channel': 'both'}, 'images': {'mode': 'verified'}, 'meta': {'format_version': setup_config.FORMAT_VERSION}, 'paths': {'stacks_dir': setup_config.DEFAULT_STACKS}}}
        self.assertEqual(restore_install.settings(facts, {'system': old['system'], 'network': old['network']})['extras'], ON)


class Terminal(unittest.TestCase):
    def test_letters_that_the_terminal_cannot_show(self):
        """The question about the language names č: a terminal without that letter must not end the installation."""
        raw = io.BytesIO()
        with patch('builtins.input', lambda _p='': 'slv'), contextlib.redirect_stdout(io.TextIOWrapper(raw, encoding='latin-1')) as stream:
            self.assertEqual(extras.ask_option(plugins.get('services', 'paperless')), {'paperless_languages': 'slv'})
            stream.flush()
            self.assertIn('letters such as ? or ß can get lost in scans', raw.getvalue().decode('latin-1'))


class Installed(unittest.TestCase):
    """The generated folders, and the commands with stand-ins for Docker and the scripts."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(catalogue.configure, sample_config())
        self.root = Path(folder.name).resolve()
        self.file = self.root / 'private/config.toml'
        self.render(None)
        for item in (patch.object(base, 'ROOT', self.root), patch.object(base, 'HOST', catalogue.HOST), patch.object(base, 'DOMAIN', catalogue.DOMAIN), patch.object(setup_config, 'config_path', lambda: self.file), patch.object(command, '_generate', lambda: self.generate()),
                     patch.object(command, '_port_taken', lambda _port: False), patch.object(base.sys, 'stdin', io.StringIO()), patch.object(services, 'start', self.start), patch.object(services, 'homepage_repair', lambda quiet: None),
                     patch.object(services, 'LabHost', lambda: self.host()), patch.object(base, 'compose', lambda slug, *a, **k: self.calls.append((slug, *a))),
                     patch.object(command.backup_manager, 'operation_lock', contextlib.nullcontext), patch.object(command.backup_manager, 'selected', lambda: []),
                     patch.object(command.access, '_script', lambda name: ('/bin/true', '/tmp')), patch.dict(os.environ, {'COLUMNS': '80', 'NO_COLOR': '1', 'LC_ALL': 'C.UTF-8'})):
            item.__enter__()
            self.addCleanup(item.__exit__, None, None, None)
        self.calls, self.broken = [], False
        space = patch.object(command.shutil, 'disk_usage', lambda _path: types.SimpleNamespace(free=100 * 1024 ** 3))
        space.start()
        self.addCleanup(space.stop)

    def host(self):
        note = lambda name, answer=None: lambda *a: self.calls.append((name, *a)) or answer
        return types.SimpleNamespace(proxy_host=note('proxy_host', {'id': 7}), delete_proxy_host=note('delete_proxy_host'), homepage_remove=note('homepage_remove'), delete_monitor=note('delete_monitor', True))

    def start(self, slug, show_address=True):
        self.calls.append(('start', slug))
        if self.broken:
            raise RuntimeError('It did not start')
        module = plugins.get('services', slug)
        if module is scanner:
            module.before_start()

    def render(self, chosen):
        value = config(chosen)
        self.file.parent.mkdir(exist_ok=True)
        if self.file.exists():
            self.file.unlink()
        setup_config.save(self.file, value)
        self.generate()

    def generate(self):
        with contextlib.redirect_stdout(io.StringIO()):
            catalogue.render(self.root, permissions=False, config=setup_config.load(self.file))

    def go(self, function, *arguments, typed=()):
        screen, typed, error = io.StringIO(), list(typed), None
        with patch('builtins.input', lambda _p='': typed.pop(0)), contextlib.redirect_stdout(screen), contextlib.redirect_stderr(screen):
            try:
                command._failed(function, *arguments)
            except SystemExit as stop:
                error = stop.code
        self.assertEqual(typed, [], screen.getvalue())
        return screen.getvalue(), error

    def slugs(self):
        return {entry['slug'] for entry in json.loads((self.root / '_lab/apps.json').read_text())}

    def test_paperless_and_what_it_needs(self):
        self.assertNotIn('paperless', self.slugs())
        self.render(ON)
        model = yaml.safe_load((self.root / 'paperless/compose.yaml').read_text())['services']
        env = catalogue.read_env(self.root / 'paperless/.env')
        self.assertEqual(set(model), {'app', 'db', 'redis', 'gotenberg', 'tika'})
        self.assertEqual((env['PAPERLESS_DBENGINE'], env['PAPERLESS_OCR_LANGUAGE'], env['PAPERLESS_URL']), ('postgresql', 'slv+eng', 'https://paperless.' + catalogue.DOMAIN))
        self.assertEqual(env['PAPERLESS_DBPASS'], env['POSTGRES_PASSWORD'])
        self.assertNotEqual(env['PAPERLESS_ADMIN_PASSWORD'], env['PAPERLESS_DBPASS'])
        self.assertEqual([mount for mount in model['app']['volumes'] if 'languages' in mount], ['./languages/slv.traineddata:/usr/share/tesseract-ocr/5/tessdata/slv.traineddata:ro'],
                         'only what the image does not have')
        for name in ('db', 'redis', 'gotenberg', 'tika'):
            self.assertEqual(list(model[name]['networks']), ['default'], name + ' is not reached by the other services')
            self.assertNotIn('ports', model[name])
            self.assertIn('wud.tag.include', model[name]['labels'], 'no newer series that does not fit')

    def test_the_folder_for_scanners(self):
        self.render({**ON, 'services': 'paperless,scanner'})
        app = yaml.safe_load((self.root / 'scanner/compose.yaml').read_text())['services']['app']
        self.assertEqual(app['ports'], [f'{catalogue.HOST}:445:445'], 'only on the address of the server')
        self.assertIn('../paperless/consume:/scanner', app['volumes'])
        samba = yaml.safe_load((self.root / 'scanner/samba.json').read_text())
        self.assertEqual(scanner.place('192.0.2.13'), r'\\192.0.2.13\scanner', 'in `mlsk list` and `mlsk scanner`')
        self.assertEqual((samba['share'][0]['guestok'], samba['share'][0]['validusers']), ('no', 'scanner'))
        password = self.root / 'scanner/password'
        self.assertEqual(password.read_text(), catalogue.read_env(self.root / 'scanner/.env')['SCANNER_PASSWORD'])
        self.assertNotIn(password.read_text(), (self.root / 'scanner/samba.json').read_text())
        self.assertEqual(password.stat().st_mode & 0o777, 0o600)

    def test_adding(self):
        (self.root / 'mailpit/.env').write_text('MP_SMTP_RELAY_HOST="smtp.example.com"\nMP_SMTP_RELAY_PORT="587"\nMP_SMTP_RELAY_USERNAME="u"\nMAIL_SENDER="office@example.com"\n')
        text, error = self.go(command.add, 'paperless', typed=['Slovenan', 'Klingon', 'Tagalog', 'Slovenian, english'])
        self.assertIsNone(error, text)
        self.assertIn('  In which language are most of your documents?\n  One language is best. With more, letters such as č or ß can get lost in scans.\n  All languages are listed here:\n\n  https://tesseract-ocr.github.io/tessdoc/Data-Files-in-different-versions.html\n', text)
        for line in ('Languages: Slovenan is not known. Did you mean Slovenian?', 'Languages: Klingon is not on the list.', 'Languages: Tagalog cannot be used in Paperless.'):
            self.assertIn(line, text)
        self.assertIn(f'✓ Paperless is installed: https://paperless.{catalogue.DOMAIN}\n\n  ! The password is not in Vaultwarden yet. Save it with:\n\n    mlsk vault sync\n', text)
        self.assertEqual(setup_config.load(self.file)['extras'], ON)
        self.assertEqual(self.calls, [('start', 'paperless')])
        self.assertEqual(catalogue.read_env(self.root / 'paperless/.env')['PAPERLESS_EMAIL_FROM'], 'office@example.com', 'mail is on already')
        self.assertIn('Paperless is installed already', self.go(command.add, 'Paperless')[0])

    def test_a_start_that_fails_takes_the_choice_back(self):
        self.broken = True
        text, error = self.go(command.add, 'paperless', typed=['slv'])
        self.assertEqual((error, extras.chosen(setup_config.load(self.file))), (1, []))
        self.assertIn('It did not start', text)

    def test_a_full_disk(self):
        with patch.object(command.shutil, 'disk_usage', lambda _path: types.SimpleNamespace(free=7 * 1024 ** 3)):
            text, error = self.go(command.add, 'paperless')
        self.assertEqual((error, self.calls), (1, []))
        self.assertIn('Paperless needs 8 GiB of free disk space', text)

    def test_an_unknown_name(self):
        self.assertIn("There is no extra 'other'. The extras are: nextcloud, paperless, urbackup", self.go(command.add, 'other')[0])

    def test_removing_and_keeping_the_documents(self):
        self.render({**ON, 'services': 'paperless,scanner'})
        (self.root / 'paperless/media/one.pdf').write_text('kept')
        text, error = self.go(command.remove, 'paperless', typed=['1'])
        self.assertIsNone(error, text)
        self.assertIn('  What happens to the documents?\n\n  [1] Keep them on this server\n  [2] Delete them, also the backups of them\n  [3] Cancel\n', text)
        self.assertTrue((self.root / 'paperless/media/one.pdf').exists())
        self.assertFalse((self.root / 'scanner').exists(), 'the folder for scanners goes with it')
        self.assertFalse({'paperless', 'scanner'} & self.slugs())
        self.assertIn(('delete_proxy_host', 7), self.calls)
        self.assertIn(('delete_monitor', 'paperless'), self.calls)
        # and back again, with the same documents, language and passwords
        before = (self.root / 'paperless/.env').read_text()
        self.assertIsNone(self.go(command.add, 'paperless')[1])
        self.assertEqual((before, (self.root / 'paperless/media/one.pdf').read_text()), ((self.root / 'paperless/.env').read_text(), 'kept'))

    def test_removing_everything(self):
        self.render(ON)
        for typed in (['3'], ['2', '']):
            self.assertIn('Nothing was changed.', self.go(command.remove, 'paperless', typed=typed)[0])
        self.assertEqual((self.calls, extras.chosen(setup_config.load(self.file))), ([], ['paperless']))
        forgotten = []
        with patch.object(command, '_forget_copies', lambda module: forgotten.append(module.ID) or ['Samba share']):
            text, error = self.go(command.remove, 'paperless', typed=['2', 'paperless'])
        self.assertEqual((error, forgotten, (self.root / 'paperless').exists()), (None, ['paperless'], False))
        self.assertIn('✓ Paperless is removed, the documents too', text)
        self.assertIn('could not be deleted on: Samba share', text)

    def test_scanners_on_and_off(self):
        self.assertIn('sudo mlsk extra add paperless', self.go(command.scanner_on)[0])
        self.render(ON)
        people.save(self.root, {'groups': {'accounting': {}}, 'people': [{'name': 'Ana', 'email': 'ana@example.com', 'roles': ['owner'], 'groups': ['accounting']}]})
        journal = self.root / command.history.FILES[command.history.CHANGES]
        journal.parent.mkdir(exist_ok=True)
        journal.touch()
        text, error = self.go(command.scanner_on)
        self.assertIsNone(error, text)
        share = f'\\\\{catalogue.HOST}\\scanner'
        self.assertIn(f'  ✓ Scanners can save to this server\n\n  ! The password is not in Vaultwarden yet. Save it with:\n\n    mlsk vault sync\n\n  Folder     {share}\n', text)
        self.assertNotIn('vault sync', self.go(command.scanner_on)[0], 'on already: nothing new to save')
        self.assertNotIn('The password is new', text, 'no scanner has an older one')
        for part in (f'  Folder     {share}\n  On server  {self.root}/paperless/consume\n  Username   scanner\n  Password   in Vaultwarden, entry "Scanner"\n', f'    {share}\\accounting\n',
                     '  What a scanner saves there goes to Paperless and disappears from the folder.\n  It works only in your network.\n'):
            self.assertIn(part, text)
        self.assertNotIn(catalogue.read_env(self.root / 'scanner/.env')['SCANNER_PASSWORD'], text)
        self.assertTrue((self.root / 'paperless/consume/accounting').is_dir())
        (self.root / 'paperless/consume/accounting/last.pdf').write_text('not read yet')
        self.assertIsNone(self.go(command.scanner_off)[1])
        self.assertEqual((extras.chosen(setup_config.load(self.file)), (self.root / 'scanner').exists()), (['paperless'], False))
        self.assertTrue((self.root / 'paperless/consume/accounting/last.pdf').exists())
        self.assertTrue(self.go(command.scanner_on)[0].endswith('\n\n  ! The password is new. Change it on every scanner and printer.\n'
                        f'  If Windows asks for it again and again, remove its old connection there:\n\n    net use {share} /delete\n'))

    def test_vaultwarden_gets_the_password_of_a_service_that_starts_from_nothing(self):
        import vault_sync
        mark = vault_sync.new_password(self.root, 'paperless')
        self.go(command.add, 'paperless', typed=['slv'])
        self.assertTrue(mark.exists())
        mark.unlink()
        self.render(None)
        self.go(command.add, 'paperless', typed=['slv'])
        self.assertFalse(mark.exists(), 'its data and its password were kept')
        self.assertIn('Scanner', vault_sync.CHANGED)

    def test_another_samba_on_the_server(self):
        self.render(ON)
        with patch.object(command, '_port_taken', lambda _port: True):
            text, error = self.go(command.scanner_on)
        self.assertEqual((error, extras.chosen(setup_config.load(self.file))), (1, ['paperless']))
        self.assertIn('shares folders with another program already', text)

    def test_the_languages_are_fetched_once(self):
        self.render(ON)
        ran = []

        def run(args, **_options):
            ran.append(args)
            (self.root / 'paperless/languages/slv.traineddata').write_text('x')
            return types.SimpleNamespace(returncode=0)
        with patch.object(subprocess, 'run', run), contextlib.redirect_stdout(io.StringIO()):
            paperless.before_start()
            paperless.before_start()
        self.assertEqual(len(ran), 1)
        self.assertIn('tesseract-ocr-slv ', ran[0][-1])
        self.assertNotIn('tesseract-ocr-eng', ran[0][-1])


if __name__ == '__main__':
    unittest.main()
