"""mlsk internal app-tools: the building blocks of the App Manager, one step each.

`mlsk app wizard` and `mlsk app apply` use these steps themselves. They stay available for scripts and for
looking closer, but they are not part of the short help (D14). Not deleted, only out of the way.

    mlsk internal app-tools ACTION [FILE] [options]
"""
import json
from pathlib import Path
from terminal_format import output as print
import backup_manager
import cli.registry as registry
import cli.base as base
import cli.services as services

ACTIONS = ('check', 'prepare', 'plan', 'ready', 'install', 'add', 'edit', 'batch-check', 'batch-prepare',
           'start-plan', 'image', 'draft-image', 'draft-compose')


def _setup(q):
    q.add_argument('action', choices=list(ACTIONS))
    q.add_argument('file', nargs='?')
    q.add_argument('--stage', action='append', default=[], help='Staged app folder; repeat for batch-check or batch-prepare')
    q.add_argument('--app', action='append', default=[], help='App identifier; repeat for start-plan')
    q.add_argument('--domain', help='Base domain for read-only infrastructure plan')
    q.add_argument('--stacks', help='Existing data folder (install only)')
    q.add_argument('--name')
    q.add_argument('--slug')
    q.add_argument('--service')
    q.add_argument('--port', type=int)
    q.add_argument('--subdomain')
    q.add_argument('--output', help='Staging folder; must not exist')


@registry.command('app-tools', internal=True, setup=_setup, runtime=False)
def _run(a):
    if a.action in NO_FILE:
        NO_FILE[a.action](a)
        return
    if not a.file:
        raise ValueError('app-tools '+a.action+' requires a file or folder argument')
    WITH_FILE[a.action](a)


def _json(value):
    print(json.dumps(value,indent=2,ensure_ascii=False))


def _start_plan(a):
    import app_dependencies, app_registry
    base.apply_runtime()
    if not a.app:
        raise ValueError('start-plan requires at least one --app SLUG')
    user_records=app_registry.read_user_apps(base.ROOT)
    user_slugs={item['entry']['slug'] for item in user_records}
    core_records=[{'entry': entry, 'manifest': {}}
                  for entry in base.apps() if entry['slug'] not in user_slugs]
    result=app_dependencies.plan_start(
        user_records+core_records, a.app, is_running=services.is_running)
    _json(result)
    if not result['ready']:
        raise SystemExit(2)


def _batch_prepare(a):
    import app_batch_prepare
    base.apply_runtime()
    if not a.stage:
        raise ValueError('batch-prepare requires --stage FOLDER (repeatable)')
    with backup_manager.operation_lock():
        result=app_batch_prepare.prepare_batch(base.ROOT,[Path(item) for item in a.stage],prepare=services.prepare_stage)
    _json(result)
    if result['status']!='completed':
        raise SystemExit(2)


def _batch_check(a):
    import app_batch, app_integration_probes
    base.apply_runtime()
    if not a.stage:raise ValueError('batch-check requires at least one --stage FOLDER')
    result=app_batch.check_batch_infrastructure(
        base.ROOT, [Path(item) for item in a.stage],
        probe_factory_with_stage=lambda manifest, stage, root=base.ROOT: app_integration_probes.make_probes(
            manifest, base.DOMAIN, base.HOST, stacks=root,
            staged_compose=stage / 'compose.yaml'))
    _json(result)
    if not result['ready']:raise SystemExit(2)


def _draft(a):
    import app_drafts
    if not a.file or not a.name or not a.slug:
        raise ValueError('draft requires SOURCE --name NAME --slug SLUG')
    base.apply_runtime()
    with backup_manager.operation_lock():
        if a.action=='draft-image':
            if a.service:
                raise ValueError('draft-image generates service app; omit --service')
            result=app_drafts.create_image(
                base.ROOT,a.file,a.name,a.slug,base.DOMAIN,port=a.port,
                subdomain=a.subdomain)
        else:
            result=app_drafts.create_compose(
                base.ROOT,Path(a.file),a.name,a.slug,base.DOMAIN,
                service=a.service,port=a.port,
                subdomain=a.subdomain)
    _json(result)
    print('  Draft saved. No containers or integrations were changed.')
    print('  Next: sudo mlsk internal app-tools install '+str(result.get('path',''))+' --stacks '+str(base.ROOT)+', then sudo mlsk app deploy '+a.slug)


