"""`bash install.sh --plan`: what the installation would do with these answers. Nothing is changed.

Reads the answers and secrets files (if given), the saved configuration (if there is one) and the
folder of applications (`--apps`). Prints the settings, the ten steps and the applications.
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import answers
import access
import channels
import plugins
from terminal_format import columns, error as show_error, grid, heading, output as print, table

STEP_TEXT = (
    "memory, ports and Docker, nothing is changed",
    "Docker, the packages and the images",
    "Pi-hole and Nginx Proxy Manager",
    "the server always has the same address",
    "it leads to this server, with one certificate for all services",
    "all other services",
    "your logins, and where messages go",
    "only what you choose",
    "where the copies go, and your recovery key",
    "a test of everything",
)

# What a value of the answers means.
WORDS = {'ntfy': 'ntfy', 'telegram': 'Telegram', 'both': 'ntfy and Telegram', 'verified': 'Verified versions', 'latest': 'Latest versions',
         'production': "Let's Encrypt", 'staging': "a test certificate, browsers do not trust it (staging)", 'system': 'the system disk', 'external': 'an external disk',
         **{way.ID: way.LABEL for way in plugins.load('access_ways')}, access.NONE: 'not now'}



def _needed(channel, outside=None):
    """What the installation cannot do alone. Telegram only when it is chosen, or when that is still asked."""
    connect = [n.MANUAL_STEP for n in channels.chosen(channel) if hasattr(n, "MANUAL_STEP")] if channel else ["Telegram, if you choose it"]
    ways = [way.MANUAL_STEP for way in access.chosen({"access": {"outside": outside}})] if outside else ["access from outside, if you choose it"]
    return ("the token of your domain", "your account in Vaultwarden", *connect, *ways, "saving the recovery key")


def _installed(channel):
    """True when every step is finished with the settings that are saved now: the installation would run nothing again."""
    import install_status
    import phase_state
    try:
        return all(state == 'DONE' for _, _, state in install_status.summary(channel, exists=lambda _: False, done=phase_state.is_done))
    except (OSError, ValueError, KeyError, RuntimeError):
        return False


def _settings(given):
    """The settings that would be used: the saved configuration when there is one, otherwise the answers."""
    import setup_config
    path = setup_config.config_path()
    try:
        saved = setup_config.load(path) if path.exists() else None
    except (OSError, ValueError, RuntimeError):
        saved = None
    if saved:
        return {'domain': saved['domain']['name'], 'channel': saved.get('notifications', {}).get('channel', 'ntfy'), 'access': access.saved(saved),
                'images': saved.get('images', {}).get('mode', 'verified'), 'tls': saved.get('tls', {}).get('mode', 'production'),
                'storage': 'external' if saved.get('storage') else 'system'}, path
    return {key: given.get(key) for key in ('domain', 'access', 'channel', 'images', 'tls', 'storage')}, None


def main(argv=None):
    answers_path, secrets_path = os.environ.get(answers.ENV_ANSWERS), os.environ.get(answers.ENV_SECRETS)
    apps_dir = os.environ.get('MLSK_APPS_DIR')
    try:
        given = answers.load_answers(answers_path) if answers_path else {}
        secrets = answers.load_secrets(secrets_path)
        plugins.stop_if_broken()
    except answers.AnswerError as error:
        show_error(str(error))
        return 1
    settings, saved = _settings(given)
    installed = bool(saved) and _installed(settings['channel'])
    heading('PLAN')
    if installed:
        print('  melSanKel is installed on this server already. All ten steps are finished, so nothing would run again.')
    else:
        print('  This is what the installation would do. Nothing is changed now.')
    heading('SETTINGS')
    rows = [('Answers', answers_path or 'none, you are asked everything')] if not saved else [('Saved in', str(saved))]
    if secrets:
        rows.append(('Secrets', ', '.join(sorted(secrets)) + ' (never shown)'))
    rows.append(('', ''))
    for label, key, default in (('Domain', 'domain', None), ('From outside', 'access', None), ('Messages', 'channel', None), ('Services', 'images', None),
                                ('Certificate', 'tls', 'production'), ('Data', 'storage', None)):
        value = settings.get(key) or default
        rows.append((label, WORDS.get(value, str(value)) if value else 'you are asked'))
    disk = given.get('storage_disk')
    if disk and 'external' in (given.get('storage'), settings.get('storage')):
        rows.append(('Disk', disk + (', may be formatted' if given.get('confirm_erase') == disk else ', you are asked before it is formatted')))
    columns(rows)
    if not installed:
        heading('STEPS')
        from install_status import STEP_NAMES
        columns([(f'{number:2}. {name}', text) for number, (name, text) in enumerate(zip(STEP_NAMES, STEP_TEXT), 1)])
    channel = settings.get('channel') or 'both'
    services = [m for m in plugins.load('services') if getattr(m, 'enabled', lambda c, o: True)(channel, (settings.get('access') or '').split(','))]
    heading('SERVICES')
    grid(sorted((m.LABEL for m in services), key=str.casefold), indent='  ')
    if apps_dir:
        import apps_folder
        heading('YOUR APPLICATIONS')
        try:
            apps, problems = apps_folder.discover(apps_dir)
        except apps_folder.FolderError as error:
            show_error(str(error))
            return 1
        domain = settings.get('domain') or 'your domain'
        table([*(('FAILED', problem['app'], problem['reason']) for problem in problems),
               *(('OK', app.path.name, f'https://{app.subdomain or app.slug}.{domain}' if app.service else 'no web page') for app in apps)])
        if not apps and not problems:
            print('  There is no application in this folder.')
    if not installed:
        heading('YOU ARE NEEDED FOR')
        for text in _needed(settings.get('channel'), settings.get('access')):
            print('  ' + text)
    return 0


if __name__ == '__main__':
    sys.exit(main())
