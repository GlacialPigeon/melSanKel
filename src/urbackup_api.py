"""What melSanKel needs from the web interface of UrBackup: the computers, their settings and the program for a new one."""
import hashlib
import json
import urllib.error
import urllib.parse
import urllib.request


class UrBackup:
    def __init__(self, port, username, password, opener=urllib.request.urlopen):
        self.url, self.username, self.password, self.opener, self.session = f'http://127.0.0.1:{port}/x', username, password, opener, ''

    def call(self, action, **values):
        data = urllib.parse.urlencode({**values, **({'ses': self.session} if self.session else {})}).encode()
        request = urllib.request.Request(f'{self.url}?a={action}', data=data, headers={'Accept': 'application/json', 'Content-Type': 'application/x-www-form-urlencoded'})
        try:
            with self.opener(request, timeout=30) as answer:
                return json.loads(answer.read().decode('utf-8'))
        except (OSError, ValueError, urllib.error.URLError):
            raise RuntimeError('UrBackup does not answer') from None

    def login(self):
        if self.session:
            return self
        salt = self.call('salt', username=self.username)
        self.session = salt.get('ses', '')
        if 'salt' not in salt:
            self.session = ''
            raise RuntimeError('UrBackup does not know its administrator')
        secret = hashlib.md5((salt['salt'] + self.password).encode()).digest()
        rounds = int(salt.get('pbkdf2_rounds') or 0)
        if rounds:
            secret = hashlib.pbkdf2_hmac('sha256', secret, salt['salt'].encode(), rounds)
        if not self.call('login', username=self.username, password=hashlib.md5((salt['rnd'] + secret.hex()).encode()).hexdigest()).get('success'):
            self.session = ''
            raise RuntimeError('UrBackup does not accept the password from its .env file')
        return self

    def computers(self):
        """The computers as UrBackup lists them; those it is deleting are left out."""
        return [item for item in self.login().call('status').get('status', []) if item.get('id') != '-' and str(item.get('delete_pending', '0')) != '1']

    def leaving(self):
        """Those that were removed with their backups. UrBackup deletes them during the night, and until then the name is taken (132)."""
        return [item for item in self.login().call('status').get('status', []) if item.get('id') != '-' and str(item.get('delete_pending', '0')) == '1']

    def keep(self, number):
        """One of `leaving` stays after all, with the backups that it still has."""
        self.login().call('status', remove_client=number, stop_remove_client='true')

    def add(self, name):
        """(id, key), or None when it is there already."""
        answer = self.login().call('add_client', clientname=name)
        return (answer['new_clientid'], answer['new_authkey']) if answer.get('added_new_client') else None

    def _change(self, load, save, changes):
        found = self.login().call('settings', **load).get('settings')
        if not found:
            raise RuntimeError('UrBackup does not show its settings')
        values = {key: value['value'] if isinstance(value, dict) and 'value' in value else value for key, value in found.items()}
        values.update(changes)
        values = {key: str(value).lower() if isinstance(value, bool) else value for key, value in values.items() if not isinstance(value, (dict, list))}
        if 'saved_ok' not in self.call('settings', **{**values, **save}):
            raise RuntimeError('UrBackup did not accept a setting')

    def change_settings(self, **changes):
        self._change({'sa': 'general'}, {'sa': 'general_save'}, changes)

    def change_mail(self, **changes):
        self._change({'sa': 'mail'}, {'sa': 'mail_save'}, changes)

    def change_computer(self, number, **changes):
        self._change({'sa': 'clientsettings', 't_clientid': number}, {'sa': 'clientsettings_save', 't_clientid': number, 'overwrite': 'true'}, changes)

    def remove(self, number):
        """With all its backups, at the next cleaning of UrBackup."""
        self.login().call('status', remove_client=number)
