#!/usr/bin/env python3
"""Cleanup preserves prepared images, foreign containers/images and all volumes."""
import contextlib
import io
import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
import cleanup
import terminal_format


def shown(call,answer='2',terminal=True):
    out=io.StringIO()
    environment={'COLUMNS':'80','LC_ALL':'C.UTF-8'}
    with patch.dict(os.environ,environment),contextlib.redirect_stdout(out),patch.object(cleanup.sys.stdin,'isatty',return_value=terminal),\
            patch('builtins.input',return_value=answer):
        terminal_format.output('  before');call()
    return out.getvalue().partition('  before\n')[2]


with tempfile.TemporaryDirectory(prefix='melsankel-clean-test-') as name:
    root=Path(name);(root/'_lab').mkdir();(root/'_lab/apps.json').write_text(json.dumps([{'slug':'mailpit'},{'slug':'vaultwarden'}]))
    def container(cid,slug,image,running,managed=True):
        labels={'io.melsankel.managed':'true','io.melsankel.app':slug,'com.docker.compose.project':'mlsk-'+slug,'com.docker.compose.project.working_dir':str(root/slug)} if managed else {}
        return {'Id':cid,'Name':'/mlsk-'+slug,'Image':image,'Config':{'Labels':labels},'State':{'Running':running,'Status':'running' if running else 'exited'}}
    containers=[container('a','mailpit','sha256:a',False),container('b','foreign','sha256:b',False,False),container('c','vaultwarden','sha256:c',True)]
    images={key:{'Id':'sha256:'+key,'RepoTags':[tag] if tag else [],'Size':1024} for key,tag in [('a','mailpit:latest'),('b','foreign:latest'),('c','vaultwarden:latest'),('d',None)]}
    refs={'mailpit:latest':'a','vaultwarden:latest':'c',**{'sha256:'+key:key for key in images}}
    commands=[]
    def docker(*args,missing_ok=False):
        commands.append(tuple(map(str,args)))
        if args[:2]==('ps','-aq'):return 'a\nb\nc\n'
        if args[0]=='inspect':return json.dumps(containers)
        if args[0]=='compose':return ('vaultwarden:latest' if 'vaultwarden' in str(args[2]) else 'mailpit:latest')+'\n'
        if args[:2]==('image','ls'):return '\n'.join('sha256:'+key for key in images)
        if args[:2]==('image','inspect'):return json.dumps([images[refs[str(ref)]] for ref in args[2:] if str(ref) in refs])
        return ''
    with patch.object(cleanup,'load',return_value={'paths':{'stacks_dir':str(root)}}),patch.object(cleanup,'docker',side_effect=docker):
        plan=cleanup.plan()
        assert set(plan['images'])=={'sha256:d'}
        assert [item['id'] for item in plan['stopped_containers']]==['a']
        cleanup.clean(dry_run=True)
        assert not any(cmd[0] in ('rm','builder') or cmd[:2]==('image','rm') for cmd in commands)
        with patch.object(cleanup.sys.stdin,'isatty',return_value=True),patch('builtins.input',return_value='2'):
            cleanup.clean()
        assert not any(cmd[0]=='rm' for cmd in commands)
        with patch.object(cleanup.sys.stdin,'isatty',return_value=True),patch('builtins.input',return_value='1'):
            cleanup.clean()
        assert ('rm','a') in commands and ('rm','b') not in commands
        assert ('image','rm','sha256:d') in commands
        assert not any(cmd[:2]==('image','rm') and 'mailpit:latest' in cmd for cmd in commands)
        assert not any('foreign:latest' in cmd and cmd[:2]==('image','rm') for cmd in commands)
        assert ('builder','prune','-f') in commands
        assert not any('volume' in cmd or '-v' in cmd or '--force' in cmd for cmd in commands)

        # The whole screen: by kind, names instead of long identifiers, no question when nothing would change
        MIB=1024**2
        images['d'].update(RepoDigests=['vaultwarden/server@sha256:1111'],Size=250*MIB)
        images['e']={'Id':'sha256:e'+'0'*63,'RepoTags':[],'RepoDigests':[],'Size':979*MIB};refs[images['e']['Id']]='e'
        cache=[{'InUse':'false','Shared':'false','CacheType':'regular','Size':'300MB'},{'InUse':'false','Shared':'false','CacheType':'source.local','Size':'56.5MB'},
               {'InUse':'true','Shared':'false','CacheType':'regular','Size':'9GB'},{'InUse':'false','Shared':'true','CacheType':'regular','Size':'9GB'},
               {'InUse':'false','Shared':'false','CacheType':'frontend','Size':'9GB'}]
        def images_listed():return '\n'.join(image['Id'] for image in images.values())
        def answer(*args,missing_ok=False):
            if args[:2]==('image','ls'):return images_listed()
            if args[:2]==('system','df'):return json.dumps({'BuildCache':cache})
            return docker(*args,missing_ok=missing_ok)
        title='\nDOCKER CLEANUP\n──────────────\n\n'
        table=title+'''  Old images               2  up to 1.20 GiB
    vaultwarden/server        250 MiB
    no name, e00000000000     979 MiB
  Build cache                 340 MiB
  Stopped containers       1  mlsk start makes a new one
    mlsk-mailpit              exited

  Your data and volumes stay as they are.
'''
        menu='\n  [1] Clean\n  [2] Cancel\n\n'
        used=set()
        def refusing(*args,missing_ok=False):
            if args[:2]==('image','rm') and args[2] in used:raise RuntimeError('image is being used')
            return answer(*args,missing_ok=missing_ok)
        with patch.object(cleanup,'docker',side_effect=refusing):
            assert shown(lambda:cleanup.clean(dry_run=True))==table
            assert shown(cleanup.clean)==table+menu+'  Cleanup cancelled.\n'
            assert shown(cleanup.clean,'1')==table+menu+'  ✓ Cleaned: 2 images, the build cache, 1 container\n'
            used.add('sha256:d')
            assert shown(cleanup.clean,'1').endswith('  ✓ Cleaned: 1 image, the build cache, 1 container\n  ! Kept, because something still uses them: vaultwarden/server\n')
            # Nothing would change: no question, also without a terminal
            del images['d'],images['e'];containers[0]['State']={'Running':True,'Status':'running'}
            cache[:]=[row for row in cache if row['Size']=='9GB'];commands.clear()
            for terminal in (True,False):
                assert shown(cleanup.clean,terminal=terminal)==shown(lambda:cleanup.clean(dry_run=True))==title+'  ✓ There is nothing to clean\n'
            assert not any(cmd[0] in ('rm','builder') or cmd[:2]==('image','rm') for cmd in commands)
            # Only the cache: no column of numbers. A size that Docker does not say is not taken for nothing.
            cache.append({'InUse':'false','Shared':'false','CacheType':'regular','Size':'1.05GB'})
            assert shown(cleanup.clean,'1')==title+'  Build cache  1001 MiB\n\n  Your data and volumes stay as they are.\n'+menu+'  ✓ Cleaned: the build cache\n'
            cache.append({'Size':'?'})
            assert '  Build cache  its size is not known\n' in shown(lambda:cleanup.clean(dry_run=True))
print('CLEANUP TEST OK: dry run, cancel, protected prepared/running/foreign images, managed stopped containers only and no volumes')
