#!/usr/bin/env python3
"""Docker volumes and folders outside an application come back; what was there is never deleted without a way back."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import backup_restore
import restore_extra as extra


def meta(kind, **more):
    import os
    return {'type': kind, 'uid': os.getuid(), 'gid': os.getgid(), 'mode': 0o755 if kind == 'directory' else 0o640, 'mtime_ns': 10 ** 18, 'xattrs': {}, **more}


class Extra(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.content, self.previous = self.base / 'content', self.base / 'previous'
        self.volume, self.media = self.base / 'docker/volume/_data', self.base / 'srv/media'
        self.volume.mkdir(parents=True)
        for name in ('_volumes/v1', '_external/e1'):
            (self.content / name / 'sub').mkdir(parents=True)
            (self.content / name / 'sub/file').write_text('from the backup ' + name)
        binding = {'app': 'blog', 'service': 'db', 'target': '/data'}
        self.manifest = {'inventory': {'roots': [
            {'archive': 'blog', 'kind': 'bind', 'source': '/opt/stacks/blog', 'app': 'blog'},
            {'archive': '_volumes/v1', 'kind': 'volume', 'source': '/var/lib/docker/volumes/old/_data', 'volume': 'old', 'bindings': [binding]},
            {'archive': '_external/e1', 'kind': 'bind', 'source': str(self.media), 'bindings': [{**binding, 'target': '/media'}]}]},
            'files': {f'{root}{path}': meta(kind) for root in ('_volumes/v1', '_external/e1')
                      for path, kind in (('', 'directory'), ('/sub', 'directory'), ('/sub/file', 'file'))}}
        item = patch.object(extra, 'volume_folder', lambda *_: self.volume)
        item.start()
        self.addCleanup(item.stop)

    def put(self, **options):
        return extra.put_back(self.manifest, self.content, 'blog', 'mlsk-blog', options.get('copy', backup_restore._put), self.previous, 'NOW', options.get('done', set()))

    def test_both_come_back_on_a_new_device(self):
        done = set()
        self.assertEqual(self.put(done=done), [])
        self.assertEqual((self.volume / 'sub/file').read_text(), 'from the backup _volumes/v1')
        self.assertEqual((self.media / 'sub/file').read_text(), 'from the backup _external/e1')
        self.assertEqual((self.media / 'sub/file').stat().st_mode & 0o777, 0o640)
        self.assertEqual(done, {'_volumes/v1', '_external/e1'})

    def test_a_folder_with_data_is_kept_under_another_name(self):
        self.media.mkdir(parents=True)
        (self.media / 'mine').write_text('mine')
        (self.volume / 'new').write_text('made by the first start')
        notes = self.put()
        self.assertEqual((self.base / 'srv/media.before-restore-NOW/mine').read_text(), 'mine')
        self.assertIn('was not empty', notes[0])
        self.assertFalse((self.volume / 'new').exists())

    def test_a_failure_puts_everything_back(self):
        self.media.mkdir(parents=True)
        (self.media / 'mine').write_text('mine')
        (self.volume / 'old').write_text('old')

        def failing(content, manifest, item, target):
            backup_restore._put(content, manifest, item, target)
            if item['archive'].startswith('_external'):
                raise OSError('disk full')
        with self.assertRaises(OSError):
            self.put(copy=failing)
        self.assertEqual([p.name for p in self.volume.iterdir()], ['old'])
        self.assertEqual([p.name for p in self.media.iterdir()], ['mine'])
        self.assertEqual([p.name for p in (self.base / 'srv').iterdir()], ['media'])

    def test_a_shared_root_is_put_back_once(self):
        done = {'_volumes/v1'}
        (self.volume / 'running').write_text('used by the first application')
        self.put(done=done)
        self.assertTrue((self.volume / 'running').exists())

    def test_places_that_are_refused(self):
        for path in ('/etc/x', '/usr', '/', '/var/lib/docker/volumes/x'):
            self.assertIn('system folder', extra.external_problem(Path(path)), path)
        with patch.object(extra.backup_inventory, 'mount_identity', lambda _: {'target': '/'}):
            self.assertIn('not connected', extra.external_problem(Path('/mnt/disk-that-is-not-here/media')))
        link = self.base / 'link'
        link.symlink_to(self.volume)
        self.assertIn('link', extra.external_problem(link / 'x'))

    def test_the_restore_accepts_an_archive_with_them(self):
        """Before, one volume made the whole archive impossible to restore, although its backup was VERIFIED."""
        self.manifest['inventory']['apps'] = ['blog']
        targets = backup_restore._targets(self.manifest, Path('/opt/stacks'))
        self.assertEqual([item['archive'] for item, _ in targets], ['blog'])
        self.assertEqual(sorted(extra.roots_of(self.manifest)), ['blog'])


if __name__ == '__main__':
    unittest.main()
