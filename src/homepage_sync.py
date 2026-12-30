"""Homepage: melSanKel keeps `config/services.yaml` up to date and never takes over the file (41).

Principles (41.1): melSanKel is the source of truth for the entries it created, found by their slug in
`.melsankel-generated.json` and not by the name shown. Only missing entries are added; the user's entries,
hand-made changes, comments and unrelated content stay. When the file cannot be read or something is ambiguous,
the file is left alone and the reason is written to `_lab/homepage-sync.json`. No guessing, no Docker socket,
no labels, no secrets (the entries are links and a site monitor on the public address).

The list of services comes from `_lab/apps.json` (the register that Kuma monitors and the proxy hosts use too),
so a later `mlsk app wizard` only adds a register entry and calls `sync`."""
from __future__ import annotations
import datetime
import json
import os
import re
import tempfile
from pathlib import Path

import plugins
import yaml
from app_manifest import DEFAULT_GROUP, PLAIN_ICON

STATE_NAME = '.melsankel-generated.json'
DIAGNOSTICS = '_lab/homepage-sync.json'
_SERVICES = plugins.load('services')
SKIP = {m.ID for m in _SERVICES if not hasattr(m, 'HOMEPAGE')}  # the page itself; AutoKuma has no web interface
GROUPS = ('Network', 'Monitoring', 'Passwords & mail', 'Notifications', 'Files & documents')
# slug: (group, icon from Dashboard Icons or Simple Icons, short description); every core service declares its own in src/services/
PRESENTATION = {m.ID: m.HOMEPAGE[:3] for m in sorted((m for m in _SERVICES if hasattr(m, 'HOMEPAGE')), key=lambda m: m.HOMEPAGE[3])}


class Refused(Exception):
    """The file stays as it is."""


def wanted(apps):
    """Entries for the apps that have a web interface, in the order of the groups above."""
    found = []
    for app in apps:
        if not app.get('url') or app['slug'] in SKIP:
            continue
        if not app.get('always', False):
            # Saved user apps must not appear before deployment.
            if app.get('deployment') != 'deployed':
                continue
            if not app.get('integrations', {}).get('homepage', False):
                continue
        group, icon, description = PRESENTATION.get(app['slug'], (app.get('group') or DEFAULT_GROUP, app.get('icon') or PLAIN_ICON,
                                                                       app.get('description') or ''))
        found.append({'slug': app['slug'], 'name': app['name'], 'group': group,
                      'fields': {'href': app['url'], 'icon': icon, 'description': description, 'siteMonitor': app['url']}})
    groups = {name: index for index, name in enumerate(GROUPS)}
    known = list(PRESENTATION)
    return sorted(found, key=lambda item: (groups.get(item['group'], len(groups)), known.index(item['slug']) if item['slug'] in known else len(known)))


def _names(items):
    """Every service name in a (possibly nested) services.yaml structure."""
    result = []
    for group in items:
        for name, content in group.items():
            if isinstance(content, list):
                result.extend(_names_in_group(content))
    return result


def _names_in_group(content):
    result = []
    for item in content:
        if not isinstance(item, dict) or len(item) != 1:
            raise Refused('an entry in services.yaml does not have the usual form')
        (name, value), = item.items()
        if isinstance(value, list):
            result.extend(_names_in_group(value))
        else:
            result.append(str(name))
    return result


def _check_shape(document):
    if not isinstance(document, list):
        raise Refused('services.yaml is not a list of groups')
    for group in document:
        if not isinstance(group, dict) or len(group) != 1 or not isinstance(next(iter(group.values())), (list, type(None))):
            raise Refused('a group in services.yaml does not have the usual form')


def _scalar(value):
    text = str(value)
    return text if re.fullmatch(r'[A-Za-z][A-Za-z0-9 _.-]*', text) else json.dumps(text, ensure_ascii=False)


def _entry_lines(entry, indent):
    lines = [f'{indent}- {_scalar(entry["name"])}:']
    for key, value in entry['fields'].items():
        if value != '':
            lines.append(f'{indent}    {key}: {json.dumps(value, ensure_ascii=False)}')
    return lines


def _group_span(lines, group):
    """(index of the header line, index after the last line of the group) in the text, or None."""
    header = re.compile(r'^-\s+([\'"]?)' + re.escape(group) + r'\1\s*:\s*(#.*)?$')
    found = [index for index, line in enumerate(lines) if header.match(line)]
    if len(found) != 1:
        raise Refused('the group "' + group + '" is written in a form that melSanKel does not edit')
    start = found[0]
    end = len(lines)
    for index in range(start + 1, len(lines)):
        if re.match(r'^-\s', lines[index]):
            end = index
            break
    while end > start + 1 and (not lines[end - 1].strip() or lines[end - 1].lstrip().startswith('#')):
        end -= 1  # blank lines and comments between the groups stay where they are
    return start, end


