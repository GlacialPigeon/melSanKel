"""Mail that leaves this server (`mlsk mail on`): Mailpit passes the messages for the people on the list on to a mail provider.

Every service sends to Mailpit as before. Mailpit keeps a copy of everything, and only recipients from `mlsk people` get their mail. When the
provider refuses a message, the service is not told, because Mailpit would then not keep the copy (dev/experiments/p8_mail.sh);
`mlsk watch` finds it in the log instead. Mailpit does not change the sender, so every service that sends mail uses the address from here
(MAIL_SENDER in its file)."""
from __future__ import annotations

import contextlib
import re
import smtplib
import ssl
from email.message import EmailMessage
from pathlib import Path

import catalogue
import people
import plugins

SERVICE = 'mailpit'
PREFIX = 'MP_SMTP_RELAY_'
OFF = dict.fromkeys((PREFIX + name for name in ('HOST', 'PORT', 'STARTTLS', 'TLS', 'AUTH', 'USERNAME', 'PASSWORD', 'MATCHING')), '')
NOBODY = '^$'  # an empty expression would mean "not set"
TIMEOUT = 20


class Refused(Exception):
    """One sentence for the person."""


def recipients(addresses) -> str:
    """The expression for Mailpit (Go): exactly these addresses, capital letters do not matter. No backslashes, for the .env file."""
    def one(address):
        return ''.join(sign if re.match(r'[A-Za-z0-9@_-]', sign) else '\\^' if sign == '^' else f'[{sign}]' for sign in address)
    return '(?i)^(' + '|'.join(sorted(one(address.lower()) for address in addresses)) + ')$' if addresses else NOBODY


def saved(root) -> dict:
    """{'server', 'port', 'username', 'sender'} while mail is on, otherwise {}."""
    try:
        env = catalogue.read_env(Path(root) / SERVICE / '.env')
    except OSError:
        return {}
    return {'server': env[PREFIX + 'HOST'], 'port': env[PREFIX + 'PORT'], 'username': env[PREFIX + 'USERNAME'], 'sender': env.get('MAIL_SENDER', '')} if env.get(PREFIX + 'HOST') else {}


def _cloudflare(server) -> bool:
    return str(server).lower().endswith(('.cloudflare.net', '.cloudflare.com'))


def through_cloudflare(root) -> bool:
    """Cloudflare keeps a list of the addresses that may receive mail, which somebody who leaves is still on."""
    return _cloudflare(saved(root).get('server', ''))


@contextlib.contextmanager
def _session(server: str, port: int, username: str, password: str):
    """Signed in, always encrypted. Raises Refused; yields (connection, name of the sign-in for Mailpit)."""
    context = ssl.create_default_context()
    try:
        connection = smtplib.SMTP_SSL(server, port, timeout=TIMEOUT, context=context) if port == 465 else smtplib.SMTP(server, port, timeout=TIMEOUT)
    except ssl.SSLCertVerificationError:
        raise Refused(f'The certificate of {server} is not valid') from None
    except (OSError, smtplib.SMTPException, UnicodeError):
        raise Refused('The mail server does not answer') from None
    try:
        if port != 465:
            connection.ehlo()
            if not connection.has_extn('starttls'):
                raise Refused('The mail server offers no encryption on this port, so the password is not sent')
            connection.starttls(context=context)
        connection.ehlo()
        connection.login(username, password)
        yield connection, 'plain' if 'PLAIN' in connection.esmtp_features.get('auth', '').upper().split() else 'login'
    except ssl.SSLCertVerificationError:
        raise Refused(f'The certificate of {server} is not valid') from None
    except (smtplib.SMTPAuthenticationError, smtplib.SMTPNotSupportedError, UnicodeEncodeError):
        raise Refused('The mail server did not accept the username or the password') from None
    except (OSError, smtplib.SMTPServerDisconnected, smtplib.SMTPHeloError):
        raise Refused('The mail server does not answer') from None
    finally:
        with contextlib.suppress(OSError, smtplib.SMTPException):
            connection.quit()


