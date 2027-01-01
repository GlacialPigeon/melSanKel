"""Everything that the two histories can say (src/history.py): the name of an event, which history it belongs to, and its sentence.

The names stay as they are: another program, for example a web page, may choose its own words by them (docs/history.md). A new event is one
line here and one call of `history.add` where it happens."""
from __future__ import annotations

from typing import NamedTuple

PEOPLE, CHANGES = 'people', 'changes'
LEVEL_TEXT = {'none': 'no access', 'view': 'only look', 'edit': 'look and change', 'manage': 'look, change and share'}


class Event(NamedTuple):
    journal: str
    subject: str     # person, group, service, app, computer, device, server or setting
    text: object     # with the fields of the entry in braces, or a function that gets them


def _all(values) -> str:
    return ', '.join(values)


def _group(what, data) -> str:
    rights = _all(f'{area} ({LEVEL_TEXT[level]})' for area, level in data['rights'].items())
    return what + (': ' + rights if rights else '')


def _updated(data) -> str:
    what = data['name'] + (f" ({data['part']})" if data.get('part') else '')
    if data['to'] and data['to'] != data['before']:
        return f"{what} was updated to {data['to']}"
    return f'{what} was updated' + (f", the version is still {data['to']}" if data['to'] else '')


EVENTS = {
    # --- people: the sentence follows the name of the person or the group
    'person.added': Event(PEOPLE, 'person', lambda d: 'added to the list: ' + _all([*d['roles'], *d['groups']])),
    'person.removed': Event(PEOPLE, 'person', 'taken off the list'),
    'person.name': Event(PEOPLE, 'person', 'new name, before it was {before}'),
    'person.email': Event(PEOPLE, 'person', 'new email address'),
    'person.roles': Event(PEOPLE, 'person', lambda d: 'new roles: ' + _all(d['roles'])),
    'person.groups': Event(PEOPLE, 'person', lambda d: 'new groups: ' + (_all(d['groups']) or 'none')),
    'person.manages': Event(PEOPLE, 'person', lambda d: 'manages ' + (_all(d['services']) or 'no service any more')),
    'group.added': Event(PEOPLE, 'group', lambda d: _group('group added', d)),
    'group.rights': Event(PEOPLE, 'group', lambda d: _group('group changed', d)),
    'group.renamed': Event(PEOPLE, 'group', 'new name of the group, before it was {before}'),
    'group.removed': Event(PEOPLE, 'group', 'group removed'),
    'account.made': Event(PEOPLE, 'person', lambda d: 'account made in ' + _all(d['services'])),
    'account.changed': Event(PEOPLE, 'person', lambda d: 'account changed in ' + _all(d['services'])),
    'account.failed': Event(PEOPLE, 'person', lambda d: 'account not ready in ' + _all(d['services'])),
    'account.invited': Event(PEOPLE, 'person', 'invited to Vaultwarden again'),
    'account.confirmed': Event(PEOPLE, 'person', 'confirmed in Vaultwarden'),
    'account.closed': Event(PEOPLE, 'person', 'lost access everywhere'),
    'account.not_closed': Event(PEOPLE, 'person', lambda d: 'still has access to ' + _all(d['services'])),
    'account.back': Event(PEOPLE, 'person', 'has access again, an older backup was restored'),
    'files.given': Event(PEOPLE, 'person', 'files given to {to}'),
    'files.deleted': Event(PEOPLE, 'person', 'files deleted'),
    # --- changes: whole sentences
    'server.installed': Event(CHANGES, 'server', 'melSanKel was installed'),
    'server.updated': Event(CHANGES, 'server', 'melSanKel was updated to {to}'),
    'server.restored': Event(CHANGES, 'server', 'Everything was restored from {backup}'),
    'service.installed': Event(CHANGES, 'service', '{name} was installed'),
    'service.removed': Event(CHANGES, 'service', lambda d: f"{d['name']} was removed, the {d['holds']} were " + ('deleted' if d['deleted'] else 'kept')),
    'service.updated': Event(CHANGES, 'service', _updated),
    'service.not_updated': Event(CHANGES, 'service', lambda d: f"{d['name']} could not be updated" + (f" to {d['to']}" if d['to'] else '')),
    'service.restored': Event(CHANGES, 'service', '{name} was restored from {backup}'),
    'service.restore_undone': Event(CHANGES, 'service', 'The restore of {name} was undone'),
    'service.password': Event(CHANGES, 'service', '{name} got a new password'),
    'service.started': Event(CHANGES, 'service', '{name} was started'),
    'service.stopped': Event(CHANGES, 'service', '{name} was stopped'),
    'app.added': Event(CHANGES, 'app', '{name} was added'),
    'app.started': Event(CHANGES, 'app', '{name} was put into use'),
    'app.removed': Event(CHANGES, 'app', lambda d: f"{d['name']} was removed, its data were " + ('deleted' if d['deleted'] else 'kept')),
    'device.added': Event(CHANGES, 'device', '{name} was added'),
    'device.removed': Event(CHANGES, 'device', '{name} was removed'),
    'computer.added': Event(CHANGES, 'computer', 'Computer {name} is backed up'),
    'computer.removed': Event(CHANGES, 'computer', lambda d: f"Computer {d['name']} is not backed up any more, its backups were " + ('deleted' if d['deleted'] else 'kept')),
    'backup.destination_added': Event(CHANGES, 'setting', 'Backup destination added: {destination}'),
    'backup.destination_changed': Event(CHANGES, 'setting', 'Backup destination changed: {destination}'),
    'backup.destination_removed': Event(CHANGES, 'setting', 'Backup destination removed: {destination}'),
    'backup.schedule': Event(CHANGES, 'setting', 'Backups are made {schedule}'),
    'backup.copies': Event(CHANGES, 'setting', lambda d: f"{d['destination']} keeps {d['copies']} backup{'' if d['copies'] == 1 else 's'}, {d['limit']}"),
    'backup.key': Event(CHANGES, 'setting', 'The backups have a new recovery key'),
    'setting.changed': Event(CHANGES, 'setting', 'Setting {name}: {to}, before {before}'),
    'access.on': Event(CHANGES, 'setting', 'Access from outside through {way} was set up'),
    'access.off': Event(CHANGES, 'setting', 'Access from outside through {way} was turned off'),
    'certificate.renewed': Event(CHANGES, 'setting', 'The certificate was renewed'),
    'mail.on': Event(CHANGES, 'setting', 'Mail to the people on the list was turned on'),
    'mail.off': Event(CHANGES, 'setting', 'Mail to the people on the list was turned off'),
    'mail.devices_on': Event(CHANGES, 'setting', 'Devices in the network can send mail to this server'),
    'mail.devices_off': Event(CHANGES, 'setting', 'Devices in the network can no longer send mail to this server'),
    'messages.device_added': Event(CHANGES, 'device', '{name} can send messages'),
    'messages.device_removed': Event(CHANGES, 'device', '{name} can no longer send messages'),
    'messages.passwords': Event(CHANGES, 'setting', 'ntfy has new passwords'),
    'telegram.connected': Event(CHANGES, 'setting', 'Telegram was connected'),
    'telegram.token': Event(CHANGES, 'setting', 'The Telegram bot has a new token'),
    'telegram.bot': Event(CHANGES, 'setting', lambda d: 'The Telegram bot was turned ' + ('on' if d['on'] else 'off')),
    'telegram.actions': Event(CHANGES, 'setting', lambda d: 'Actions through the Telegram bot were turned ' + ('on' if d['on'] else 'off')),
    'telegram.danger': Event(CHANGES, 'setting', lambda d: 'Dangerous actions through the Telegram bot were turned ' + ('on' if d['on'] else 'off')),
    'alarm.on': Event(CHANGES, 'setting', 'The alarm from outside was turned on'),
    'alarm.off': Event(CHANGES, 'setting', 'The alarm from outside was turned off'),
    'ssh.on': Event(CHANGES, 'setting', 'SSH accepts only keys from now on'),
    'ssh.back': Event(CHANGES, 'setting', 'SSH went back to its old settings, because nobody confirmed the new ones'),
    'ssh.user_added': Event(CHANGES, 'person', '{name} can sign in with SSH and controls the server'),
    'ssh.key_added': Event(CHANGES, 'person', '{name} has one more key for SSH'),
    'ssh.key_removed': Event(CHANGES, 'person', 'A key of {name} for SSH was removed'),
    'ssh.user_removed': Event(CHANGES, 'person', '{name} can no longer sign in with SSH'),
    'vault.signups_open': Event(CHANGES, 'setting', 'Registration in Vaultwarden was opened for {minutes} minutes'),
    'vault.signups_closed': Event(CHANGES, 'setting', 'Registration in Vaultwarden was closed'),
    'vault.admin_on': Event(CHANGES, 'setting', 'The admin page of Vaultwarden was turned on for {minutes} minutes'),
    'vault.admin_off': Event(CHANGES, 'setting', 'The admin page of Vaultwarden was turned off'),
    'vault.push_on': Event(CHANGES, 'setting', 'Vaultwarden tells phones about changes'),
    'vault.push_off': Event(CHANGES, 'setting', 'Vaultwarden no longer tells phones about changes'),
    'scanner.on': Event(CHANGES, 'setting', 'The folder for scanners was turned on'),
    'scanner.off': Event(CHANGES, 'setting', 'The folder for scanners was turned off'),
}