def _insert(text, additions):
    """The new text: missing entries added to their groups, new groups at the end. Nothing else changes."""
    lines = text.splitlines()
    existing = {}
    for group in yaml.safe_load(text) or []:
        existing[next(iter(group))] = True
    # group by group, so that two missing entries of one group stay together
    order = []
    for entry in additions:
        if entry['group'] not in order:
            order.append(entry['group'])
    appended = []
    for group in order:
        entries = [entry for entry in additions if entry['group'] == group]
        if group in existing:
            start, end = _group_span(lines, group)
            indent = '    '
            for line in lines[start + 1:end]:
                found = re.match(r'^(\s+)-\s', line)
                if found:
                    indent = found.group(1)
                    break
            block = [line for entry in entries for line in _entry_lines(entry, indent)]
            lines[end:end] = block
        else:
            appended.append(f'- {_scalar(group)}:')
            for entry in entries:
                appended.extend(_entry_lines(entry, '    '))
    if appended:
        lines.extend(appended)
    return '\n'.join(lines) + '\n'


def _expected(document, additions):
    """What the parsed file must look like after the change (the safety check of the text edit)."""
    result = [{name: list(content or [])} for group in document for name, content in group.items()]
    for entry in additions:
        target = next((group for group in result if entry['group'] in group), None)
        if target is None:
            target = {entry['group']: []}
            result.append(target)
        target[entry['group']].append({entry['name']: _clean(entry['fields'])})
    return result


def _clean(fields):
    return {key: value for key, value in fields.items() if value != ''}


def _atomic(path, text, like=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.' + path.name + '-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        existing = like is not None and like.exists()
        status = (like if existing else path.parent).stat()
        os.chmod(temporary, status.st_mode & 0o777 if existing else 0o640)
        if os.geteuid() == 0:
            os.chown(temporary, status.st_uid, status.st_gid)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def _diagnose(root, status, reason='', added=()):
    path = Path(root) / DIAGNOSTICS
    try:
        _atomic(path, json.dumps({'time': datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='seconds'),
                                  'status': status, 'reason': reason, 'added': list(added)}, indent=2) + '\n')
    except OSError:
        pass


def sync(root, devices=()):
    """Add the missing entries. Returns (status, reason, added slugs); status is created, updated, unchanged or refused.
    `devices`: entries like those of the register, for what is no application (devices.homepage_entries)."""
    root = Path(root)
    config = root / 'homepage/config'
    services = config / 'services.yaml'
    state_path = config / STATE_NAME
    try:
        apps = json.loads((root / '_lab/apps.json').read_text())
        text = services.read_text(encoding='utf-8') if services.exists() else ''
        try:
            document = yaml.safe_load(text) if text.strip() else []
        except yaml.YAMLError:
            raise Refused('services.yaml is not valid YAML') from None
        document = document or []
        _check_shape(document)
        try:
            state = json.loads(state_path.read_text()) if state_path.exists() else {'version': 1, 'entries': {}}
            if not isinstance(state.get('entries'), dict):
                raise ValueError
        except ValueError:
            raise Refused(STATE_NAME + ' cannot be read') from None
        present = _names(document)
        missing = []
        for entry in wanted([*apps, *devices]):
            if entry['slug'] in state['entries']:
                continue  # made by melSanKel before; if the user removed or changed it, that stays
            if entry['name'] in present:
                raise Refused('"' + entry['name'] + '" is already in services.yaml and was not made by melSanKel')
            missing.append(entry)
        if not missing:
            _diagnose(root, 'unchanged')
            return 'unchanged', '', []
        new_text = _insert(text, missing) if text.strip() else _insert('', missing)
        try:
            produced = yaml.safe_load(new_text)
        except yaml.YAMLError:
            raise Refused('the new entries could not be added safely') from None
        expected = _expected(document, missing)
        if _normalize(produced) != _normalize(expected):
            raise Refused('the new entries could not be added safely')
        _atomic(services, new_text, like=services)
        for entry in missing:
            state['entries'][entry['slug']] = {'name': entry['name'], 'group': entry['group'], 'fields': _clean(entry['fields'])}
        _atomic(state_path, json.dumps(state, indent=2, ensure_ascii=False) + '\n', like=state_path)
        status = 'updated' if text.strip() else 'created'
        _diagnose(root, status, added=[entry['slug'] for entry in missing])
        return status, '', [entry['slug'] for entry in missing]
    except Refused as reason:
        _diagnose(root, 'refused', str(reason))
        return 'refused', str(reason), []
    except (OSError, ValueError, KeyError) as error:
        reason = 'the register of services or the folder cannot be read (' + type(error).__name__ + ')'
        _diagnose(root, 'refused', reason)
        return 'refused', reason, []


