"""Prepared answers: `answers.yaml` and `secrets.yaml` replace the typing of a test run.

Every question of the installer has a key (`ask(..., key=)`, `choice` menus). A key that is in the
answers file is used without asking; a key that is missing is asked as before, so a partial file is
valid. Secrets (tokens, passwords) are never read from the main file: they come from `secrets.yaml`
or from the environment (`MLSK_SECRET_<KEY>`), and they are never printed or saved.

The files are read with a small reader of the YAML subset used here (one `key: value` per line,
comments, quoted text, `[a, b]` lists), because PyYAML is installed only after the first questions.

The path of the files travels between the processes of an installation in the environment:
MLSK_ANSWERS, MLSK_SECRETS and MLSK_SAVE_ANSWERS (set by `bash install.sh --answers/--secrets/--save-answers`).
"""
import os
import re
import stat
import sys
import tempfile
from pathlib import Path

VERSION = 1
ENV_ANSWERS = 'MLSK_ANSWERS'
ENV_SECRETS = 'MLSK_SECRETS'
ENV_SAVE = 'MLSK_SAVE_ANSWERS'
ENV_SECRET_PREFIX = 'MLSK_SECRET_'
EMAIL_RE = re.compile(r'^[^\s@]+@[^\s@]+\.[^\s@]+$')
IPV4_RE = re.compile(r'^(?:\d{1,3}\.){3}\d{1,3}$')
TIME_RE = re.compile(r'^([01]\d|2[0-3]):[0-5]\d$')


class AnswerError(RuntimeError):
    """An answer or a secret that cannot be used. The text names the key and what is wrong."""


# --- The questions that can be answered ---------------------------------------------------------

class Spec:
    def __init__(self, kind='text', values=None, secret=False, check=None, doc=''):
        self.kind, self.values, self.secret, self.check, self.doc = kind, values, secret, check, doc


def _plugin_ids(kind):
    import plugins
    return tuple(m.ID for m in plugins.load(kind))


def _ipv4(value):
    if not IPV4_RE.fullmatch(value) or any(int(part) > 255 for part in value.split('.')):
        return 'an IPv4 address such as 192.168.1.10 is expected.'


def _email(value):
    if not EMAIL_RE.fullmatch(value):
        return 'an address such as name@example.org is expected.'


def _time(value):
    if not TIME_RE.fullmatch(value):
        return 'a time such as 03:30 is expected.'


def _device(value):
    if not value.startswith('/dev/') and not re.fullmatch(r'[0-9a-fA-F-]{8,}', value):
        return 'a path such as /dev/disk/by-id/... or a UUID is expected.'


def _extras(value):
    import extras
    known = [module.ID for module in extras.offered()]
    names = extras.listed(value)
    if not set(names) <= set(known) or len(names) != len(set(names)):
        return 'none, or ' + ', '.join(known) + ' with commas between them is expected.'


def _urbackup_place(value):
    import plugins
    return plugins.get('services', 'urbackup').read_place(value)[1]


def _paperless_languages(value):
    import ocr_languages
    return ocr_languages.read(value)[1]


SPECS = {
    'storage': Spec('enum', ('system', 'external'), doc='Where Docker data lives'),
    'storage_disk': Spec('text', check=_device, doc='The external disk: /dev/disk/by-id/... or UUID'),
    'confirm_erase': Spec('text', check=_device, doc='The /dev/disk/by-id/... of the disk that may be formatted'),
    'interface': Spec(doc='Network interface, when it cannot be detected'),
    'host_ip': Spec(check=_ipv4, doc='Server IPv4, when it cannot be detected'),
    'gateway': Spec(check=_ipv4, doc='Default gateway IPv4, when it cannot be detected'),
    'provider': Spec('enum', 'providers', doc='Domain provider'),
    'domain': Spec(doc='Domain name of the provider'),
    'domain_in_use': Spec('enum', ('no', 'yes'), doc='With an own domain: whether it is used for a website or mail already'),
    'access': Spec('enum', 'access_ways+none', doc='Access from outside your network'),
    'extras': Spec(check=_extras, doc='Extra services with commas between them, or none'),
    'urbackup_place': Spec(check=_urbackup_place, doc='Where the backups of the computers go: server, or the folder of a disk such as /mnt/backup'),
    'paperless_languages': Spec(check=_paperless_languages, doc='Languages of the documents in Paperless with commas between them, names or codes'),
    'stable_ip': Spec('enum', ('router', 'installer'), doc='Who keeps the server address'),
    'static_ip': Spec(check=_ipv4, doc='The address melSanKel sets, with stable_ip: installer (default: the current one)'),
    'channel': Spec('enum', 'notifiers+both', doc='Notification channel'),
    'images': Spec('enum', ('verified', 'latest'), doc='Which image versions'),
    'start': Spec('enum', ('yes', 'no'), doc='Start the installation after the settings (no = pause)'),
    'accept_low_space': Spec('enum', ('yes',), doc='Continue when free space is below the recommended size'),
    'tls': Spec('enum', ('production', 'staging'), doc='Let\'s Encrypt: production or staging (test certificate)'),
    'letsencrypt_email': Spec(check=_email, doc='Address for Let\'s Encrypt when it rejects the default'),
    'backup_local_folder': Spec(doc='Folder of the local backups'),
    'backup_time': Spec(check=_time, doc='Backup time HH:MM'),
    'backup_schedule': Spec(doc='systemd calendar expression'),
    'samba_share': Spec(doc='Samba share //host/share'),
    'samba_user': Spec(doc='Samba user name; with a Windows domain: DOMAIN\\user'),
    # Secrets: only in secrets.yaml or in the environment.
    'domain_token': Spec(secret=True, doc='Token of the domain provider'),
    'tunnel_token': Spec(secret=True, doc='Second Cloudflare token, for the access from outside'),
    'telegram_token': Spec(secret=True, doc='Token of the Telegram bot'),
    'samba_password': Spec(secret=True, doc='Samba password'),
}
# A family of keys: backup_retain_<target>, backup_limit_<target> (numbers).
FAMILIES = {'backup_retain_': Spec('int', doc='Copies to keep on a destination'),
            'backup_limit_': Spec('int', doc='Maximum space of a destination in GiB, 0 means no limit')}