def _image(a):
    import app_image
    if not a.file or not a.name or not a.slug or not a.output:
        raise ValueError('image requires IMAGE --name NAME --slug SLUG --output DIR')
    if a.service:
        raise ValueError('image uses a generated app service; do not set --service')
    manifest=app_image.prepare_image(
        a.file,Path(a.output),a.name,a.slug,port=a.port,subdomain=a.subdomain)
    print('  Prepared offline image project: '+str(Path(a.output)))
    _json({'slug':manifest['app']['slug'],'web':manifest['web'],'docker_started':False,'integrated':False})


def _check(a):
    import app_import
    result=app_import.deployment_preflight(Path(a.file))
    _json(result)
    if result['blockers']:
        raise SystemExit(2)


def _edit(a):
    import app_drafts, app_registry
    if not a.slug:raise ValueError('edit requires --slug APP')
    base.apply_runtime()
    manifest_path=Path(a.file)
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise ValueError('manifest must be a regular file')
    manifest=json.loads(manifest_path.read_text(encoding='utf-8'))
    with backup_manager.operation_lock():
        canonical=app_drafts.draft_directory(base.ROOT,a.slug)
        if canonical.exists() or canonical.is_symlink():
            result=app_drafts.update_manifest(base.ROOT,a.slug,manifest,base.DOMAIN)
        else:
            result=app_registry.update_saved(base.ROOT,a.slug,manifest,base.DOMAIN)
            print('  NOTE: External staged manifests are not updated automatically.')
    _json(result)


def _add(a):
    import app_registry
    if not a.domain:raise ValueError('add requires --domain BASE_DOMAIN')
    base.apply_runtime()
    if a.domain.strip('.').lower()!=base.DOMAIN.strip('.').lower():
        raise ValueError('add domain must match the configured melSanKel domain')
    manifest_path=Path(a.file)
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise ValueError('manifest must be a regular file')
    manifest=json.loads(manifest_path.read_text(encoding='utf-8'))
    with backup_manager.operation_lock():
        result=app_registry.register(base.ROOT,manifest,base.DOMAIN)
    _json(result)


def _install(a):
    if not a.stacks:raise ValueError('install requires --stacks PATH')
    base.apply_runtime()
    if Path(a.stacks).resolve()!=base.ROOT:
        raise ValueError('install --stacks must match the configured data folder')
    with backup_manager.operation_lock():
        result=services.prepare_stage(Path(a.file),base.ROOT)
    _json(result)


def _ready(a):
    import app_deploy
    result=app_deploy.check_staged(Path(a.file))
    _json(result)
    if not result['ready']:raise SystemExit(2)


def _plan(a):
    import app_plan
    if not a.domain:
        raise ValueError('plan requires --domain BASE_DOMAIN')
    manifest=json.loads(Path(a.file).read_text(encoding='utf-8'))
    _json(app_plan.plan(manifest,a.domain))


def _prepare(a):
    import app_import
    if not a.name or not a.slug or not a.output:
        raise ValueError('prepare requires --name, --slug and --output')
    manifest=app_import.prepare(Path(a.file),Path(a.output),a.name,a.slug,a.service,a.port,a.subdomain)
    print('  Prepared: '+str(Path(a.output)))
    print('  Web: '+('yes' if manifest['web']['enabled'] else 'no'))
    print('  No containers were started and no integrations were changed.')


# Actions that read their own options (no FILE) and the ones that need a FILE or folder.
NO_FILE = {'start-plan': _start_plan, 'batch-prepare': _batch_prepare, 'batch-check': _batch_check,
           'draft-image': _draft, 'draft-compose': _draft, 'image': _image}
WITH_FILE = {'check': _check, 'edit': _edit, 'add': _add, 'install': _install, 'ready': _ready, 'plan': _plan, 'prepare': _prepare}
