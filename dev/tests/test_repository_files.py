"""The files of a public repository: security policy, licence, contributing, issue templates, workflows (7.9)."""
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FILES = ['LICENSE', 'SECURITY.md', 'CONTRIBUTING.md', '.github/pull_request_template.md',
         '.github/ISSUE_TEMPLATE/config.yml', '.github/ISSUE_TEMPLATE/bug_report.yml',
         '.github/ISSUE_TEMPLATE/feature_request.yml']


class RepositoryFiles(unittest.TestCase):
    def test_every_file_exists_and_is_not_empty(self):
        for name in FILES:
            with self.subTest(name=name):
                self.assertTrue((ROOT / name).is_file())
                self.assertGreater(len((ROOT / name).read_text().strip()), 50)

    def test_texts_have_no_em_dash_and_no_secrets(self):
        for name in FILES:
            text = (ROOT / name).read_text()
            with self.subTest(name=name):
                self.assertNotIn('\u2014', text)
                self.assertIsNone(re.search(r'(?i)(password|token)\s*[:=]\s*\S{8,}', text))

    def test_the_security_policy_names_the_private_route(self):
        text = (ROOT / 'SECURITY.md').read_text()
        self.assertIn('Report a vulnerability', text)
        self.assertIn('mlsk version', text)
        config = (ROOT / '.github/ISSUE_TEMPLATE/config.yml').read_text()
        self.assertIn('blank_issues_enabled: false', config)
        self.assertIn('security/advisories/new', config)

    def test_issue_templates_are_valid_forms(self):
        try:
            import yaml
        except ImportError:
            self.skipTest('PyYAML is not installed')
        for name in ('bug_report.yml', 'feature_request.yml', 'config.yml'):
            data = yaml.safe_load((ROOT / '.github/ISSUE_TEMPLATE' / name).read_text())
            with self.subTest(name=name):
                self.assertIsInstance(data, dict)
                if name != 'config.yml':
                    self.assertTrue(data['name'] and data['description'])
                    ids = [item['id'] for item in data['body'] if 'id' in item]
                    self.assertEqual(len(ids), len(set(ids)))
        bug = yaml.safe_load((ROOT / '.github/ISSUE_TEMPLATE/bug_report.yml').read_text())
        self.assertIn('version', [item.get('id') for item in bug['body']])

    def test_everything_runs_on_main_and_one_job_on_other_branches(self):
        checks, lint = ((ROOT / '.github/workflows' / name).read_text() for name in ('config-checks.yml', 'lint.yml'))
        self.assertIn("  quick:\n    if: github.event_name == 'push' && github.ref != 'refs/heads/main'\n", checks)
        self.assertEqual(checks.count("if: github.event_name != 'push' || github.ref == 'refs/heads/main'\n"), 3)
        self.assertNotIn('continue-on-error', checks)
        for text in (checks, lint):
            for part in ('      - main\n', 'pull_request:', 'workflow_dispatch:'):
                self.assertIn(part, text)

    def test_the_licence(self):
        text = (ROOT / 'LICENSE').read_text()
        self.assertIn('\nRequired Notice: Copyright', text)
        self.assertIn('# PolyForm Shield License 1.0.0\n', text)

    def test_the_contributing_commands_exist(self):
        text = (ROOT / 'CONTRIBUTING.md').read_text()
        self.assertIn('bash install.sh test', text)
        self.assertTrue((ROOT / 'dev/plugins.md').is_file())
        self.assertTrue((ROOT / 'dev/release.md').is_file())


if __name__ == '__main__':
    unittest.main()
