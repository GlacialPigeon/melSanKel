"""A clean system has no PyYAML until step 2 of the installation (system.sh), so everything that runs before it must start without it."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PROGRAM = '''
import sys
sys.modules["yaml"] = None  # importing it now raises ImportError, as on a clean Debian
sys.path.insert(0, sys.argv[1])
import plugins
for kind in ("services", "providers", "notifiers", "backup_targets", "bot_commands"):
    assert plugins.load(kind), kind
import setup_config, host_checks, os_support, installer_storage, install_plan, answers, core_images
import phase_state, host_guard, steps, dns_upstream, interaction, install_status, final_summary, catalogue
print("ok")
'''


class WithoutYaml(unittest.TestCase):
    def test_plugins_and_the_installer_modules_load_without_pyyaml(self):
        with tempfile.TemporaryDirectory() as temp:
            result = subprocess.run([sys.executable, '-c', PROGRAM, str(ROOT / 'src')], capture_output=True, text=True, cwd=temp)
        self.assertEqual(result.returncode, 0, result.stderr[-800:])
        self.assertEqual(result.stdout.strip(), 'ok')

    def test_modules_that_run_before_step_two_do_not_import_yaml_at_the_top(self):
        for name in ('catalogue.py', 'plugins.py', 'setup_config.py', 'phase_state.py', 'answers.py'):
            with self.subTest(module=name):
                lines = (ROOT / 'src' / name).read_text().splitlines()
                self.assertNotIn('import yaml', [line for line in lines if line.startswith(('import yaml', 'from yaml'))])
        for path in (ROOT / 'src/services').glob('*.py'):
            with self.subTest(module=path.name):
                self.assertFalse(any(line.startswith(('import yaml', 'from yaml')) for line in path.read_text().splitlines()))


if __name__ == '__main__':
    unittest.main()
