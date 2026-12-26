#!/usr/bin/env python3
"""Image pulls are limited to missing images in services being activated."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from cli import base as cli_base
from cli import services as cli_services
import catalogue
import subprocess

model={'services':{
    'hub':{'image':'hub:1'},
    'agent':{'image':'agent:1','profiles':['agent']},
    'ml':{'image':'ml:1','profiles':['ml']},
}}
with patch.object(cli_base,'compose',return_value=SimpleNamespace(stdout=json.dumps(model))) as compose, \
     patch.object(subprocess,'run',side_effect=[
         SimpleNamespace(returncode=0,stdout=catalogue.PLATFORM),
         SimpleNamespace(returncode=1,stdout=''),
     ]) as run, patch.object(cli_base,'task') as task:
    cli_services.ensure_images('demo')
    compose.assert_called_once_with('demo','config','--format','json',capture_output=True,text=True)
    assert run.call_count==1
    task.assert_not_called()

with patch.object(cli_base,'compose',return_value=SimpleNamespace(stdout=json.dumps(model))), \
     patch.object(subprocess,'run',return_value=SimpleNamespace(returncode=1,stdout='')) as run, \
     patch.object(cli_base,'task') as task:
    cli_services.ensure_images('demo',profiles=('agent',))
    assert run.call_count==2
    assert task.call_count==2
    assert all(call.args[0][-1] in ('hub:1','agent:1') for call in task.call_args_list)
print('START IMAGE TEST OK: only default/selected profiles, missing or wrong-platform images pulled')
