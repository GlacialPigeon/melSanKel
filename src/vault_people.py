"""The people of the list in Vaultwarden: the organization, its collections, the invitations and who may see what.

Only an owner of the organization can do this, with the master password (vault_sync.opened). What needs a key goes through the Bitwarden CLI;
the invitation and the rights go to the same address as from the web page, because the CLI cannot do them (dev/experiments/p1_vaultwarden.py)."""
from __future__ import annotations

import json
import ssl
import urllib.error
import urllib.request
from pathlib import Path

import certificates
import plugins
from vault_sync import FOLDER, PREFIX, REPOSITORY, cli

OWNER, MEMBER = 0, 2
INVITED, ACCEPTED, CONFIRMED = 0, 1, 2
COMPANY, IT, SERVER = 'company', 'it', 'server'
RIGHTS = {'view': {'readOnly': True, 'hidePasswords': False, 'manage': False}, 'edit': {'readOnly': False, 'hidePasswords': False, 'manage': False},
          'manage': {'readOnly': False, 'hidePasswords': False, 'manage': True}}


class VaultError(RuntimeError):
    pass


def token_of(home) -> str:
    """The access of the sign-in that the CLI has just made."""
    try:
        data = json.loads((Path(home) / 'data.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        data = {}
    account = data.get('global_account_activeAccountId')
    found = [value for key, value in data.items() if key.endswith('_token_accessToken') and isinstance(value, str) and value.count('.') == 2 and (not account or str(account) in key)]
    if not found:
        raise VaultError('The Bitwarden CLI on this server does not work with this version of melSanKel.')
    return found[0]


class Vault:
    def __init__(self, env, server, opener=urllib.request.urlopen):
        self.env, self.server, self.opener = env, server, opener
        cli(['sync'], env)
        self.token = token_of(env['BITWARDENCLI_APPDATA_DIR'])
        self.email = json.loads(cli(['status'], env).stdout).get('userEmail', '')
        self.organization, self._collections = None, None
        self._services = {}
        self.names = {}  # {the name of a group inside the services: the one of today}

    def call(self, method, path, body=None):
        request = urllib.request.Request(self.server + '/api' + path, data=None if body is None else json.dumps(body).encode(), method=method, headers={
            'Accept': 'application/json', 'Content-Type': 'application/json', 'Authorization': 'Bearer ' + self.token, 'Device-Type': '9', 'Bitwarden-Client-Name': 'web'})
        try:
            with self.opener(request, timeout=60, context=certificates.context()) as answer:
                text = answer.read()
        except urllib.error.HTTPError as error:
            try:
                said = json.loads(error.read())
                said = (said.get('errorModel') or {}).get('message') or said.get('message')
            except (OSError, ValueError, AttributeError):
                said = ''
            raise VaultError(f'Vaultwarden did not accept it: {said or "HTTP " + str(error.code)}'[:300]) from None
        except (OSError, ssl.SSLError):
            raise VaultError('Vaultwarden does not answer') from None
        return json.loads(text) if text.strip() else None

    def organizations(self) -> list[dict]:
        """Those that this account owns."""
        cli(['sync'], self.env)
        return [item for item in json.loads(cli(['list', 'organizations'], self.env).stdout) if item.get('type') == OWNER and item.get('status') == CONFIRMED]

    def use(self, organization) -> None:
        self.organization = organization['id']

    def _make(self, kind, value):
        encoded = cli(['encode'], self.env, input_text=json.dumps(value, ensure_ascii=False)).stdout.strip()
        return json.loads(cli(['create', kind, '--organizationid', self.organization], self.env, input_text=encoded + '\n').stdout)

    def collection(self, key: str, name: str) -> str:
        """The id of one of our collections; it is made when it is not there."""
        if self._collections is None:
            listed = json.loads(cli(['list', 'org-collections', '--organizationid', self.organization], self.env).stdout)
            self._collections = {item['externalId']: item['id'] for item in listed if (item.get('externalId') or '').startswith(PREFIX)}
        if PREFIX + key not in self._collections:
            made = self._make('org-collection', {'organizationId': self.organization, 'name': name, 'externalId': PREFIX + key, 'groups': [], 'users': []})
            self._collections[PREFIX + key] = made['id']
        return self._collections[PREFIX + key]

    def wanted(self, person, spec) -> list[dict]:
        """The collections of one person with the rights in them."""
        found = [(self.collection('person-' + person['id'], person['name']), 'edit'), (self.collection(COMPANY, 'Company'), 'view')]
        if spec['it']:
            found.append((self.collection(IT, 'IT'), 'edit'))
        found += [(self.service(slug), 'view') for slug in spec.get('manages', [])]
        found += [(self.collection('group-' + group, self.names.get(group, group)), level) for group, level in spec['groups'].items()]
        return [{'id': identifier, **RIGHTS[level]} for identifier, level in found]

    def service(self, slug) -> str:
        """The collection with the login of one service of the server, for somebody who manages it. The entry stays in the collection Server too."""
        if slug in self._services:
            return self._services[slug]
        label = plugins.get('services', slug).LABEL
        server = self.collection(SERVER, 'Server')
        item = next((item for item in self.items(server) if item.get('name') == label), None)
        if not item:
            raise VaultError(f'The login of {label} is not in Vaultwarden. Save it with mlsk vault sync, then try again')
        own = self.collection('service-' + slug, label)
        if own not in item['collectionIds']:
            text = cli(['encode'], self.env, input_text=json.dumps([*item['collectionIds'], own])).stdout.strip()
            cli(['sync'], self.env)
            cli(['edit', 'item-collections', item['id'], '--organizationid', self.organization], self.env, input_text=text + '\n')
        self._services[slug] = own
        return own

    def keep_server_logins(self) -> int:
        """The logins of the server go from the own vault of the owner to a collection that only owners see (B38). Returns how many went."""
        folder = next((item['id'] for item in json.loads(cli(['list', 'folders'], self.env).stdout) if item.get('name') == FOLDER), None)
        mine = [item for item in json.loads(cli(['list', 'items'], self.env).stdout)
                if folder and item.get('folderId') == folder and not item.get('organizationId') and REPOSITORY in (item.get('notes') or '')]
        if mine:
            where = cli(['encode'], self.env, input_text=json.dumps([self.collection(SERVER, 'Server')])).stdout.strip()
            cli(['sync'], self.env)  # the CLI moves an entry only to a collection that it knows
            for item in mine:
                cli(['move', item['id'], self.organization], self.env, input_text=where + '\n')
            cli(['sync'], self.env)
        return len(mine)

    def items(self, collection) -> list[dict]:
        return json.loads(cli(['list', 'items', '--collectionid', collection], self.env).stdout)

    def password_for(self, person, name, address, user, new) -> str:
        """The first password of an account waits in the collection of the person. One from an interrupted run is used again."""
        collection = self.collection('person-' + person['id'], person['name'])
        there = next((item for item in self.items(collection) if item.get('name') == name), None)
        if there and there['login'].get('username') == user:
            return there['login']['password']
        if there:
            cli(['delete', 'item', there['id']], self.env)
        self._make('item', {'organizationId': self.organization, 'collectionIds': [collection], 'folderId': None, 'type': 1, 'name': name, 'favorite': False, 'fields': [], 'reprompt': 0,
                            'notes': 'You can change this password in the service itself. Then change it here too.', 'login': {'username': user, 'password': new, 'totp': None, 'uris': [{'uri': address, 'match': None}]}})
        return new

    def members(self) -> list[dict]:
        return self.call('GET', f'/organizations/{self.organization}/users?includeCollections=true&includeGroups=true')['data']

    def member(self, *who):
        """By the id of the membership first: a person can change the address in the own vault, and the list can change too."""
        members = self.members()
        return next((item for name in who if name for item in members if name.casefold() in (item['id'].casefold(), item['email'].casefold())), None)

    def give(self, person, spec, known=()) -> tuple[str, str]:
        """Invites a person, or changes what somebody who is there may see. `known`: how the membership was called the last time.
        Returns the state and the id of the membership."""
        collections, found = self.wanted(person, spec), self.member(*known, person['email'])
        if found and found['status'] == INVITED and found['email'].casefold() != person['email'].casefold():
            self.remove(found)  # the invitation went to an address that is not right any more
            found = None
        kind = OWNER if spec['owner'] else MEMBER if not found or found['type'] == OWNER else found['type']
        if not found:
            self.call('POST', f'/organizations/{self.organization}/users/invite',
                      {'emails': [person['email']], 'type': kind, 'groups': [], 'accessSecretsManager': False, 'permissions': {}, 'collections': collections})
            return 'invited', (self.member(person['email']) or {}).get('id', '')
        if found['email'].casefold() != self.email.casefold():  # nobody changes the account that is signed in
            ours = set(self._collections.values())
            others = [{key: item[key] for key in ('id', 'readOnly', 'hidePasswords', 'manage')} for item in found.get('collections') or [] if item['id'] not in ours]
            self.call('PUT', f'/organizations/{self.organization}/users/{found["id"]}', 
                      {'type': kind, 'groups': found.get('groups') or [], 'accessSecretsManager': False, 'permissions': found.get('permissions') or {}, 'collections': [*others, *collections]})
        return 'invited' if found['status'] == INVITED else 'waits' if found['status'] == ACCEPTED else 'member', found['id']

    def confirm(self, member) -> None:
        cli(['confirm', 'org-member', member['id'], '--organizationid', self.organization], self.env)

    def invite_again(self, member) -> None:
        self.call('POST', f'/organizations/{self.organization}/users/{member["id"]}/reinvite')

    def _apart(self, items) -> tuple[list, list]:
        """(shared entries, logins of the server): the second ones are not for a website."""
        server, names = self.collection(SERVER, 'Server'), ([], [])
        for name, where in items:
            names[server in where].append(name)
        return tuple(sorted(set(part), key=str.casefold) for part in names)

    def known_passwords(self, person, member) -> tuple[list, list]:
        """The names of the entries that a person could see: (shared entries, logins of the server). The own collection does not count."""
        own = self.collection('person-' + person['id'], person['name'])
        everything = member['type'] == OWNER
        seen = {item['id'] for item in member.get('collections') or []}
        cli(['sync'], self.env)
        found = json.loads(cli(['list', 'items', '--organizationid', self.organization], self.env).stdout)
        return self._apart((item['name'], item.get('collectionIds') or []) for item in found if any(place != own and (everything or place in seen) for place in item.get('collectionIds') or []))

    def lost(self, person, member, spec) -> tuple[list, list]:
        """The same for what a person can see now and not any more with `spec`."""
        if spec['owner']:
            return [], []
        own = self.collection('person-' + person['id'], person['name'])
        now, then = {item['id'] for item in member.get('collections') or []}, {item['id'] for item in self.wanted(person, spec)}
        everything = member['type'] == OWNER
        then |= set() if everything else now - set(self._collections.values())  # what an owner shared by hand stays
        cli(['sync'], self.env)
        found = json.loads(cli(['list', 'items', '--organizationid', self.organization], self.env).stdout)
        places = [(item['name'], set(item.get('collectionIds') or [])) for item in found]
        return self._apart((name, where) for name, where in places if where - {own} and (everything or where & now) and not where & then)

    def rename_group(self, key, name) -> None:
        collection = self.collection('group-' + key, name)
        found = json.loads(cli(['get', 'org-collection', collection, '--organizationid', self.organization], self.env).stdout)
        if found['name'] != name:
            text = cli(['encode'], self.env, input_text=json.dumps({**found, 'name': name})).stdout.strip()
            cli(['edit', 'org-collection', collection, '--organizationid', self.organization], self.env, input_text=text + '\n')

    def remove(self, member) -> None:
        self.call('DELETE', f'/organizations/{self.organization}/users/{member["id"]}')

    def forget(self, person) -> None:
        """The collection of a person who left, with the first passwords in it."""
        collection = self.collection('person-' + person['id'], person['name'])
        for item in self.items(collection):
            cli(['delete', 'item', item['id'], '--permanent'], self.env)
        cli(['delete', 'org-collection', collection, '--organizationid', self.organization], self.env)