def spec_for(key):
    if key in SPECS:
        return SPECS[key]
    for prefix, spec in FAMILIES.items():
        if key.startswith(prefix) and len(key) > len(prefix):
            return spec
    return None


def _allowed(spec):
    if spec.kind != 'enum':
        return None
    if spec.values == 'providers':
        return _plugin_ids('providers')
    if spec.values == 'access_ways+none':
        return _plugin_ids('access_ways') + ('none',)
    if spec.values == 'notifiers+both':
        return _plugin_ids('notifiers') + ('both',)
    return spec.values


def validate_value(key, value, spec=None):
    """None when the value fits the question, otherwise what is wrong."""
    spec = spec or spec_for(key)
    if spec.kind == 'int':
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            return 'a whole number is expected.'
        return None
    if not isinstance(value, str) or not value.strip() or '\n' in value or '\r' in value:
        return 'a text without line breaks is expected.'
    allowed = _allowed(spec)
    if allowed is not None and value not in allowed:
        return 'one of ' + ', '.join(allowed) + ' is expected.'
    return spec.check(value) if spec.check else None


# --- A small reader for the YAML subset ---------------------------------------------------------

def _strip_comment(line):
    quote = ''
    for index, char in enumerate(line):
        if quote:
            if char == '\\' and quote == '"':
                continue
            if char == quote:
                quote = ''
        elif char in '"\'':
            quote = char
        elif char == '#' and (index == 0 or line[index - 1] in ' \t'):
            return line[:index]
    return line


def _scalar(text, where):
    text = text.strip()
    if not text or text in ('~', 'null'):
        return None
    if text[0] in '"\'':
        quote = text[0]
        if len(text) < 2 or text[-1] != quote:
            raise AnswerError(f'{where}: the quoted text is not closed.')
        inner = text[1:-1]
        if quote == '"':
            return re.sub(r'\\(["\\])', r'\1', inner)
        return inner.replace("''", "'")
    if text[0] in '&*!|>{%@`':
        raise AnswerError(f'{where}: this YAML form is not supported here (use plain key: value lines).')
    if text in ('true', 'false'):
        return text == 'true'
    if re.fullmatch(r'-?\d+', text):
        return int(text)
    return text


def _split_list(text, where):
    items, current, quote = [], '', ''
    for char in text:
        if quote:
            current += char
            if char == quote:
                quote = ''
        elif char in '"\'':
            quote = char
            current += char
        elif char == ',':
            items.append(current)
            current = ''
        else:
            current += char
    if quote:
        raise AnswerError(f'{where}: the quoted text is not closed.')
    if current.strip() or items:
        items.append(current)
    return [_scalar(item, where) for item in items]


