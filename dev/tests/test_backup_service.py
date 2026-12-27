"""One service alone: its copy, its restore from a full backup or that copy, a part of it, and the way back. Real age and real archives."""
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
import accounts
import backup_inventory as inventory
import backup_manager as manager
import backup_restore
import backup_service as one
import backup_settings as rules
import restore_images
from _sample_config import sample_config

HAVE_AGE = bool(shutil.which('age') and shutil.which('age-keygen'))
NAMES = {'pihole': 'Pi-hole', 'homepage': 'Homepage', 'vaultwarden': 'Vaultwarden'}


class Host:
    def __init__(self, broken=()):
        self.calls, self.broken = [], list(broken)

    def running(self):
        return {slug: ['app'] for slug in NAMES}

    def stop(self, slugs):
        self.calls.append(('stop', *slugs))

    def up(self, slugs):
        self.calls.append(('up', *slugs))

    def restart(self, running):
        self.calls.append(('restart', *running))
        (manager.root() / '_lab/backup-resume.json').unlink(missing_ok=True)
        return []

    def healthy(self, _slugs):
        return not (self.broken and self.broken.pop(0))

    def platform(self):
        return 'linux/amd64'


@unittest.skipUnless(HAVE_AGE, 'age is not installed')
class OneService(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        base = Path(folder.name).resolve()
        self.root, self.copies = base / 'stacks', base / 'copies'
        (self.root / '_lab').mkdir(parents=True)
        self.copies.mkdir()
        for slug in NAMES:
            (self.root / slug / 'data/deep').mkdir(parents=True)
            (self.root / slug / 'compose.yaml').write_text('services:\n  app:\n    image: example:1\n    volumes:\n      - ./data:/data\n')
            (self.root / slug / '.env').write_text('PASSWORD="one"\nCOLOR="old"\n')
            (self.root / slug / 'data/deep/state').write_text('old ' + slug)
        (self.root / 'homepage/config').mkdir()
        (self.root / 'homepage/config/services.yaml').write_text('old page')
        (self.root / '_lab/apps.json').write_text(json.dumps([{'slug': slug, 'name': name} for slug, name in NAMES.items()]))
        config = sample_config()
        config['paths']['stacks_dir'] = str(self.root)
        file = base / 'config.toml'
        file.write_text('[paths]\n')
        self.key = next(line for line in subprocess.run(['age-keygen'], capture_output=True, text=True, check=True).stdout.splitlines() if line.startswith('AGE-SECRET-KEY-1'))
        (self.root / '_lab/backup-recipient.txt').write_text(manager.recipient(self.key))
        settings = rules.new_settings(local={'path': str(self.copies), 'mount': inventory.mount_identity(self.copies)})
        settings['tested'] = ['local']
        (self.root / '_lab/backup-settings.json').write_text(json.dumps(settings))
        plan, self.present = inventory.plan, True
        for item in (manager.context(self.root, config, file), patch.object(manager, '_share_with_user'), patch.object(restore_images, 'fetch_all', return_value={}),
                     patch.object(inventory, 'plan', lambda *a, **k: plan(*a, **{**k, 'inspect': False})), patch.object(restore_images, 'needed', lambda *_: [('example:1', 'example@sha256:1')]),
                     patch.object(restore_images, 'present', lambda *_: self.present), patch.dict(os.environ, {'COLUMNS': '80', 'NO_COLOR': '1', 'LC_ALL': 'C.UTF-8'})):
            item.__enter__()
            self.addCleanup(item.__exit__, None, None, None)

    def go(self, function, *arguments, typed=(), **options):
        screen, typed = io.StringIO(), list(typed)
        with patch('builtins.input', lambda _p='': typed.pop(0)), contextlib.redirect_stdout(screen):
            try:
                function(*arguments, **options)
                error = ''
            except RuntimeError as problem:
                error = str(problem)
        self.assertEqual(typed, [])
        return screen.getvalue(), error

    def restore(self, *typed, host=None, archive=None):
        return self.go(one.restore, host or Host(), archive, typed=typed, ask_key=lambda: self.key)

    def change(self, slug='pihole'):
        (self.root / slug / 'data/deep/state').write_text('new ' + slug)
        (self.root / slug / 'data/added').write_text('new')
        (self.root / slug / '.env').write_text('PASSWORD="one"\nCOLOR="new"\n')

    def state(self, slug='pihole'):
        folder = self.root / slug
        return (folder / 'data/deep/state').read_text().split()[0], 'new' if (folder / 'data/added').exists() else 'old', 'new' if 'new' in (folder / '.env').read_text() else 'old'

    def test_everything_of_one_service_and_back_again(self):
        manager.archive()
        for slug in NAMES:
            self.change(slug)
        host, identity = Host(), (self.root / 'pihole').stat().st_ino
        text, error = self.restore('1', '1', '1', '1', host=host)
        self.assertEqual(error, '')
        for part in ('  Which one?\n\n  [1] Pi-hole\n  [2] Homepage\n  [3] Vaultwarden\n', '  Which part?\n\n  [1] Everything of this service\n  [2] Only its data\n  [3] Only its settings\n',
                     '  [1] Restore it\n  [2] Cancel\n', '  ✓ Pi-hole is restored\n  Something is wrong? Bring back what was there before:\n\n    sudo mlsk backup undo\n'):
            self.assertIn(part, text)
        self.assertRegex(' '.join(text.split()), r'Pi-hole goes back to \S.*\. What changed in it since then is lost\. The other services stay as they are\.')
        self.assertEqual((self.state(), self.state('vaultwarden')), (('old',) * 3, ('new',) * 3), 'the others keep everything')
        self.assertEqual(host.calls, [('stop', 'pihole'), ('up', 'pihole')])
        self.assertEqual((self.root / 'pihole').stat().st_ino, identity, 'the uninstall still knows the folder')
        text, error = self.go(one.undo, Host(), typed=['1'])
        self.assertEqual((error, self.state()), ('', ('new',) * 3))
        self.assertIn('✓ Pi-hole is back as it was before the restore', text)
        self.assertIn('There is nothing to bring back', self.go(one.undo, Host())[1])

    def test_who_left_after_the_backup_is_named_and_can_be_removed_again(self):
        manager.archive()
        made = '20200101T000000Z'
        accounts.save(self.root, {'p-1': {'name': 'Bor Example', 'email': 'bor@example.com', 'closed': '29990101T000000Z',
                                          'services': {'vaultwarden': {'user': 'bor@example.com', 'member': 'm', 'spec': {}, 'groups': [], 'made': made, 'since': made}}}})
        text, error = self.restore('3', '1', '1', '1')
        self.assertEqual(error, '')
        text = ' '.join(text.split())
        self.assertIn('Bor Example lost access after this backup was made. The restore gives it back. Take it away again afterwards: mlsk people remove "Bor Example"', text)
        self.assertIn('Bor Example has access again, because the backup is older. Take it away: mlsk people remove "Bor Example"', text)
        self.assertNotIn('closed', accounts.load(self.root)['p-1'])
        self.assertNotIn('Bor Example', self.restore('1', '1', '1', '1')[0], 'another service has no accounts')

    def test_only_a_part(self):
        manager.archive()
        for part, wanted in (('2', ('old', 'old', 'new')), ('3', ('new', 'new', 'old'))):
            self.change()
            self.assertEqual(self.restore('1', '1', part, '1')[1], '')
            self.assertEqual(self.state(), wanted)
            self.go(one.undo, Host(), typed=['1'])
            self.assertEqual(self.state(), ('new',) * 3)
        (self.root / 'homepage/config/services.yaml').write_text('new page')
        self.change('homepage')
        self.restore('2', '1', '3', '1')
        self.assertEqual(((self.root / 'homepage/config/services.yaml').read_text(), self.state('homepage')), ('old page', ('new', 'new', 'old')), 'its config folder is a setting')

    def test_parts_that_do_not_fit_together(self):
        manager.archive()
        self.change()
        self.present = False
        text, _ = self.restore('1', '1', '2', '1')
        self.assertIn('Only everything of Pi-hole can be restored from this backup: the program was updated since then', ' '.join(text.split()))
        self.assertEqual(self.state(), ('old',) * 3)
        self.present = True
        (self.root / 'pihole/.env').write_text('PASSWORD="two"\n')
        self.assertIn('a password was changed', ' '.join(self.restore('1', '1', '3', '2')[0].split()))

    def test_a_service_that_does_not_start_is_as_before(self):
        manager.archive()
        self.change()
        host = Host(broken=[True])
        _, error = self.restore('1', '1', '1', '1', host=host)
        self.assertEqual(error, 'Pi-hole was not restored, it runs as before: it is not healthy')
        self.assertEqual((self.state(), host.calls[-1]), (('new',) * 3, ('up', 'pihole')))
        self.assertFalse(one.undo_folder().exists())
        self.assertEqual(list((self.root / '_lab').glob('service-undo*')), [])

    def test_cancel_changes_nothing(self):
        manager.archive()
        self.change()
        host = Host()
        self.assertEqual((self.restore('1', '1', '1', '2', host=host)[1], host.calls, self.state()), ('Nothing was changed.', [], ('new',) * 3))
        self.assertEqual(list((self.root / '_lab/staging').iterdir()), [])

    def test_the_copy_of_one_service(self):
        host = Host()
        text, error = self.go(one.backup, host, 'pihole', 'Pi-hole')
        self.assertEqual((error, text.splitlines()[-1]), ('', '  ✓ Pi-hole is backed up. The other services kept running'))
        self.assertEqual(host.calls, [('stop', 'pihole'), ('restart', 'pihole')])
        copy = one.copies('pihole', self.copies)[0]
        self.assertEqual(manager.finished_archives(self.copies), [], 'it does not count as a full backup')
        self.assertEqual(one.copies('homepage', self.copies), [])
        self.change()
        text, error = self.restore('1', '1', archive=copy)
        self.assertEqual((error, self.state()), ('', ('old',) * 3))
        self.assertNotIn('Which one?', text, 'the file says it')
        self.change()
        self.assertIn('  only this service\n', self.restore('1', '1', '1', '1')[0])
        self.assertIn('This backup does not hold', self._other(copy))
        whole = copy.with_name(copy.name.replace('service-pihole', 'full'))
        shutil.copy(copy, whole)
        whole.with_name(whole.name + '.sha256').write_text(Path(str(copy) + '.sha256').read_text().replace(copy.name, whole.name))
        self.assertIn('This is the copy of one service', self.go(backup_restore.restore, Host(), whole, ask_key=lambda: self.key)[1])

    def _other(self, copy):
        renamed = copy.with_name(copy.name.replace('pihole', 'vaultwarden'))
        shutil.copy(copy, renamed)
        renamed.with_name(renamed.name + '.sha256').write_text(Path(str(copy) + '.sha256').read_text().replace(copy.name, renamed.name))
        return self.restore(archive=renamed)[1]

    def test_only_three_copies_stay(self):
        for number in range(5):
            name = f'melsankel-2026120{number + 1}T000000Z-service-pihole.tar.gz.age'
            (self.copies / name).write_text('x')
            (self.copies / (name + '.sha256')).write_text('x')
        self.go(one.backup, Host(), 'pihole', 'Pi-hole')
        self.assertEqual(len(one.copies('pihole', self.copies)), 3)
        self.assertEqual(len(list(self.copies.iterdir())), 6)

    def test_a_copy_that_fails_starts_the_service_again(self):
        host = Host()
        with patch.object(one.backup_session.Session, 'write_group', side_effect=RuntimeError('disk')):
            self.assertEqual(self.go(one.backup, host, 'pihole', 'Pi-hole')[1], 'disk')
        self.assertEqual((host.calls[-1], list(self.copies.iterdir())), (('restart', 'pihole'), []))

    def test_no_backup_on_this_server(self):
        self.assertIn('There is no backup on this server', self.restore('1')[1])


if __name__ == '__main__':
    unittest.main()
