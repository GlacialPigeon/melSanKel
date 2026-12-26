"""Explicit cleanup of unused images and managed stopped containers."""
import json
import re
import subprocess
import sys
from pathlib import Path
from terminal_format import Progress, blank_line, columns, heading as _heading, status as _status
from setup_config import load
from compose_files import arguments
from backup_estimate import size_text
from terminal_format import output as print
from interaction import choice as choose_number


def docker(*args,missing_ok=False):
    result=subprocess.run(['docker',*map(str,args)],text=True,capture_output=True)
    if result.returncode and not missing_ok:
        raise RuntimeError('Docker cleanup command failed: '+result.stderr.strip()[-500:])
    return result.stdout


_UNITS={'B':1,'kB':1e3,'MB':1e6,'GB':1e9,'TB':1e12}


def build_cache():
    """The bytes that `docker builder prune` removes, or None when Docker does not say it in a known form.

    Prune keeps what a build uses now, what is shared, and the parts of BuildKit itself.
    """
    try:
        rows=json.loads(docker('system','df','--verbose','--format','{{json .}}',missing_ok=True))['BuildCache'] or []
        total=0
        for row in rows:
            if 'true' in (str(row['InUse']).lower(),str(row['Shared']).lower()) or row['CacheType'] in ('internal','frontend'):continue
            number,unit=re.fullmatch(r'([\d.]+)\s*([kMGT]?B)',row['Size']).groups()
            total+=float(number)*_UNITS[unit]
        return int(total)
    except (ValueError,KeyError,TypeError,AttributeError):return None


def image_name(image):
    """An image without a tag still has the name that it was downloaded with."""
    known=[value.partition('@')[0] for value in image.get('RepoDigests') or []]
    return known[0] if known else 'no name, '+image['Id'].removeprefix('sha256:')[:12]


def plan():
    root=Path(load()['paths']['stacks_dir']).resolve()
    from app_registry import with_project
    apps=with_project(json.loads((root/'_lab/apps.json').read_text()),root)
    slugs={app['slug'] for app in apps}
    ids=docker('ps','-aq').split()
    containers=json.loads(docker('inspect',*ids)) if ids else []
    stopped=[]
    retained=set()
    for item in containers:
        labels=item.get('Config',{}).get('Labels') or {}
        slug=labels.get('io.melsankel.app','')
        managed=(labels.get('io.melsankel.managed')=='true' and slug in slugs
                 and labels.get('com.docker.compose.project')=='mlsk-'+slug
                 and labels.get('com.docker.compose.project.working_dir')==str(root/slug))
        if managed and not item['State'].get('Running'):
            stopped.append({'id':item['Id'],'name':item['Name'].lstrip('/'),'status':item['State'].get('Status','unknown')})
        else:retained.add(item['Image'])
    references=set()
    for app in apps:
        folder=root/app['slug']
        text=docker('compose',*arguments(folder),'--profile','*','config','--images')
        references.update(text.split())
    prepared=json.loads(docker('image','inspect',*sorted(references),missing_ok=True) or '[]') if references else []
    protected={image['Id'] for image in prepared}
    all_ids=set(docker('image','ls','-aq','--no-trunc').split())
    all_images=json.loads(docker('image','inspect',*sorted(all_ids))) if all_ids else []
    removals={}
    eligible=set()
    for image in all_images:
        image_id=image['Id']
        if image_id in retained:continue
        if not image.get('RepoTags') and image_id not in protected:
            removals[image_id]=image_id;eligible.add(image_id)
    chosen=[image for image in all_images if image['Id'] in eligible]
    return {'stopped_containers':stopped,'images':removals,'cache':build_cache(),
            'names':{image['Id']:image_name(image) for image in chosen},'sizes':{image['Id']:image.get('Size',0) for image in chosen}}


def counted(number,word):
    return f"{number} {word}{'' if number==1 else 's'}"


def show(items):
    """What can be removed, by kind: how many, and how much space it takes."""
    rows=[]
    if items['images']:
        rows.append(('Old images',len(items['images']),'up to '+size_text(sum(items['sizes'].values()))))
        rows+=[('  '+items['names'][key],'',size_text(items['sizes'][key])) for key in items['images']]
    if items['cache'] is None or items['cache']:
        rows.append(('Build cache','','its size is not known' if items['cache'] is None else size_text(items['cache'])))
    if items['stopped_containers']:
        rows.append(('Stopped containers',len(items['stopped_containers']),'mlsk start makes a new one'))
        rows+=[('  '+item['name'],'',item['status']) for item in items['stopped_containers']]
    names=max(len(name) for name,_,_ in rows)+2
    numbers=max(len(str(number)) for _,number,_ in rows)
    columns([((name.ljust(names)+str(number).rjust(numbers)) if numbers else name.ljust(names-2),text) for name,number,text in rows])
    blank_line();print('  Your data and volumes stay as they are.')


def clean(dry_run=False):
    _heading('DOCKER CLEANUP')
    with Progress('Looking for what can be removed') as progress:
        items=plan()
        progress.clear()
    if not items['images'] and not items['stopped_containers'] and items['cache']==0:
        _status('','There is nothing to clean','success');return
    show(items)
    if dry_run:return
    if not sys.stdin.isatty():raise RuntimeError('Use an interactive terminal or mlsk clean --dry-run.')
    blank_line();print('  [1] Clean\n  [2] Cancel\n')
    choice=choose_number(yes_no=True)
    if choice!='1':
        print('  Cleanup cancelled.');return
    # No force flag: Docker refuses removal if a container starts after preview.
    for item in items['stopped_containers']:docker('rm',item['id'])
    skipped=[];removed=0
    for reference in items['images']:
        info=json.loads(docker('image','inspect',reference,missing_ok=True) or '[]')
        if not info:continue
        if info[0]['Id']!=items['images'][reference]:
            skipped.append(reference);continue
        try:docker('image','rm',reference);removed+=1
        except RuntimeError:skipped.append(reference)
    docker('builder','prune','-f')
    done=([counted(removed,'image')] if removed else [])+(['the build cache'] if items['cache']!=0 else [])
    done+=[counted(len(items['stopped_containers']),'container')] if items['stopped_containers'] else []
    if done:_status('','Cleaned: '+', '.join(done),'success')
    if skipped:_status('','Kept, because something still uses them: '+', '.join(items['names'][key] for key in skipped),'warning')