def parse_yaml(text, name='file'):
    """The subset: `key: value`, comments, quoted text, `[a, b]` and `- item` lists. Anything else is an error."""
    data = {}
    lines = text.splitlines()
    last_list = None
    for number, raw in enumerate(lines, 1):
        where = f'{name} line {number}'
        if '\t' in raw[:len(raw) - len(raw.lstrip())]:
            raise AnswerError(f'{where}: use spaces, not tabs.')
        line = _strip_comment(raw).rstrip()
        if not line.strip():
            continue
        if line.lstrip().startswith('- '):
            if last_list is None:
                raise AnswerError(f'{where}: a list item without a key.')
            last_list.append(_scalar(line.lstrip()[2:], where))
            continue
        if line[0] in ' \t':
            raise AnswerError(f'{where}: nested values are not supported here; write one key: value per line.')
        key, sep, value = line.partition(':')
        key = key.strip()
        if not sep or not re.fullmatch(r'[A-Za-z0-9_.-]+', key):
            raise AnswerError(f'{where}: a line of the form key: value is expected.')
        if key in data:
            raise AnswerError(f'{where}: the key {key} appears twice.')
        value = value.strip()
        last_list = None
        if value.startswith('['):
            if not value.endswith(']'):
                raise AnswerError(f'{where}: the list is not closed on the same line.')
            data[key] = _split_list(value[1:-1], where)
        elif value == '':
            data[key] = last_list = []
        else:
            data[key] = _scalar(value, where)
    for key, value in list(data.items()):
        if value == []:
            data[key] = None
    return data


def format_yaml_value(value):
    if isinstance(value, bool):
        return 'true' if value else 'false'
    if isinstance(value, int):
        return str(value)
    text = str(value)
    if re.fullmatch(r'[A-Za-z0-9_./@+:-]+', text) and text not in ('true', 'false', 'null', '~') and not re.fullmatch(r'-?\d+', text):
        return text
    return '"' + text.replace('\\', '\\\\').replace('"', '\\"') + '"'


# --- Files --------------------------------------------------------------------------------------

def _read_private(path, what):
    """The text of a file that only its owner can read (secrets)."""
    path = Path(path)
    try:
        info = path.lstat()
    except OSError as exc:
        raise AnswerError(f'{what} {path}: {exc.strerror or exc}.') from None
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        raise AnswerError(f'{what} {path}: it must be a regular file, not a link.')
    if info.st_uid != os.getuid():
        raise AnswerError(f'{what} {path}: it must belong to you.')
    if info.st_mode & 0o077:
        raise AnswerError(f'{what} {path}: other users can read it. Run: chmod 600 {path}')
    return path.read_text(encoding='utf-8')


def _read_plain(path, what):
    path = Path(path)
    try:
        if not path.is_file():
            raise AnswerError(f'{what} {path}: the file does not exist.')
        return path.read_text(encoding='utf-8')
    except (OSError, UnicodeDecodeError) as exc:
        raise AnswerError(f'{what} {path}: {exc}.') from None


def load_answers(path):
    """The answers of a file, checked: version, unknown keys, values, and no secret inside."""
    name = Path(path).name
    data = parse_yaml(_read_plain(path, 'Answers file'), name)
    version = data.pop('version', None)
    if version != VERSION:
        raise AnswerError(f'{name}: version: {VERSION} is expected on its own line (found {version!r}).')
    for key, value in data.items():
        spec = spec_for(key)
        if spec is None:
            raise AnswerError(f'{name}: {key}: there is no such setting. The settings are: ' + ', '.join(sorted(SPECS)) + '.')
        if spec.secret:
            raise AnswerError(f'{name}: {key}: a secret does not belong in the answers file. '
                              f'Put it in secrets.yaml or in {ENV_SECRET_PREFIX}{key.upper()}.')
        reason = validate_value(key, value, spec)
        if reason:
            raise AnswerError(f'{name}: {key}: {reason}')
    return data


def load_secrets(path=None, environ=None):
    """Secrets from the private file and from the environment (the environment wins)."""
    environ = os.environ if environ is None else environ
    found = {}
    if path:
        name = Path(path).name
        data = parse_yaml(_read_private(path, 'Secrets file'), name)
        data.pop('version', None)
        for key, value in data.items():
            spec = spec_for(key)
            if spec is None or not spec.secret:
                raise AnswerError(f'{name}: {key}: this is not a secret. The secrets are: '
                                  + ', '.join(sorted(k for k, s in SPECS.items() if s.secret)) + '.')
            reason = validate_value(key, value, spec)
            if reason:
                raise AnswerError(f'{name}: {key}: {reason}')
            found[key] = value
    for key, spec in SPECS.items():
        if spec.secret and environ.get(ENV_SECRET_PREFIX + key.upper()):
            found[key] = environ[ENV_SECRET_PREFIX + key.upper()]
    return found


class Store:
    """The answers and secrets of this process. A key is handed out once, so a rejected answer
    never makes a loop: the second time the person is asked."""

    def __init__(self, answers=None, secrets=None):
        self.answers = dict(answers or {})
        self.secrets = dict(secrets or {})
        self.handed = set()

    def lookup(self, key, secret=False):
        source = self.secrets if secret else self.answers
        if key not in source or key in self.handed:
            return None
        self.handed.add(key)
        return source[key]

    def has(self, key):
        return key in self.answers or key in self.secrets


