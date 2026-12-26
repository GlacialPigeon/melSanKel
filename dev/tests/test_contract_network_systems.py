"""Contract for every network system in src/network_systems/: a new file is checked by the same rules."""
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
import network_tools
import plugins

SYSTEMS = plugins.load('network_systems')
NOBODY = SimpleNamespace(which=lambda _n: None, active=lambda _u: False, netplan_dir=Path('/nonexistent'), nm_ethernet=False,
                         interfaces=Path('/nonexistent'))


class Contract(unittest.TestCase):
    def test_the_order_in_which_they_are_asked(self):
        self.assertEqual([system.ID for system in SYSTEMS], ['netplan', 'networkmanager', 'networkd', 'ifupdown'])

    def test_a_system_that_is_not_there_leaves_it_to_the_next(self):
        for system in SYSTEMS:
            self.assertIsNone(system.runs('eth0', NOBODY), system.ID)

    def test_the_plan_names_the_values_and_the_way_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            main = Path(tmp) / 'interfaces'
            main.write_text('auto eth0\niface eth0 inet dhcp\n')
            for system in SYSTEMS:
                with self.subTest(system.ID):
                    plan = system.plan(SimpleNamespace(interface='eth0', address='192.0.2.20', prefix=24, gateway='192.0.2.1', dns=['192.0.2.1', '9.9.9.9'],
                                                       previous_connection='', interfaces=main))
                    self.assertIsInstance(plan, network_tools.Plan)
                    self.assertEqual(plan.system, system.ID)
                    for value in ('192.0.2.20', '192.0.2.1', '9.9.9.9'):
                        self.assertIn(value, plan.content)
                    self.assertTrue(plan.apply and plan.undo)
                    self.assertTrue(hasattr(system, 'NEW_FILE') != hasattr(system, 'MARKER'), 'a new file, or a mark in an existing one')
                    self.assertEqual(plan.original is None, hasattr(system, 'NEW_FILE'))
                    self.assertEqual(main.read_text(), 'auto eth0\niface eth0 inet dhcp\n', 'a plan writes nothing')


if __name__ == '__main__':
    unittest.main()