def _without(document, name, fields):
    """The document without the one entry that melSanKel made, or None when it is not exactly that entry."""
    result, found = [], 0
    for group in document:
        (title, content), = group.items()
        kept = []
        for item in content or []:
            (entry, value), = item.items() if isinstance(item, dict) and len(item) == 1 else ((None, None),)
            if entry == name and value == fields:
                found += 1
                continue
            kept.append(item)
        result.append({title: kept})
    return result if found == 1 else None


def remove(root, slug):
    """Take away the entry that melSanKel made for an application. Returns removed, kept, absent or refused.

    An entry the person changed, moved or made by hand stays; so does a file that cannot be edited safely."""
    root = Path(root)
    config = root / 'homepage/config'
    services = config / 'services.yaml'
    state_path = config / STATE_NAME
    try:
        if not state_path.exists():
            return 'absent'
        state = json.loads(state_path.read_text())
        recorded = state.get('entries', {}).get(slug) if isinstance(state.get('entries'), dict) else None
        if recorded is None:
            return 'absent'
        if not services.exists():
            state['entries'].pop(slug)
            _atomic(state_path, json.dumps(state, indent=2, ensure_ascii=False) + '\n', like=state_path)
            return 'absent'
        text = services.read_text(encoding='utf-8')
        try:
            document = yaml.safe_load(text) if text.strip() else []
        except yaml.YAMLError:
            raise Refused('services.yaml is not valid YAML') from None
        document = document or []
        _check_shape(document)
        expected = _without(document, recorded['name'], _clean(recorded['fields']))
        if expected is None:
            return 'kept'
        lines = text.splitlines()
        header = re.compile(r'^(\s+)-\s+(' + re.escape(_scalar(recorded['name'])) + r'|\'' + re.escape(recorded['name']) + r'\'|"' + re.escape(recorded['name']) + r'"):\s*$')
        starts = [index for index, line in enumerate(lines) if header.match(line)]
        if len(starts) != 1:
            return 'kept'
        start = starts[0]
        indent = len(header.match(lines[start]).group(1))
        end = start + 1
        while end < len(lines) and (not lines[end].strip() or len(lines[end]) - len(lines[end].lstrip()) > indent):
            if not lines[end].strip():
                break
            end += 1
        expected = [{k: list(v or []) for k, v in group.items()} for group in expected]
        # The last entry of a group leaves an empty group behind: that group goes too (an empty one shows nothing useful).
        emptied = [title for before, after in zip(document, expected) for title in before
                   if (before[title] or []) and not after[title]]
        first = start
        if len(emptied) == 1 and start > 0 and re.match(r'^-\s+.+:\s*$', lines[start - 1]) \
                and (end >= len(lines) or re.match(r'^-\s', lines[end])):
            first = start - 1
            expected = [group for group in expected if emptied[0] not in group]
        new_text = '\n'.join(lines[:first] + lines[end:]) + '\n'
        try:
            produced = yaml.safe_load(new_text) or []
        except yaml.YAMLError:
            return 'kept'
        produced = [{k: list(v or []) for k, v in group.items()} for group in produced]
        if _normalize(produced) != _normalize(expected):
            return 'kept'
        _atomic(services, new_text, like=services)
        state['entries'].pop(slug)
        _atomic(state_path, json.dumps(state, indent=2, ensure_ascii=False) + '\n', like=state_path)
        _diagnose(root, 'updated', added=[])
        return 'removed'
    except Refused:
        return 'refused'
    except (OSError, ValueError, KeyError, TypeError):
        return 'refused'


def _normalize(document):
    return json.loads(json.dumps(document, sort_keys=False))


def link_lines(name, icon, address):
    """One page that belongs to the server but is no service, as it stands in bookmarks.yaml."""
    return f'    - {name}:\n        - icon: {icon}\n          href: {address}\n'


def set_link(root, link, there=True):
    """A way of access that was added or turned off later: its page follows. Only our own lines are touched; a list that somebody arranged
    in another way stays as it is. Returns whether something changed."""
    path = Path(root) / 'homepage/config/bookmarks.yaml'
    try:
        text = path.read_text(encoding='utf-8')
    except OSError:
        return False
    lines, first = link_lines(*link), '- Links:\n'
    if there == (lines in text) or not text.startswith(first) or there and f'- {link[0]}:' in text:
        return False
    changed = first + lines + text[len(first):] if there else text.replace(lines, '', 1)
    _atomic(path, changed, like=path)
    return True
