"""A full backup with several user apps, written group by group, restores as one (4.5, 4.12).

Real age, real archive, a fake Docker host. Apps that left folders out of the backup come back as `prepared`
and are not started; everything else is as before.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src'), str(Path(__file__).parent)]
import app_manifest
import app_registry
import backup_archive
import backup_inventory as inventory
import backup_manager as manager
import backup_restore as restore
import backup_restore_missing as missing
import backup_settings as rules
from _sample_config import sample_config

HAVE_AGE = bool(shutil.which('age') and shutil.which('age-keygen'))
CORE = ('vaultwarden', 'ntfy', 'autokuma')


def manifest(slug, exclude=None):
    document = {'schema_version': 1, 'app': {'name': slug.title(), 'slug': slug}, 'source': {'type': 'compose', 'file': 'compose.yaml'},
                'web': {'enabled': False}, 'integrations': {'backup': True}}
    if exclude:
        document['backup'] = {'exclude': exclude}
    return document


class Host:
    def __init__(self, healthy=True):
        self.calls, self.ok = [], healthy

    def running(self):
        return {slug: ['app'] for slug in (*CORE, 'blog', 'wiki', 'video')}

    def stop(self, slugs):
        self.calls.append(('stop', list(slugs)))

    def up(self, slugs):
        self.calls.append(('up', list(slugs)))

    def healthy(self, slugs):
        return self.ok

    def platform(self):
        return 'linux/amd64'

    def create(self, slug):
        self.calls.append(('create', slug))


def make_folder(root: Path, slug: str, body: bytes):
    folder = root / slug
    (folder / 'data').mkdir(parents=True)
    (folder / 'compose.yaml').write_text('services:\n  app:\n    image: example@sha256:test\n    volumes:\n      - ./data:/data\n')
    (folder / '.env').write_text('PASSWORD="synthetic-only"\n')
    (folder / 'compose.melsankel.yaml').write_text('services:\n  app:\n    labels:\n      wud.watch: "true"\n')  # the managed layer
    (folder / 'data/state.db').write_bytes(body + b' of ' + slug.encode())


def build(base: Path, blog_exclude=None):
    root = base / 'stacks'
    (root / '_lab').mkdir(parents=True)
    core = [{'slug': name, 'name': name} for name in CORE]
    (root / '_lab/apps.json').write_text(json.dumps(core))
    for name in CORE:
        make_folder(root, name, b'state')
    for slug in ('blog', 'wiki', 'video'):
        app_registry.register(root, app_manifest.validate_manifest(manifest(slug, blog_exclude if slug == 'blog' else None)), 'example.org', core)
        make_folder(root, slug, b'state')
        app_registry.set_deployment(root, slug, 'prepared')
        app_registry.set_deployment(root, slug, 'deployed')
    if blog_exclude:
        (root / 'blog/cache').mkdir()
        (root / 'blog/cache/thumbs.bin').write_bytes(b'x' * 100)
    (root / '_lab/telegram.json').write_text('{"token":"t","chat_id":1}')
    key = next(line for line in subprocess.run(['age-keygen'], capture_output=True, text=True, check=True).stdout.splitlines() if line.startswith('AGE-SECRET-KEY-1'))
    (root / '_lab/backup-recipient.txt').write_text(manager.recipient(key) + '\n')
    copies = base / 'copies'
    copies.mkdir()
    data = rules.new_settings(local={'path': str(copies), 'mount': inventory.mount_identity(copies)})
    data['tested'] = ['local']
    (root / '_lab/backup-settings.json').write_text(rules.dump(data))
    cfg = sample_config(ip='192.0.2.20', uid=os.getuid(), gid=os.getgid())
    cfg['paths']['stacks_dir'] = str(root)
    config = base / 'config.toml'
    config.write_text('[paths]\nstacks_dir=' + json.dumps(str(root)) + '\n')
    return root, key, cfg, config


@unittest.skipUnless(HAVE_AGE, 'age is required')
class Restore(unittest.TestCase):
    def start(self, blog_exclude=None):
        temp = tempfile.TemporaryDirectory(prefix='melsankel-restore-apps-')
        self.addCleanup(temp.cleanup)
        self.root, self.key, cfg, config = build(Path(temp.name), blog_exclude)
        stack = ExitStack()
        self.addCleanup(stack.close)
        stack.enter_context(manager.context(self.root, cfg, config))
        stack.enter_context(patch.object(manager, '_share_with_user'))
        import backup_timer
        stack.enter_context(patch.object(backup_timer, 'apply'))
        stack.enter_context(patch.object(backup_timer, 'write_monitor'))
        self.fetch = stack.enter_context(patch.object(restore.restore_images, 'fetch_all', return_value={}))
        return manager.archive(inspect=False)

    def restore(self, archive, host):
        out = io.StringIO()
        with redirect_stdout(out):
            restore.restore(host, archive, ask_key=lambda: self.key, confirm_word=lambda: 'RESTORE')
        return out.getvalue()

    def test_the_archive_is_written_in_parts_and_restores_every_app(self):
        archive = self.start()
        header = backup_archive.extract(archive, self.root.parent / 'check', self.key)
        names = [part['name'] for part in header['parts']]
        self.assertEqual(names, ['core', 'app:blog', 'app:video', 'app:wiki'])
        self.assertEqual(sorted(header['files']).count('blog/data/state.db'), 1)
        for slug in ('blog', 'wiki', 'video', 'vaultwarden'):
            (self.root / slug / 'data/state.db').write_bytes(b'damaged')
        (self.root / 'wiki/data/new.bin').write_bytes(b'not in the backup')
        host = Host()
        self.restore(archive, host)
        for slug in ('blog', 'wiki', 'video', 'vaultwarden'):
            self.assertEqual((self.root / slug / 'data/state.db').read_bytes(), b'state of ' + slug.encode())
        self.assertFalse((self.root / 'wiki/data/new.bin').exists())
        up = [slug for call in host.calls if call[0] == 'up' for slug in call[1]]
        self.assertEqual(sorted(up), sorted([*CORE, 'blog', 'wiki', 'video']))
        states = {record['entry']['slug']: record['entry']['deployment'] for record in app_registry.read_user_apps(self.root)}
        self.assertEqual(states, {'blog': 'deployed', 'wiki': 'deployed', 'video': 'deployed'})

    def test_originals_images_and_state_come_back_exactly(self):
        """6.2: after a restore the user's own files are what they were: bytes, modes, image pins and `deployed`."""
        archive = self.start()

        def tree(slug):
            folder = self.root / slug
            return {str(path.relative_to(folder)): (hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mode & 0o777)
                    for path in sorted(folder.rglob('*')) if path.is_file()}

        before = {slug: tree(slug) for slug in ('blog', 'wiki', 'video')}
        registry_before = [(r['manifest'], r['entry']['slug']) for r in app_registry.read_user_apps(self.root)]
        for slug in before:
            (self.root / slug / 'compose.yaml').write_text('services:\n  app:\n    image: broken:latest\n')
            (self.root / slug / 'data/state.db').write_bytes(b'damaged')
            (self.root / slug / '.env').unlink()
        self.restore(archive, Host())
        for slug in before:
            self.assertEqual(tree(slug), before[slug], slug + ': every file, byte for byte')
            text = (self.root / slug / 'compose.yaml').read_text()
            self.assertIn('image: example@sha256:test', text, 'the pin of the image is the one the user wrote')
            self.assertNotIn(':latest', text)
        states = {record['entry']['slug']: record['entry']['deployment'] for record in app_registry.read_user_apps(self.root)}
        self.assertEqual(states, {'blog': 'deployed', 'wiki': 'deployed', 'video': 'deployed'})
        self.assertEqual([(r['manifest'], r['entry']['slug']) for r in app_registry.read_user_apps(self.root)], registry_before, 'the saved manifests are the same')

    def test_an_app_that_left_folders_out_comes_back_prepared_and_is_not_started(self):
        archive = self.start(blog_exclude=['cache'])
        header = backup_archive.extract(archive, self.root.parent / 'check', self.key)
        self.assertNotIn('blog/cache/thumbs.bin', header['files'])
        shutil.rmtree(self.root / 'blog/cache')
        host = Host()
        text = self.restore(archive, host)
        self.assertIn('Blog was backed up without these folders: blog/cache', ' '.join(text.split()))
        self.assertIn('sudo mlsk app deploy blog', ' '.join(text.split()))
        up = [slug for call in host.calls if call[0] == 'up' for slug in call[1]]
        self.assertNotIn('blog', up)
        self.assertIn('wiki', up)
        states = {record['entry']['slug']: record['entry']['deployment'] for record in app_registry.read_user_apps(self.root)}
        self.assertEqual(states, {'blog': 'prepared', 'wiki': 'deployed', 'video': 'deployed'})
        combined = {item['slug']: item.get('deployment') for item in json.loads((self.root / '_lab/apps.json').read_text())}
        self.assertEqual(combined['blog'], 'prepared')
        self.assertEqual((self.root / 'blog/data/state.db').read_bytes(), b'state of blog')
        self.assertFalse((self.root / 'blog/cache').exists(), 'the folder that was left out is not invented')

    def test_a_complete_backup_has_nothing_to_report(self):
        archive = self.start()
        header = backup_archive.extract(archive, self.root.parent / 'check2', self.key)
        self.assertEqual(missing.find(header), {})
        self.assertEqual(missing.notice_lines({}), [])

    # --- a user application never stops the restore -------------------------------------------------------------------

    def test_an_application_that_does_not_start_is_named_and_the_rest_runs(self):
        archive = self.start()

        class Failing(Host):
            def up(self, slugs):
                super().up(slugs)
                if 'video' in slugs:
                    raise RuntimeError('video · Starting failed.\ndetails')
        host = Failing()
        (self.root / 'video/data/state.db').write_bytes(b'damaged')
        text = ' '.join(self.restore(archive, host).split())
        self.assertIn('Video is not running: it did not start: video · Starting failed.', text)
        self.assertIn(('up', ['wiki']), host.calls)
        self.assertNotIn('previous data is back', text)
        self.assertEqual((self.root / 'video/data/state.db').read_bytes(), b'state of video', 'its data is restored all the same')

    def test_an_image_that_cannot_be_downloaded_leaves_out_only_that_application(self):
        archive = self.start()
        self.fetch.return_value = {'blog': 'its image cannot be downloaded: example'}
        host = Host()
        text = ' '.join(self.restore(archive, host).split())
        self.assertIn('Blog is not running: its image cannot be downloaded: example', text)
        self.assertNotIn(('up', ['blog']), host.calls)
        self.assertIn(('up', ['wiki']), host.calls)

    def test_missing_programs_are_announced_before_the_download(self):
        archive = self.start()
        self.assertNotIn('programs are missing', self.restore(archive, Host()))
        self.fetch.side_effect = lambda *_, notice, **__: notice() or {}
        self.assertIn('Some programs are missing on this server and are downloaded first. Your services keep running meanwhile.',
                      ' '.join(self.restore(archive, Host()).split()))
        host = Host()
        host.running = dict  # a new server: nothing runs yet
        text = ' '.join(self.restore(archive, host).split())
        self.assertIn('are downloaded first.', text)
        self.assertNotIn('keep running', text)

    def test_images_are_fetched_before_anything_stops(self):
        archive = self.start()
        host = Host()
        self.fetch.side_effect = RuntimeError('pihole: its image cannot be downloaded')
        with self.assertRaisesRegex(RuntimeError, 'pihole'):
            self.restore(archive, host)
        self.assertEqual(host.calls, [])

    def test_an_application_the_person_stopped_stays_stopped(self):
        original = manager.archive

        def with_intent(**options):
            (self.root / '_lab/app-intent.json').write_text('{"blog": true, "wiki": true}')
            return original(**options)
        with patch.object(manager, 'archive', with_intent):
            archive = self.start()
        host = Host()
        self.restore(archive, host)
        self.assertEqual([call for call in host.calls if call == ('up', ['video'])], [])
        self.assertIn(('up', ['blog']), host.calls)