class Unconfirmed(Refused):
    """The settings are right, only this person cannot get mail yet. `kind`: the kind of sign-in that worked."""

    def __init__(self, text, kind='plain'):
        super().__init__(text)
        self.kind = kind


UNCONFIRMED = 'it sends only to confirmed addresses'  # an answer of `last_error`
_UNCONFIRMED = re.compile(r'not a verified|unverified|only to verified', re.IGNORECASE)  # Cloudflare, free plan


_NOT_YET = 'Your mail provider sends only to confirmed addresses, and {} is not confirmed yet'


def message(sender: str, recipient: str) -> EmailMessage:
    mail = EmailMessage()
    mail['From'], mail['To'], mail['Subject'] = f'melSanKel <{sender}>', recipient, 'Test message from melSanKel'
    mail.set_content('This is a test. Your server can send mail to you.\n')
    return mail


def try_out(server: str, port: int, username: str, password: str, sender: str, recipient: str) -> str:
    """Sends the test message straight to the provider, so the answer is clear. Returns the kind of sign-in. Raises Refused."""
    with _session(server, port, username, password) as (connection, kind):
        try:
            connection.send_message(message(sender, recipient))
        except smtplib.SMTPSenderRefused:
            raise Refused(f'The mail server does not accept {sender} as the sender') from None
        except smtplib.SMTPRecipientsRefused as error:  # many servers look at the sender only now
            said = b' '.join(text if isinstance(text, bytes) else str(text).encode() for _, text in error.recipients.values()).decode(errors='replace')
            denied = _cloudflare(server) and any(code == 550 for code, _ in error.recipients.values()) and '5.7.1' in said and 'sender' not in said.lower()
            if denied or _UNCONFIRMED.search(said):  # Cloudflare says it here or after DATA
                raise Unconfirmed(_NOT_YET.format(recipient), kind) from None
            raise Refused(f'The mail server does not accept {sender} as the sender' if 'sender' in said.lower() or sender.lower() in said.lower()
                          else f'The mail server does not accept mail for {recipient}') from None
        except smtplib.SMTPResponseException as error:
            said = error.smtp_error.decode(errors='replace') if isinstance(error.smtp_error, bytes) else str(error.smtp_error)
            if _UNCONFIRMED.search(said):
                raise Unconfirmed(_NOT_YET.format(recipient), kind) from None
            raise Refused(f'The mail server refused the message: {" ".join(said.split())[:200]}') from None
    return kind


def settings(server: str, port: int, username: str, password: str, kind: str, sender: str, addresses) -> dict:
    """The part of the .env file of Mailpit."""
    values = {'HOST': server, 'PORT': str(port), 'TLS': str(port == 465).lower(), 'STARTTLS': str(port != 465).lower(), 'AUTH': kind,
              'USERNAME': username, 'PASSWORD': password, 'MATCHING': recipients(addresses)}
    return {**{PREFIX + name: value for name, value in values.items()}, 'MAIL_SENDER': sender}


def addresses(root) -> list[str]:
    return [person['email'] for person in people.load(root)['people']]


def senders(slugs) -> dict:
    """{service: name of its setting for the sender} of the services on this server that send mail."""
    return {module.ID: module.MAIL_SENDER for module in plugins.load('services') if hasattr(module, 'MAIL_SENDER') and module.ID in slugs}


_ERROR = re.compile(r'\[relay\] error: (?P<why>.*)')


def last_error(log: str) -> str:
    """Why the last message was refused, from the log of Mailpit, or nothing. A refused sender is said on the line before."""
    lines = log.splitlines()
    for number in range(len(lines) - 1, -1, -1):
        if _ERROR.search(lines[number]):
            before = lines[number - 1] if number else ''
            near = (('' if _ERROR.search(before) else before) + lines[number]).lower()
            if _UNCONFIRMED.search(near):
                return UNCONFIRMED
            if 'auth' in near:
                return 'it does not accept the username or the password'
            if 'sender' in near:
                return 'it does not accept the sender'
            if 'dial' in near or 'connect' in near or 'timeout' in near:
                return 'it does not answer'
            return 'it refused the message'
    return ''
