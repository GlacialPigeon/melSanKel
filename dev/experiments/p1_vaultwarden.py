"""P1: can melSanKel prepare the accounts of a company in Vaultwarden?

The browser part (creating accounts and the organization) is simulated here with the Bitwarden protocol. What melSanKel would do itself is
marked with MLSK: an invitation through the API, a collection and a password before the person accepts, the confirmation, the removal.
"""
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import ssl
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

from cryptography.hazmat.primitives import hashes, padding, serialization
from cryptography.hazmat.primitives.asymmetric import padding as rsa_padding
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.kdf.hkdf import HKDFExpand

URL, MAIL = 'https://localhost:8443', 'http://127.0.0.1:8025'
TLS = ssl.create_default_context(cafile=os.environ['P1_CA'])
ROUNDS = 600000


def b64(raw):
    return base64.b64encode(raw).decode()


def call(method, path, body=None, token=None, form=False, base=URL):
    headers = {'Accept': 'application/json', 'Device-Type': '9', 'Bitwarden-Client-Name': 'web', 'Bitwarden-Client-Version': '2026.10.0'}
    data = None
    if body is not None:
        data = urllib.parse.urlencode(body).encode() if form else json.dumps(body).encode()
        headers['Content-Type'] = 'application/x-www-form-urlencoded' if form else 'application/json'
    if token:
        headers['Authorization'] = 'Bearer ' + token
    request = urllib.request.Request(base + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=60, context=TLS if base == URL else None) as answer:
            text = answer.read()
    except urllib.error.HTTPError as error:
        raise RuntimeError(f'{method} {path}: HTTP {error.code} {error.read()[:600]!r}') from None
    try:
        return json.loads(text) if text else None
    except ValueError:
        return text.decode(errors='replace')


def seal(key, raw):
    iv, pad = os.urandom(16), padding.PKCS7(128).padder()
    enc = Cipher(algorithms.AES(key[:32]), modes.CBC(iv)).encryptor()
    ct = enc.update(pad.update(raw) + pad.finalize()) + enc.finalize()
    return f'2.{b64(iv)}|{b64(ct)}|{b64(hmac.new(key[32:], iv + ct, hashlib.sha256).digest())}'


def pair(key):
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public = private.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    secret = private.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    return private.public_key(), {'publicKey': b64(public), 'encryptedPrivateKey': seal(key, secret)}


class Person:
    """An account as the browser makes it."""

    def __init__(self, email, name):
        self.email, self.name, self.password = email, name, secrets.token_urlsafe(18)
        master = hashlib.pbkdf2_hmac('sha256', self.password.encode(), email.encode(), ROUNDS, 32)
        self.hash = b64(hashlib.pbkdf2_hmac('sha256', master, self.password.encode(), 1, 32))
        stretched = b''.join(HKDFExpand(algorithm=hashes.SHA256(), length=32, info=i).derive(master) for i in (b'enc', b'mac'))
        self.key = os.urandom(64)
        self.sealed = seal(stretched, self.key)
        self.public, self.keys = pair(self.key)
        self.home = tempfile.mkdtemp()

    def register(self, **extra):
        if not extra:
            extra = {'emailVerificationToken': call('POST', '/identity/accounts/register/send-verification-email', {'email': self.email, 'name': self.name})}
        call('POST', '/identity/accounts/register/finish', {'email': self.email, 'masterPasswordHash': self.hash, 'masterPasswordHint': None,
             'key': self.sealed, 'keys': self.keys, 'kdf': 0, 'kdfIterations': ROUNDS, **extra})

    def token(self):
        return call('POST', '/identity/connect/token', {'grant_type': 'password', 'username': self.email, 'password': self.hash, 'scope': 'api offline_access',
                    'client_id': 'web', 'deviceType': '9', 'deviceIdentifier': str(uuid.uuid4()), 'deviceName': 'p1'}, form=True)['access_token']

    def bw(self, *args, data=None, ok=True):
        env = {**os.environ, 'BITWARDENCLI_APPDATA_DIR': self.home, 'BW_PASSWORD': self.password, 'BW_NOINTERACTION': 'true'}
        if getattr(self, 'session', None):
            env['BW_SESSION'] = self.session
        done = subprocess.run(['bw', *args], input=data, text=True, capture_output=True, env=env, timeout=180)
        if ok and done.returncode:
            raise RuntimeError(f'bw {args[0]} {args[1] if len(args) > 1 else ""}: {done.stderr.strip()[-500:]}')
        return done.stdout.strip()

    def sign_in(self):
        self.bw('config', 'server', URL)
        self.session = self.bw('login', self.email, '--passwordenv', 'BW_PASSWORD', '--raw')
        self.bw('sync')

    def create(self, kind, value, *more):
        return json.loads(self.bw('create', kind, *more, data=self.bw('encode', data=json.dumps(value)) + '\n'))


def step(text):
    print('PASS ', text, flush=True)


def member(owner_token, org, email):
    return next((m for m in call('GET', f'/api/organizations/{org}/users', token=owner_token)['data'] if m['email'] == email), None)


owner, ana = Person('owner@example.com', 'Owner'), Person('ana@example.com', 'Ana')
owner.register()
token = owner.token()
org_key = os.urandom(64)
_, org_pair = pair(org_key)
sealed = '4.' + b64(owner.public.encrypt(org_key, rsa_padding.OAEP(mgf=rsa_padding.MGF1(hashes.SHA1()), algorithm=hashes.SHA1(), label=None)))
org = call('POST', '/api/organizations', {'name': 'Company', 'billingEmail': owner.email, 'key': sealed, 'keys': org_pair,
           'collectionName': seal(org_key, b'Shared'), 'planType': 0}, token)['id']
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

link = None
for _ in range(30):
    found = call('GET', '/api/v1/messages', base=MAIL)['messages']
    hit = next((m for m in found if m['To'][0]['Address'] == ana.email), None)
    if hit:
        message = call('GET', '/api/v1/message/' + hit['ID'], base=MAIL)
        link = re.search(r'https://localhost:8443/\S*accept-organization\S*', message['Text'])
        break
    time.sleep(1)
assert link, 'no invitation in Mailpit'
query = dict(urllib.parse.parse_qsl(link[0].split('?', 1)[1].rstrip(')>').replace('&amp;', '&')))
step('the invitation reached the mailbox of the person')
ana.register(organizationUserId=query['organizationUserId'], orgInviteToken=query['token'])
call('POST', f'/api/organizations/{org}/users/{query["organizationUserId"]}/accept', {'token': query['token']}, ana.token())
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