_STORE = None
_LOADED = False


def reset():
    """For tests: forget what was loaded from the environment."""
    global _STORE, _LOADED
    _STORE, _LOADED = None, False


def install(store):
    """For tests and for `--check`: use this store."""
    global _STORE, _LOADED
    _STORE, _LOADED = store, True


def store():
    """The store of this process, read once from the environment; None when no files were given."""
    global _STORE, _LOADED
    if not _LOADED:
        _LOADED = True
        answers_path, secrets_path = os.environ.get(ENV_ANSWERS), os.environ.get(ENV_SECRETS)
        secrets = load_secrets(secrets_path)
        if answers_path or secrets_path or secrets:
            _STORE = Store(load_answers(answers_path) if answers_path else {}, secrets)
    return _STORE


def lookup(key, secret=False):
    """The prepared answer of a question or None. A value that does not fit raises AnswerError."""
    current = store()
    if current is None:
        return None
    value = current.lookup(key, secret)
    if value is None:
        return None
    reason = validate_value(key, value) if spec_for(key) else None
    if reason:
        raise AnswerError(f'{key}: {reason}')
    return value


def has(key):
    current = store()
    return bool(current and current.has(key))


def pick(key, values):
    """The prepared choice of a menu as a 1-based number string, or None. `values` are the answers in menu order."""
    value = lookup(key)
    if value is None:
        return None
    if value not in values:
        raise AnswerError(f'{key}: one of ' + ', '.join(values) + f' is expected (found {value}).')
    return str(list(values).index(value) + 1)


# --- What was used (`--save-answers`) -----------------------------------------------------------

def record(key, value):
    """Remember a non-secret answer, typed or prepared, in the file of --save-answers (all processes add to it)."""
    path = os.environ.get(ENV_SAVE)
    spec = spec_for(key)
    if not path or spec is None or spec.secret:
        return
    target = Path(path)
    data = {}
    if target.exists():
        try:
            data = parse_yaml(target.read_text(encoding='utf-8'), target.name)
        except AnswerError:
            data = {}
    data.pop('version', None)
    data[key] = int(value) if spec.kind == 'int' and str(value).isdigit() else value
    text = ('# Answers used by melSanKel. Secrets are never saved here.\n'
            f'version: {VERSION}\n'
            + ''.join(f'{k}: {format_yaml_value(v)}\n' for k, v in data.items()))
    fd, temp = tempfile.mkstemp(prefix='.' + target.name + '-', dir=str(target.parent or '.'))
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as handle:
            handle.write(text)
        os.chmod(temp, 0o600)
        os.replace(temp, target)
    except OSError:
        try:
            os.unlink(temp)
        except OSError:
            pass
        raise


# --- `bash install.sh --check` and `--plan` -----------------------------------------------------

# The questions of the first setup that are always asked, in the order they are asked. Others are asked only
# when needed: interface, host_ip, gateway (not detected), storage_disk (external disk).
# domain_in_use is asked only for a domain of your own.
SETUP_KEYS = {'storage': 'where Docker keeps its data', 'provider': 'which service holds your domain name', 'domain': 'your domain',
              'access': 'how you reach your services from outside', 'stable_ip': 'how the server keeps its address',
              'channel': 'where your messages go', 'images': 'which versions of the services', 'start': 'whether the installation starts at once'}


def check(answers_path, secrets_path):
    """Read and validate both files without changing anything. Returns 0 when they are usable."""
    from terminal_format import blank_line, columns, error, heading, status
    from terminal_format import output as print
    try:
        answers = load_answers(answers_path) if answers_path else {}
        secrets = load_secrets(secrets_path)
    except AnswerError as exc:
        error(str(exc))
        return 1
    heading('PREPARED ANSWERS')
    columns([('Answers', f'{len(answers)}, from {answers_path}' if answers_path else 'none, no file was given'),
             ('Secrets', ', '.join(sorted(secrets)) + ' (never shown)' if secrets else 'none')])
    blank_line()
    missing = [key for key in SETUP_KEYS if key not in answers]
    if missing:
        print('  You will still be asked:')
        columns([(key, SETUP_KEYS[key]) for key in missing], indent='    ')
    else:
        status('', 'Every question of the setup is answered', 'success')
    if 'storage_disk' in answers and 'confirm_erase' not in answers:
        blank_line()
        print('  If that disk must be formatted, you are asked first (confirm_erase).')
    return 0


def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(description='Check the answers and secrets files.')
    parser.add_argument('command', choices=('check',))
    parser.add_argument('--answers')
    parser.add_argument('--secrets')
    args = parser.parse_args(argv)
    return check(args.answers, args.secrets)


if __name__ == '__main__':
    sys.exit(main())
