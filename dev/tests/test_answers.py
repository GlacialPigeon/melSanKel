"""Prepared answers: the reader, the files, the questions, the secrets and the disk confirmation."""
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
import answers
import host_storage
import interaction


def write(folder, name, text, mode=0o644):
    path = Path(folder) / name
    path.write_text(text)
    path.chmod(mode)
    return path


class Reader(unittest.TestCase):
    def test_subset(self):
        data = answers.parse_yaml('# c\nversion: 1\ndomain: "a.duckdns.org"  # note\nlist: [a, "b, c"]\nn: 5\nflag: true\nname: \'it\'\'s\'\n')
        self.assertEqual(data, {'version': 1, 'domain': 'a.duckdns.org', 'list': ['a', 'b, c'], 'n': 5, 'flag': True, 'name': "it's"})

    def test_block_list_and_empty(self):
        self.assertEqual(answers.parse_yaml('k:\n  - a\n  - b\ne:\n'), {'k': ['a', 'b'], 'e': None})

    def test_errors_name_the_line(self):
        for text, part in (('a: 1\na: 2\n', 'line 2'), ('\tk: 1\n', 'tabs'), ('k: &x 1\n', 'not supported'),
                           ('k: "open\n', 'not closed'), ('just text\n', 'key: value'), ('k: {a: 1}\n', 'not supported')):
            with self.subTest(text=text):
                with self.assertRaises(answers.AnswerError) as error:
                    answers.parse_yaml(text, 'x.yaml')
                self.assertIn(part, str(error.exception))

    def test_format_roundtrip(self):
        for value in ('plain', 'with space', 'a: b', '12', 'true', '#x', 'quote"d'):
            self.assertEqual(answers.parse_yaml('k: ' + answers.format_yaml_value(value))['k'], value)


