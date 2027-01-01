"""Nextcloud: its files, the shared folders and the upgrade with the way back. With real containers: dev/experiments/p12_nextcloud.sh."""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'src'), str(Path(__file__).parent)]
import yaml
import catalogue
import cli.base as base
import cli.nextcloud as command
import nextcloud_upgrade as steps
import people
import pin_images
import plugins
import watch
from _sample_config import sample_config

module = plugins.get('services', 'nextcloud')
PEOPLE = {'groups': {'accounting': {}, 'Admin': {}, 'company': {}}, 'people': [{'name': 'Ana', 'email': 'ana@example.com', 'roles': ['owner'], 'groups': []}]}
IMAGE = {'repository': 'nextcloud', 'tag': '36.0.1', 'digest': 'sha256:' + 'a' * 64}


class Generated(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(catalogue.configure, sample_config())
        self.root = Path(folder.name).resolve()
        catalogue.render(self.root, permissions=False, config={**sample_config(), 'extras': {'services': 'nextcloud'}})
        people.save(self.root, PEOPLE)
        self.folder = self.root / 'nextcloud'
        for item in (patch.object(base, 'ROOT', self.root), patch.dict(os.environ, {'COLUMNS': '80', 'NO_COLOR': '1', 'LC_ALL': 'C.UTF-8'})):
            item.__enter__()
            self.addCleanup(item.__exit__, None, None, None)

    def test_the_files(self):
        model = yaml.safe_load((self.folder / 'compose.yaml').read_text())['services']
        self.assertEqual(set(model), {'app', 'cron', 'db', 'redis'})
        self.assertEqual(model['app']['image'], model['cron']['image'])
        self.assertEqual((model['cron']['entrypoint'], model['cron']['init'], model['cron']['stop_signal']), (['/cron.sh'], True, 'SIGTERM'))
        for name in ('db', 'redis'):
            self.assertEqual(list(model[name]['networks']), ['default'])
        env = catalogue.read_env(self.folder / '.env')
        self.assertEqual(env['NEXTCLOUD_DOMAIN'], 'nextcloud.' + catalogue.DOMAIN)
        self.assertEqual(env['MAIL_SENDER'], catalogue.EMAIL)
        settings = (self.folder / 'html/config/melsankel.config.php').read_text()
        self.assertNotIn(env['POSTGRES_PASSWORD'], settings)
        self.assertNotIn('__MLSK', settings + (self.folder / '.env').read_text())

    @unittest.skipUnless(shutil.which('php'), 'no PHP here')
    def test_the_country_for_telephone_numbers(self):
        file = self.folder / 'html/config/melsankel.config.php'
        for zone, expected in (('Europe/Ljubljana', 'SI'), ('Etc/UTC', None), ('Not/There', None)):
            said = subprocess.run(['php', '-d', 'display_errors=stderr', '-r', "class OC { static $SERVERROOT = '/x'; } include $argv[1]; echo json_encode($CONFIG);", str(file)],
                                  capture_output=True, text=True, env={**os.environ, 'TZ': zone, 'NEXTCLOUD_DOMAIN': 'n', 'PROXY_NETWORK': 'x', 'MAIL_SENDER': 'a@b.c'})
            found = json.loads(said.stdout)
            self.assertEqual(found['skeletondirectory'], '', 'a new person starts without sample files')
            self.assertEqual((found.get('default_phone_region'), found['serverid'], found['mail_domain']), (expected, 1, 'b.c'), said.stderr)

    def test_groups_with_a_meaning_of_their_own(self):
        self.assertEqual(module.shared_folders(self.root), [('everybody', 'Everybody', 'Company', 'for everybody'), ('owners', 'Owners', 'Management', 'only for owners'),
                                                           ('accounting', 'accounting', 'accounting', 'only for this group'), ('Admin (group)', 'Admin', 'Admin', 'only for this group')],
                         'nobody becomes an administrator of Nextcloud through the name of a group')

    def test_the_folders_are_only_added(self):
        said, there = [], [{'id': 1, 'mount_point': 'Company'}]

        def occ(*args, allow=''):
            said.append(args)
            return {'group:list': '{"everybody": [], "admin": []}', 'groupfolders:list': json.dumps(there), 'groupfolders:create': '7\n'}.get(args[0], '')
        with patch.object(module, 'occ', occ):
            module.people_changed(self.root)
            self.assertEqual(said, [], 'not before the first setup')
            base.env_update('nextcloud', {module.READY: '1'})
            module.people_changed(self.root)
        self.assertEqual([args[1:] for args in said if args[0] == 'groupfolders:create'], [('Management',), ('accounting',), ('Admin',)])
        self.assertIn(('groupfolders:group', '7', 'owners', 'write', 'share', 'delete'), said)
        self.assertIn(('groupfolders:group', '7', 'owners'), said, 'an owner only looks into the folder of a group')
        self.assertNotIn('everybody', [args[-1] for args in said if args[0] == 'group:add'])
        self.assertFalse([args for args in said if 'delete' in args[0]])

    def test_the_links_of_somebody_who_leaves(self):
        for out, code, expected in (('deleted=0', 0, []), ('deleted=1', 0, ["{name}'s link for people outside is deleted. Whoever still needs one makes a new one."]),
                                    ('deleted=3', 0, ["{name}'s 3 links for people outside are deleted. Whoever still needs one makes a new one."]), ('', 1, None), ('An error', 0, None)):
            with patch.object(module, 'occ') as occ, patch.object(module, '_links_to', return_value=[]), patch.object(module.subprocess, 'run', return_value=subprocess.CompletedProcess([], code, out, '')) as run:
                if expected is None:
                    self.assertRaises(RuntimeError, module.Accounts().close, 'bor')
                else:
                    self.assertEqual(module.Accounts().close('bor'), expected)
                occ.assert_called_once_with('user:disable', 'bor')
                self.assertIn('LEAVER=bor', run.call_args[0][0])

    def test_the_links_of_others_to_the_files_of_somebody_who_leaves(self):
        """Finding 115: the link of a colleague goes on, and nobody knew why."""
        for out, expected in (('LINKS [["Drago {x}","folder","Projekt X"]]', ["Drago {{x}} has a link for people outside to {name}'s folder Projekt X. It works until the files of {name} are given to somebody else."]),
                              ('LINKS []', []), ('An error', [])):
            with patch.object(module.subprocess, 'run', return_value=subprocess.CompletedProcess([], 0, out, '')):
                self.assertEqual(module._links_to('laura'), expected)
        self.assertIn("Drago {x} has a link for people outside to Laura's folder", "Drago {{x}} has a link for people outside to {name}'s folder".format(name='Laura'))

    def test_nextcloud_sends_no_message_of_its_own(self):
        with patch.object(module, 'occ') as occ, patch.object(module, 'people_changed'):
            module.Accounts().prepare()
        occ.assert_called_once_with('config:app:set', 'core', 'newUser.sendEmail', '--value=no')

    def test_a_group_with_a_new_name_keeps_its_folder(self):
        import people
        people.save(self.root, people.rename_group(people.load(self.root), 'accounting', 'Finance'))
        said, named, there = [], [], [{'id': 1, 'mount_point': 'Company'}, {'id': 2, 'mount_point': 'Management'}, {'id': 3, 'mount_point': 'accounting'}, {'id': 4, 'mount_point': 'Admin'}]

        def occ(*args, allow=''):
            said.append(args)
            return {'group:list': '{"everybody": [], "owners": [], "accounting": [], "Admin (group)": []}', 'groupfolders:list': json.dumps(there)}.get(args[0], '')
        base.env_update('nextcloud', {module.READY: '1'})
        with patch.object(module, 'occ', occ), patch.object(module, '_show_as', lambda *what: named.append(what)):
            module.people_changed(self.root)
            self.assertIn(('groupfolders:rename', '3', 'Finance'), said)
            self.assertEqual((named, [args for args in said if args[0] in ('groupfolders:create', 'group:add')]), ([('accounting', 'Finance')], []))
            there[2]['mount_point'] = 'Finance'
            said.clear()
            module.people_changed(self.root)
            self.assertFalse([args for args in said if args[0] == 'groupfolders:rename'])

    def test_an_interrupted_setup_goes_on(self):
        with patch.object(module, 'occ', return_value=''), patch.object(module, 'people_changed', side_effect=RuntimeError('no')), contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(RuntimeError):
                module.after_start()
        self.assertEqual(catalogue.read_env(self.folder / '.env')[module.READY], '')
        with patch.object(module, 'occ', return_value=''), patch.object(module, 'people_changed'), contextlib.redirect_stdout(io.StringIO()):
            module.after_start()
        with patch.object(module, 'occ', side_effect=AssertionError('once is enough')):
            module.after_start()

    def test_an_app_that_is_not_there_yet_does_not_stop_the_setup(self):
        said, screen = [], io.StringIO()

        def occ(*args, allow=''):
            said.append(args)
            if args == ('app:install', 'contacts'):
                raise RuntimeError('not compatible')
            return ''
        with patch.object(module, 'occ', occ), patch.object(module, 'people_changed'), contextlib.redirect_stdout(screen), contextlib.redirect_stderr(screen):
            module.after_start()
        self.assertEqual([args[1] for args in said if args[0] == 'app:install'], ['groupfolders', 'calendar', 'contacts', 'deck'])
        self.assertIn('Nextcloud could not add Contacts. Add it later in Nextcloud, under Apps', ' '.join(screen.getvalue().split()))
        self.assertEqual(catalogue.read_env(self.folder / '.env')[module.READY], '1')

    def test_the_app_store_is_asked_again(self):
        said, answers = [], ['Error: Could not download app calendar, it was not found on the appstore', '', '']

        def occ(*args, allow=''):
            said.append(args[0])
            if text := answers.pop(0):
                raise RuntimeError(text)
            return ''
        with patch.object(module, 'occ', occ), patch.object(module.time, 'sleep') as slept:
            module._install('calendar')
            self.assertEqual((said, slept.call_count), (['app:install', 'config:app:delete', 'app:install'], 1))
            answers[:] = ['not compatible']
            with self.assertRaises(RuntimeError):
                module._install('calendar')
            self.assertEqual(slept.call_count, 1, 'another reason is said at once')

    # --- the upgrade ---

    def fill(self):
        for name, text in (('html/version.php', 'old'), ('html/config/config.php', 'old'), ('html/data/ana/files/big.bin', 'file'), ('html/data/__groupfolders/1/plan.txt', 'plan'),
                           ('html/data/appdata_x/state', 'old'), ('html/data/appdata_x/preview/1.jpg', 'picture'), ('postgres/18/base', 'old')):
            (self.folder / name).parent.mkdir(parents=True, exist_ok=True)
            (self.folder / name).write_text(text)

    def picture(self, folder=None):
        folder = folder or self.folder
        return {str(path.relative_to(folder)): (path.read_bytes(), path.stat().st_mode, path.stat().st_mtime_ns) for path in folder.rglob('*') if path.is_file()}

    def host(self, wrong='', broken=False):
        case = self

        class Host:
            def __init__(self):
                self.calls, self.upgraded = [], False

            def stop(self):
                self.calls.append('stop')

            def start(self):
                self.calls.append('start')
                if not self.upgraded:  # what a new version does to everything
                    self.upgraded = True
                    for name in ('html/version.php', 'html/config/config.php', 'html/data/appdata_x/state', 'postgres/18/base'):
                        (case.folder / name).write_text('new')
                    (case.folder / 'html/data/__groupfolders/1/plan.txt').rename(case.folder / 'html/data/__groupfolders/plan.txt')
                    (case.folder / 'html/data/ana/files/big.bin').unlink()
                    if broken:
                        raise RuntimeError('it is not healthy')

            def works(self, major):
                return wrong
        return Host()

    def test_an_upgrade_that_works(self):
        self.fill()
        text, host = (self.folder / 'compose.yaml').read_text(), self.host()
        (self.root / '_lab/restored-images.json').write_text(json.dumps({'nextcloud/app': 'x', 'ntfy/app': 'y'}))
        steps.run(self.root, steps.reference(IMAGE, 36, 'verified'), 36, host)
        new = yaml.safe_load((self.folder / 'compose.yaml').read_text())['services']
        old = yaml.safe_load(text)['services']
        for name in ('app', 'cron'):
            self.assertEqual(new[name]['image'], f"nextcloud:36.0.1@{IMAGE['digest']}")
            self.assertEqual(new[name]['labels']['wud.tag.include'], r'^36\.\d+\.\d+$$')
        self.assertEqual((new['db'], new['redis']), (old['db'], old['redis']), 'the database stays')
        self.assertEqual((host.calls, (self.root / '_lab/nextcloud-before-upgrade').exists()), (['stop', 'start'], False))
        self.assertEqual(json.loads((self.root / '_lab/restored-images.json').read_text()), {'ntfy/app': 'y'})

    def test_one_that_does_not_changes_nothing(self):
        self.fill()
        before, identity = self.picture(), self.folder.stat().st_ino
        for host in (self.host(wrong='the shared folders do not work with the new version yet'), self.host(broken=True)):
            with self.assertRaises(steps.Failed):
                steps.run(self.root, steps.reference(IMAGE, 36, 'verified'), 36, host)
            self.assertEqual((self.picture(), self.folder.stat().st_ino), (before, identity))
            self.assertEqual(host.calls, ['stop', 'start', 'stop', 'start'])
            self.assertFalse((self.root / '_lab/nextcloud-before-upgrade').exists())

    def test_the_files_of_the_people_take_no_space_aside(self):
        self.fill()
        aside = self.root / '_lab/aside'
        steps.set_aside(self.folder, aside)
        same = lambda name: (aside / name).stat().st_ino == (self.folder / name).stat().st_ino
        self.assertTrue(same('html/data/ana/files/big.bin') and same('html/data/__groupfolders/1/plan.txt') and same('html/data/appdata_x/preview/1.jpg'))
        self.assertFalse(same('html/config/config.php') or same('postgres/18/base') or same('html/data/appdata_x/state'))
        self.assertEqual(self.picture(aside), self.picture())

    def test_the_next_version(self):
        self.assertEqual(steps.next_version(35, lambda service, repository, tag: tag), '36')

        def missing(*_):
            raise pin_images.RegistryError('library/nextcloud:36 is not available (HTTP 404).')

        def offline(*_):
            raise pin_images.RegistryError('Cannot reach auth.docker.io')
        self.assertIsNone(steps.next_version(35, missing))
        self.assertRaisesRegex(RuntimeError, 'Check the internet connection', steps.next_version, 35, offline)
        self.assertEqual(steps.reference(IMAGE, 36, 'latest'), 'nextcloud:36')

    def screen(self, *typed, failed=None, image=IMAGE):
        out, typed, ran = io.StringIO(), list(typed), []

        def run(*args):
            ran.append(args[1:3])
            if failed:
                raise steps.Failed(failed)
        with patch.object(base, 'require_root'), patch.object(command.services, 'is_running', return_value=True), patch.object(command, '_version', return_value=(35, {})), \
                patch.object(steps, 'next_version', return_value=image), patch.object(steps, 'size_aside', return_value=0), patch.object(steps, 'run', run), patch.object(base, 'task'), \
                patch.object(command, '_back_up'), patch.object(command.backup_manager, 'operation_lock', contextlib.nullcontext), patch('change_journal.reseal_managed_dir'), \
                patch('builtins.input', lambda _p='': typed.pop(0)), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                command.upgrade()
                code = 0
            except SystemExit as stop:
                code = stop.code
        return out.getvalue(), code, ran

    def test_the_screens(self):
        text, code, ran = self.screen('1')
        self.assertIn('  Nextcloud 35 can be upgraded to 36.\n\n  A backup of it is made first. Nextcloud is away for a few minutes.\n\n  [1] Upgrade\n  [2] Cancel\n', text)
        self.assertIn('✓ Nextcloud is upgraded to 36', text)
        self.assertEqual((code, ran), (0, [(f"nextcloud:36.0.1@{IMAGE['digest']}", 36)]))
        text, code, _ = self.screen('1', failed='it is not healthy')
        self.assertIn('✗ The upgrade did not work. Nextcloud 35 is back, with all files.', text)
        self.assertEqual(code, 1)
        self.assertEqual(self.screen('2')[2], [])
        self.assertIn('Nextcloud 35 is the newest version', self.screen(image=None)[0])


class Scans(unittest.TestCase):
    def test_a_scan_that_waits(self):
        paperless = plugins.get('services', 'paperless')
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / 'paperless/consume/accounting').mkdir(parents=True)
            self.assertEqual(paperless.watch(root, 0, watch.Reading)[0].state, 'ok')
            file = root / 'paperless/consume/accounting/invoice.pdf'
            file.write_text('x')
            now = file.stat().st_ctime
            self.assertEqual(paperless.watch(root, now + 3000, watch.Reading)[0].state, 'ok')
            reading = paperless.watch(root, now + 3700, watch.Reading)[0]
            self.assertEqual((watch.TEXT['scans'][0], reading.text), ('A scan is waiting', 'Paperless has not taken invoice.pdf for an hour.\nLook at: mlsk logs paperless'))


if __name__ == '__main__':
    unittest.main()
