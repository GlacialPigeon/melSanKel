"""A new password for a service of the server (B42). melSanKel signs in to these services itself, so the password changes in the service
and in its `.env` together. Nothing is asked or shown here (B49). Every service file says in `change_password(new)` how it is done there;
it raises an error, with the old password still in use, when it did not work.

Afterwards the service is marked, so the next `mlsk vault sync` puts the password into its entry in Vaultwarden."""
from __future__ import annotations

import subprocess

import backup_manager
import catalogue
import file_owner
import history
import plugins
import vault_sync

PROBLEMS = (OSError, RuntimeError, ValueError, KeyError, SystemExit, subprocess.SubprocessError)


def modules(installed) -> list:
    """The services whose password melSanKel can change, in the order of `mlsk people`."""
    return sorted((module for module in plugins.load('services') if hasattr(module, 'change_password') and module.ID in installed), key=lambda module: module.FOR_IT[0])


def change(root, module) -> None:
    mark = vault_sync.new_password(root, module.ID)
    new = catalogue.password()
    with backup_manager.operation_lock():  # not in the middle of a backup
        module.change_password(new)
        mark.touch(mode=0o600)
        file_owner.as_folder(mark, mark)
    history.add('service.password', root=root, name=module.LABEL)


def with_settings(slug, values, ready=lambda: None) -> None:
    """New values in `.env` and a container that has them. `ready` raises an error when the service does not take them: then the old ones come back."""
    import cli.base as base
    before = catalogue.read_env(base.ROOT / slug / '.env')

    def put(wanted):
        base.env_update(slug, wanted)
        base.compose(slug, 'up', '-d', '--wait', '--wait-timeout', '180', '--pull', 'never')
    try:
        put(values)
        ready()
    except BaseException:
        put({name: before.get(name, '') for name in values})
        raise
