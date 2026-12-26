"""One thing, one file: the shared code never compares the name of a service, a channel, a provider, a destination or a network
system. It asks the plugin (src/plugins.py), so a change stays in the file of that thing."""
import ast
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
import channels
import plugins

KINDS = ('services', 'notifiers', 'providers', 'certificate_ways', 'backup_targets', 'network_systems')
NAMES = {plugin.ID for kind in KINDS for plugin in plugins.load(kind)} | {channels.ALL}
# Comparisons that are not about a plugin: (file, the source of the comparison).
ALLOWED = {
    ('src/selftest.py', "name == 'ntfy'"),               # how a line begins: the name is written in lower case
    ('src/cli/services.py', "a.service == 'homepage'"),  # the word after `mlsk repair`
    ('src/dns_upstream.py', "state == 'pihole'"),        # a state of the DNS check, not the service
    ('src/watch.py', "'ntfy' not in ctx.host.channels()"),  # the check of ntfy itself
    ('src/watch.py', "title.split()[0] in ('Vaultwarden', 'Tailscale', 'Split', 'WUD', 'ntfy')"),  # words that keep their capital letters
    ('src/final_summary.py', "app['slug'] == 'homepage'"),  # the start page whose address is shown
    ('src/cli/telegram.py', "row['container'] in ('mlsk-wud', 'wud')"),  # WUD in its own list: it updates itself last
}


def names_in(node):
    values = node.elts if isinstance(node, (ast.Tuple, ast.List, ast.Set)) else [node]
    return {value.value for value in values if isinstance(value, ast.Constant) and isinstance(value.value, str)} & NAMES


class OneFile(unittest.TestCase):
    def test_no_comparison_with_a_name_outside_its_file(self):
        found = set()
        for path in sorted((ROOT / 'src').rglob('*.py')):
            relative = path.relative_to(ROOT).as_posix()
            if path.parent.name in plugins.INTERFACES:
                continue
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.Compare) and any(names_in(part) for part in (node.left, *node.comparators)):
                    found.add((relative, ast.unparse(node)))
        self.assertEqual(sorted(found - ALLOWED), [], 'put it in the file of the plugin (dev/plugins.md)')
        self.assertEqual(sorted(ALLOWED - found), [], 'these exceptions are not needed any more')

    def test_the_package_system_and_the_raspberry_pi_have_one_place(self):
        homes = {'packages.py', 'packages.sh', 'raspberry_pi.py'}
        # A program called from Python is a string of its own, from Bash the first word of a command.
        python, bash = r"""['"](?:dpkg|dpkg-query|apt-get|apt-mark|vcgencmd)['"]""", r'(?m)(?:^\s*|\$\(|sudo |" )(?:dpkg|dpkg-query|apt-get|apt-mark) -'
        for path in [*(ROOT / 'src').rglob('*.py'), *(ROOT / 'scripts').glob('*.sh'), ROOT / 'install.sh']:
            if path.name not in homes:
                self.assertEqual(re.findall(python if path.suffix == '.py' else bash, path.read_text()), [], path.name)


if __name__ == '__main__':
    unittest.main()