class Missing(unittest.TestCase):
    def test_find_lists_the_paths_per_app_with_their_root(self):
        found = missing.find({'inventory': {'roots': [
            {'archive': 'blog', 'app': 'blog', 'exclude': ['cache', 'tmp']},
            {'archive': '_external/media', 'app': 'blog', 'exclude': ['raw']},
            {'archive': 'pihole', 'app': 'pihole'}, {'archive': '_lab/apps.json', 'kind': 'control'}]}})
        self.assertEqual(found, {'blog': ['_external/media/raw', 'blog/cache', 'blog/tmp']})

    def test_files_that_are_copied_as_changes_are_not_missing(self):
        self.assertEqual(missing.find({'inventory': {'changes': ['nextcloud'], 'roots': [{'archive': 'nextcloud', 'app': 'nextcloud', 'exclude': ['html', 'postgres']}]}}), {})

    def test_mark_prepared_skips_what_is_not_a_user_app(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / '_lab').mkdir()
            (root / '_lab/apps.json').write_text('[]')
            self.assertEqual(missing.mark_prepared(root, {'ghost': ['x']}), [])

    def test_notice_has_no_em_dash(self):
        self.assertNotIn('\u2014', '\n'.join(missing.notice_lines({'blog': ['blog/cache']})))


if __name__ == '__main__':
    unittest.main()
