"""The installed copy of the sources follows the clone, including what was removed from it."""
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / 'scripts/lab-sources.sh'


def install(clone, dest):
    command = f'die() {{ echo "$*" >&2; exit 1; }}; source {SCRIPT}; lab_install_sources "{clone}" "{dest}"'
    return subprocess.run(['bash', '-c', command], capture_output=True, text=True)


class LabSources(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        base = Path(self.temp.name)
        self.clone, self.dest = base / 'clone', base / '_lab'
        (self.clone / 'src/backup_targets').mkdir(parents=True)
        for name in ('image_audit.json', 'supported_systems.json', 'apt_keys.json', 'ocr_languages.json'):
            (self.clone / 'src' / name).write_text('{}')
        (self.clone / 'src/labctl.py').write_text('x = 1\n')
        (self.clone / 'src/backup_targets/samba.py').write_text('ID = "samba"\n')
        (self.clone / 'src/backup_targets/gdrive.py').write_text('ID = "gdrive"\n')
        self.dest.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    def test_files_are_copied_with_their_folders(self):
        result = install(self.clone, self.dest)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.dest / 'backup_targets/samba.py').is_file())
        self.assertTrue((self.dest / 'labctl.py').is_file())

    def test_a_module_removed_from_the_clone_is_removed_from_the_installed_copy(self):
        install(self.clone, self.dest)
        (self.dest / 'backup_targets/__pycache__').mkdir()
        (self.dest / 'backup_targets/__pycache__/gdrive.cpython-313.pyc').write_bytes(b'x')
        (self.clone / 'src/backup_targets/gdrive.py').unlink()
        result = install(self.clone, self.dest)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.dest / 'backup_targets/gdrive.py').exists())
        self.assertFalse((self.dest / 'backup_targets/__pycache__/gdrive.cpython-313.pyc').exists())
        self.assertTrue((self.dest / 'backup_targets/samba.py').exists())

    def test_files_that_are_not_python_sources_stay(self):
        install(self.clone, self.dest)
        for name in ('backup-settings.json', 'rclone.conf', 'clone-root'):
            (self.dest / name).write_text('keep')
        install(self.clone, self.dest)
        for name in ('backup-settings.json', 'rclone.conf', 'clone-root'):
            self.assertEqual((self.dest / name).read_text(), 'keep')

    def test_python_files_of_drafts_and_other_data_stay(self):
        install(self.clone, self.dest)
        kept = [self.dest / name for name in ('app-drafts/blog/app.py', 'app-transactions/blog/app.py', 'staging/restore-1/app.py')]
        for path in kept:
            path.parent.mkdir(parents=True)
            path.write_text('keep')
        result = install(self.clone, self.dest)
        self.assertEqual((result.returncode, result.stderr), (0, ''))
        for path in kept:
            self.assertTrue(path.is_file(), path)

    def test_a_removed_module_at_the_top_is_removed_too(self):
        install(self.clone, self.dest)
        (self.dest / 'old_module.py').write_text('x = 1')
        install(self.clone, self.dest)
        self.assertFalse((self.dest / 'old_module.py').exists())

    def test_the_plugin_loader_no_longer_sees_the_removed_plugin(self):
        install(self.clone, self.dest)
        (self.clone / 'src/backup_targets/gdrive.py').unlink()
        install(self.clone, self.dest)
        self.assertEqual(sorted(p.name for p in (self.dest / 'backup_targets').glob('*.py')), ['samba.py'])


if __name__ == '__main__':
    unittest.main()