class Files(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        answers.reset()

    def tearDown(self):
        answers.reset()
        self.tmp.cleanup()

    def test_partial_file_is_valid(self):
        path = write(self.dir, 'a.yaml', 'version: 1\nchannel: both\n')
        self.assertEqual(answers.load_answers(path), {'channel': 'both'})

    def test_version_is_required(self):
        with self.assertRaises(answers.AnswerError):
            answers.load_answers(write(self.dir, 'a.yaml', 'channel: both\n'))

    def test_unknown_key_is_an_error(self):
        with self.assertRaises(answers.AnswerError) as error:
            answers.load_answers(write(self.dir, 'a.yaml', 'version: 1\nchanel: both\n'))
        self.assertIn('chanel', str(error.exception))

    def test_wrong_value_is_an_error(self):
        for line in ('channel: carrier-pigeon', 'images: newest', 'tls: maybe', 'host_ip: 999.1.1.1', 'backup_time: 25:00',
                     'backup_retain_samba: many', 'confirm_erase: sda'):
            with self.subTest(line=line):
                with self.assertRaises(answers.AnswerError):
                    answers.load_answers(write(self.dir, 'a.yaml', 'version: 1\n' + line + '\n'))

    def test_secret_in_the_main_file_is_refused(self):
        with self.assertRaises(answers.AnswerError) as error:
            answers.load_answers(write(self.dir, 'a.yaml', 'version: 1\ndomain_token: abc\n'))
        self.assertIn('secrets.yaml', str(error.exception))
        self.assertNotIn('abc', str(error.exception))

    def test_secrets_need_private_permissions(self):
        path = write(self.dir, 's.yaml', 'domain_token: abc\n', 0o644)
        with self.assertRaises(answers.AnswerError) as error:
            answers.load_secrets(path, {})
        self.assertIn('chmod 600', str(error.exception))
        path.chmod(0o600)
        self.assertEqual(answers.load_secrets(path, {}), {'domain_token': 'abc'})

    def test_secrets_file_refuses_links_and_other_keys(self):
        real = write(self.dir, 'real.yaml', 'domain_token: abc\n', 0o600)
        link = Path(self.dir) / 'link.yaml'
        link.symlink_to(real)
        with self.assertRaises(answers.AnswerError):
            answers.load_secrets(link, {})
        with self.assertRaises(answers.AnswerError):
            answers.load_secrets(write(self.dir, 'o.yaml', 'channel: both\n', 0o600), {})

    def test_environment_secret_wins(self):
        path = write(self.dir, 's.yaml', 'domain_token: file\n', 0o600)
        self.assertEqual(answers.load_secrets(path, {'MLSK_SECRET_DOMAIN_TOKEN': 'env'})['domain_token'], 'env')

    def test_check_changes_nothing_and_shows_no_secret(self):
        path = write(self.dir, 'a.yaml', 'version: 1\nchannel: both\n')
        secret = write(self.dir, 's.yaml', 'domain_token: topsecret\n', 0o600)
        before = sorted(os.listdir(self.dir))
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(answers.check(path, secret), 0)
            self.assertEqual(sorted(os.listdir(self.dir)), before)
            self.assertEqual(answers.check(write(self.dir, 'bad.yaml', 'version: 1\nzzz: 1\n'), None), 1)
        text = out.getvalue()
        self.assertIn('domain_token', text)
        self.assertNotIn('topsecret', text)
        self.assertIn('  You will still be asked:\n    storage    where Docker keeps its data\n    provider   which service holds your domain name\n    domain     your domain\n', text)
        self.assertNotIn('channel', text)
        self.assertIn('zzz: there is no such setting', ' '.join(err.getvalue().split()))


class Questions(unittest.TestCase):
    def setUp(self):
        answers.reset()

    def tearDown(self):
        answers.reset()
        os.environ.pop(answers.ENV_SAVE, None)

    def test_prepared_answer_is_used_without_asking(self):
        answers.install(answers.Store({'domain': 'a.duckdns.org'}))
        with mock.patch('builtins.input', side_effect=AssertionError('asked')):
            self.assertEqual(interaction.ask('domain', key='domain'), 'a.duckdns.org')

    def test_extras_with_a_space_after_the_comma(self):
        import setup_config
        answers.install(answers.Store({'extras': 'nextcloud, urbackup', 'urbackup_place': 'server'}))
        with contextlib.redirect_stdout(io.StringIO()):
            chosen = setup_config._extras_choice()
        self.assertEqual(chosen, {'services': 'nextcloud,urbackup', 'urbackup_place': 'server'})
        for wrong in ('nextcloud,,urbackup', 'nextcloud, nextcloud', 'nextcloud, other'):
            self.assertIn('with commas between them', answers.validate_value('extras', wrong))

    def test_missing_key_is_asked(self):
        answers.install(answers.Store({'channel': 'both'}))
        with mock.patch('builtins.input', return_value='typed'), mock.patch('interaction.after_input'):
            self.assertEqual(interaction.ask('domain', key='domain'), 'typed')

    def test_answer_must_pass_the_check(self):
        answers.install(answers.Store({'domain': 'bad'}))
        with self.assertRaises(answers.AnswerError) as error:
            interaction.ask('domain', key='domain', check=lambda v: 'wrong shape.')
        self.assertIn('domain: wrong shape.', str(error.exception))

    def test_a_rejected_answer_is_not_offered_twice(self):
        answers.install(answers.Store({'backup_local_folder': '/x'}))
        self.assertEqual(answers.lookup('backup_local_folder'), '/x')
        self.assertIsNone(answers.lookup('backup_local_folder'))

    def test_secret_comes_from_secrets_only(self):
        answers.install(answers.Store({'domain_token': 'not-a-secret-source'}, {'domain_token': 'tok'}))
        with mock.patch('getpass.getpass', side_effect=AssertionError('asked')):
            self.assertEqual(interaction.ask('token', secret=True, key='domain_token'), 'tok')

    def test_secret_is_never_printed_or_saved(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.environ[answers.ENV_SAVE] = str(Path(tmp) / 'used.yaml')
            answers.install(answers.Store({}, {'domain_token': 'tok-123'}))
            out = io.StringIO()
            with mock.patch('sys.stdout', out), mock.patch('terminal_format.sys.stdout', out):
                interaction.ask('token', secret=True, key='domain_token')
            self.assertNotIn('tok-123', out.getvalue())
            self.assertFalse((Path(tmp) / 'used.yaml').exists())

    def test_pick_maps_a_word_to_the_menu_number(self):
        answers.install(answers.Store({'channel': 'both'}))
        self.assertEqual(answers.pick('channel', ('ntfy', 'telegram', 'both')), '3')

    def test_save_answers_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'used.yaml'
            os.environ[answers.ENV_SAVE] = str(target)
            answers.record('domain', 'a.duckdns.org')
            answers.record('channel', 'both')
            answers.record('backup_retain_samba', '7')
            answers.record('domain_token', 'secret')
            self.assertEqual(oct(target.stat().st_mode & 0o777), '0o600')
            loaded = answers.load_answers(target)
            self.assertEqual(loaded, {'domain': 'a.duckdns.org', 'channel': 'both', 'backup_retain_samba': 7})
            answers.install(answers.Store(loaded))
            with mock.patch('builtins.input', side_effect=AssertionError('asked')):
                self.assertEqual(interaction.ask('domain', key='domain'), 'a.duckdns.org')


class Disk(unittest.TestCase):
    def setUp(self):
        answers.reset()

    def tearDown(self):
        answers.reset()

    def test_confirm_erase_matches(self):
        answers.install(answers.Store({'confirm_erase': '/dev/disk/by-id/usb-X'}))
        self.assertEqual(host_storage._erase_confirmation('/dev/disk/by-id/usb-X', '/dev/sdb'), '1')

    def test_confirm_erase_of_another_disk_stops(self):
        answers.install(answers.Store({'confirm_erase': '/dev/disk/by-id/usb-Y'}))
        with self.assertRaises(answers.AnswerError) as error:
            host_storage._erase_confirmation('/dev/disk/by-id/usb-X', '/dev/sdb')
        self.assertIn('Nothing was changed', str(error.exception))

    def test_without_confirm_erase_the_person_is_asked(self):
        answers.install(answers.Store({'storage_disk': '/dev/disk/by-id/usb-X'}))
        with mock.patch.object(host_storage, 'choose_number', return_value='2') as asked:
            self.assertEqual(host_storage._erase_confirmation('/dev/disk/by-id/usb-X', '/dev/sdb'), '2')
        asked.assert_called_once()

    def test_disk_is_chosen_by_its_stable_id(self):
        candidates = [{'path': '/dev/sdb1', 'uuid': 'u1', 'label': '/dev/sdb', 'device': {'path': '/dev/sdb1', 'stable_id': '/dev/disk/by-id/a-part1', 'uuid': 'u1'}},
                      {'path': '/dev/sdc', 'uuid': '', 'label': '/dev/sdc', 'device': {'path': '/dev/sdc', 'stable_id': '/dev/disk/by-id/b', 'uuid': ''}}]
        answers.install(answers.Store({'storage_disk': '/dev/disk/by-id/b'}))
        self.assertEqual(host_storage._disk_number(candidates), '2')
        answers.install(answers.Store({'storage_disk': '/dev/disk/by-id/none'}))
        with self.assertRaises(answers.AnswerError):
            host_storage._disk_number(candidates)

    def test_storage_choice(self):
        answers.install(answers.Store({'storage': 'external'}))
        self.assertEqual(host_storage._storage_choice(('1', '2')), '2')


class InstallScript(unittest.TestCase):
    def run_script(self, *args, env=None):
        merged = {**os.environ, **(env or {})}
        return subprocess.run(['bash', str(ROOT / 'install.sh'), *args], capture_output=True, text=True, env=merged, timeout=120)

    def test_check_with_bad_file_fails_and_good_file_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            good = write(tmp, 'a.yaml', 'version: 1\nchannel: both\n')
            bad = write(tmp, 'b.yaml', 'version: 1\nnope: 1\n')
            self.assertEqual(self.run_script('--check', '--answers', str(good)).returncode, 0)
            result = self.run_script('--check', '--answers', str(bad))
            self.assertEqual(result.returncode, 1)
            self.assertIn('nope', result.stdout + result.stderr)

    def test_options_may_stand_anywhere_and_need_a_value(self):
        with tempfile.TemporaryDirectory() as tmp:
            good = write(tmp, 'a.yaml', 'version: 1\n')
            self.assertEqual(self.run_script('--answers', str(good), '--check').returncode, 0)
            self.assertNotEqual(self.run_script('--answers').returncode, 0)

    def test_plan_changes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            good = write(tmp, 'a.yaml', 'version: 1\ndomain: lab.duckdns.org\ntls: staging\n')
            before = sorted(os.listdir(tmp))
            result = self.run_script('--plan', '--answers', str(good), env={'HOME': tmp, 'XDG_CONFIG_HOME': tmp + '/cfg', 'MLSK_CONFIG': ''})
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('lab.duckdns.org', result.stdout)
            self.assertIn('staging', result.stdout)
            self.assertEqual(sorted(os.listdir(tmp)), before)

    def plan(self, saved, *, unfinished=()):
        import install_plan
        import phase_state
        out = io.StringIO()
        with mock.patch.object(install_plan, '_settings', return_value=({'domain': 'lab.duckdns.org', 'images': 'latest', 'tls': 'production', 'storage': 'system', **saved}, Path('/x/config.toml'))), \
                mock.patch.object(phase_state, 'is_done', side_effect=lambda phase: phase not in unfinished), \
                mock.patch.dict(os.environ, {'COLUMNS': '80', 'LC_ALL': 'C.UTF-8'}), contextlib.redirect_stdout(out):
            self.assertEqual(install_plan.main(), 0)
        return out.getvalue()

    def test_plan_of_an_installed_server_lists_no_steps(self):
        text = self.plan({'channel': 'both'})
        self.assertIn("""  melSanKel is installed on this server already. All ten steps are finished, so
  nothing would run again.
""", text)
        for heading in ('STEPS', 'YOU ARE NEEDED FOR'):
            self.assertNotIn(heading, text)
        self.assertIn('SERVICES', text)
        text = self.plan({'channel': 'both'}, unfinished=('first-backup',))
        for part in ('This is what the installation would do.', 'STEPS', 'YOU ARE NEEDED FOR'):
            self.assertIn(part, text)

    def test_telegram_is_named_only_when_it_is_chosen(self):
        for channel, line in (('both', '  connecting Telegram\n'), ('telegram', '  connecting Telegram\n'), ('ntfy', None), (None, '  Telegram, if you choose it\n')):
            needed = self.plan({'channel': channel}, unfinished=('system',)).split('YOU ARE NEEDED FOR')[1]
            self.assertEqual(line in needed if line else 'Telegram' not in needed, True, (channel, needed))


if __name__ == '__main__':
    unittest.main()
