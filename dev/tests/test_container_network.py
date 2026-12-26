"""NetworkManager does not touch the interfaces of the containers: the file of step 2, its journal and its removal."""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
import change_journal  # noqa: E402


class ContainerNetwork(unittest.TestCase):
    def run_it(self, folder, active=0, times=1):
        self.file = Path(folder) / 'conf.d/90-melsankel.conf'
        script = f'''set -Eeuo pipefail
source "{ROOT}/scripts/container-network.sh"
CONTAINER_NETWORK_FILE="{self.file}"
journal() {{ echo "journal $1 ${{2##*/}} $([[ -e "$2" ]] && echo there || echo new)" >>"{folder}/calls"; }}
systemctl() {{ return {active}; }}
nmcli() {{ echo "nmcli $*" >>"{folder}/calls"; return 1; }}
''' + 'leave_container_interfaces\n' * times
        done = subprocess.run(['bash', '-c', script], capture_output=True, text=True)
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, '', ''))
        calls = Path(folder) / 'calls'
        return calls.read_text().splitlines() if calls.exists() else []

    def test_the_file_is_recorded_before_it_is_written_and_only_once(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(self.run_it(folder, times=2), ['journal dir-before conf.d new', 'journal file-before 90-melsankel.conf new',
                                                            'journal file-after 90-melsankel.conf there', 'nmcli general reload conf'])
            lines = self.file.read_text().splitlines()
            self.assertEqual(lines[1:], ['[keyfile]', 'unmanaged-devices+=interface-name:veth*'], '+= keeps the devices the owner has set')

    def test_without_networkmanager_nothing_is_written(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(self.run_it(folder, active=3), [])
            self.assertFalse(self.file.exists())

    def test_it_comes_before_docker_and_its_folder_can_be_taken_back(self):
        system = (ROOT / 'scripts/system.sh').read_text()
        self.assertLess(system.index('\nleave_container_interfaces\n'), system.index('Installing Docker'))
        self.assertEqual(change_journal.CREATED_DIRS['/etc/NetworkManager/conf.d'], 'empty')


if __name__ == '__main__':
    unittest.main()
