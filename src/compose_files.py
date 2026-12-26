"""One explicit Compose file sequence for CLI, inventory and restored overrides."""
from pathlib import Path


SOURCE_OVERRIDES=('compose.override.yaml','compose.override.yml','compose.restore.yaml')


def files(folder, *, include_managed=False):
    folder=Path(folder)
    result=[folder/'compose.yaml']
    optional=SOURCE_OVERRIDES
    if include_managed:
        optional+=('compose.melsankel.yaml',)
    for name in optional:
        path=folder/name
        if path.exists():
            if path.is_symlink():raise RuntimeError('Compose override must not be a symbolic link')
            result.append(path)
    return result


def arguments(folder, *, include_managed=False):
    folder=Path(folder)
    result=['--project-directory',str(folder),'--env-file',str(folder/'.env')]
    for path in files(folder,include_managed=include_managed):result.extend(['-f',str(path)])
    return result
