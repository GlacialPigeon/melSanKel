#!/usr/bin/env python3
"""Regression test: all local modules used by the installed CLI are deployed.

No Docker, sudo, apt or network calls are made by this test.
"""
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[2]
script = (root/'scripts/generate.sh').read_text()
installer = (root/'install.sh').read_text()
assert 'lab_install_sources "$ROOT" "$stacks/_lab"' in script
assert 'lab_install_sources "$ROOT" "$stacks/_lab" sudo' in installer
with tempfile.TemporaryDirectory(prefix='melsankel-deployment-') as tmp:
    destination = Path(tmp)
    run = subprocess.run(['bash', '-c', 'source "$1/scripts/terminal.sh"; source "$1/scripts/lab-sources.sh"; '
                          'lab_install_sources "$1" "$2"', 'x', str(root), str(destination)],
                         capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    # Every .py file under src/ (sub-folders included) and the three data files are deployed.
    expected = {str(p.relative_to(root/'src')) for p in (root/'src').rglob('*.py') if '__pycache__' not in p.parts}
    expected |= {'image_audit.json', 'supported_systems.json', 'apt_keys.json', 'ocr_languages.json'}
    found = {str(p.relative_to(destination)) for p in destination.rglob('*') if p.is_file()}
    assert found == expected, (sorted(found ^ expected))
    check = subprocess.run([sys.executable, str(destination/'labctl.py'), '--help'],
                           capture_output=True, text=True)
    assert check.returncode == 0, check.stderr
    assert 'vault' in check.stdout.lower()
