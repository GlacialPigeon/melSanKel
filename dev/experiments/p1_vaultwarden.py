"""P1: can melSanKel prepare the accounts of a company in Vaultwarden?

The browser part (creating accounts and the organization) is simulated here with the Bitwarden protocol. What melSanKel would do itself is
marked with MLSK: an invitation through the API, a collection and a password before the person accepts, the confirmation, the removal.
"""
import json
import os
import secrets
import subprocess

from bitwarden_browser import Person, call


def step(text):
    print('PASS ', text, flush=True)


def member(owner_token, org, email):
    return next((m for m in call('GET', f'/api/organizations/{org}/users', token=owner_token)['data'] if m['email'] == email), None)


owner, ana = Person('owner@example.com', 'Owner'), Person('ana@example.com', 'Ana')
owner.register()
token = owner.token()
org = owner.organization('Company')
step('the owner has an account and an organization (browser)')

owner.sign_in()
collection = owner.create('org-collection', {'organizationId': org, 'name': 'Ana', 'externalId': None, 'groups': [], 'users': []}, '--organizationid', org)['id']
step('MLSK: a collection for one person with bw')
app_password = secrets.token_urlsafe(16)
owner.create('item', {'organizationId': org, 'collectionIds': [collection], 'folderId': None, 'type': 1, 'name': 'Nextcloud', 'notes': None, 'favorite': False,
             'fields': [], 'login': {'username': 'ana', 'password': app_password, 'totp': None, 'uris': []}, 'reprompt': 0})
step('MLSK: her password is in the collection before she has an account')

token = owner.token()
call('POST', f'/api/organizations/{org}/users/invite', {'emails': [ana.email], 'type': 2, 'groups': [], 'accessSecretsManager': False, 'permissions': {},
     'collections': [{'id': collection, 'readOnly': True, 'hidePasswords': False, 'manage': False}]}, token)
invited = member(token, org, ana.email)
assert invited and invited['status'] == 0, invited
step('MLSK: invitation through the API, only to her collection')

ana.accept()
accepted = member(token, org, ana.email)
assert accepted['status'] == 1, accepted
step('she chose her own master password and accepted (browser)')

row = subprocess.run(['sudo', 'python3', '-c', "import sqlite3,sys;print(sqlite3.connect('file:'+sys.argv[1]+'?mode=ro',uri=True).execute("
                      "'select status from users_organizations where uuid=?',(sys.argv[2],)).fetchone()[0])", os.environ['P1_DB'], accepted['id']],
                     capture_output=True, text=True)
print('INFO  status in the database:', row.stdout.strip() or row.stderr.strip()[-200:])
assert row.stdout.strip() == '1'
step('MLSK: "accepted, waits for confirmation" can be read without a password')

ana.sign_in()
assert json.loads(ana.bw('list', 'items')) == []
step('before the confirmation she sees nothing')
owner.bw('sync')
owner.bw('confirm', 'org-member', accepted['id'], '--organizationid', org)
assert member(token, org, ana.email)['status'] == 2
step('MLSK: the owner confirms her with bw')
ana.bw('sync')
items = json.loads(ana.bw('list', 'items'))
assert [i['login']['password'] for i in items] == [app_password], len(items)
step('her password waits for her in the vault, readable')
assert len(json.loads(ana.bw('list', 'collections'))) == 1
step('she sees only her own collection')

own = ana.create('item', {'type': 1, 'name': 'Private', 'notes': None, 'favorite': False, 'fields': [], 'login': {'username': 'x', 'password': 'y', 'totp': None, 'uris': []}, 'reprompt': 0})
owner.bw('sync')
assert 'Private' not in owner.bw('list', 'items')
step('the owner does not see her private items')
call('DELETE', f'/api/organizations/{org}/users/{accepted["id"]}', token=token)
ana.bw('sync')
left = json.loads(ana.bw('list', 'items'))
assert [i['id'] for i in left] == [own['id']]
step('MLSK: after the removal she keeps only her private items')
print('P1 OK')
