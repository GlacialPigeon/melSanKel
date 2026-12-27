"""What the browser does with Vaultwarden, for the experiments P1 and P15: makes an account and an organization, accepts an invitation."""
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

URL, MAIL = os.environ['BW_URL'], os.environ.get('MAIL_URL', 'http://127.0.0.1:8025')
TLS = ssl.create_default_context(cafile=os.environ['BW_CA'])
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

    def organization(self, name):
        key = os.urandom(64)
        _, keys = pair(key)
        sealed = '4.' + b64(self.public.encrypt(key, rsa_padding.OAEP(mgf=rsa_padding.MGF1(hashes.SHA1()), algorithm=hashes.SHA1(), label=None)))
        return call('POST', '/api/organizations', {'name': name, 'billingEmail': self.email, 'key': sealed, 'keys': keys,
                    'collectionName': seal(key, b'Shared'), 'planType': 0}, self.token())['id']

    def accept(self):
        """Opens the invitation in the mail, chooses a master password and accepts."""
        link = None
        for _ in range(30):
            found = call('GET', '/api/v1/messages', base=MAIL)['messages']
            for hit in (item for item in found if item['To'][0]['Address'] == self.email):
                message = call('GET', '/api/v1/message/' + hit['ID'], base=MAIL)
                link = re.search(re.escape(URL) + r'/\S*accept-organization\S*', message['Text'])
                if link:
                    break
            if link:
                break
            time.sleep(1)
        assert link, 'no invitation in Mailpit'
        query = dict(urllib.parse.parse_qsl(link[0].split('?', 1)[1].rstrip(')>').replace('&amp;', '&')))
        self.register(organizationUserId=query['organizationUserId'], orgInviteToken=query['token'])
        call('POST', f'/api/organizations/{query["organizationId"]}/users/{query["organizationUserId"]}/accept', {'token': query['token']}, self.token())

    def two_step(self):
        """Turns on two-step login. Returns the function that says the code of the moment."""
        token = self.token()
        made = call('POST', '/api/two-factor/get-authenticator', {'masterPasswordHash': self.hash}, token)
        key = made['authenticator']['key']

        def code():
            digest = hmac.new(base64.b32decode(key), int(time.time() // 30).to_bytes(8, 'big'), hashlib.sha1).digest()
            at = digest[-1] & 15
            return f'{(int.from_bytes(digest[at:at + 4], "big") & 0x7fffffff) % 1000000:06d}'
        call('POST', '/api/two-factor/authenticator', {'key': key, 'token': code(), 'userVerificationToken': made['userVerificationToken']}, token)
        return code
