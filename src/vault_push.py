"""Push for the Bitwarden apps on phones (`mlsk vault push`): the ID and the key of an installation belong to one region of Bitwarden. The person
does not have to know which one: both are asked, and the one that accepts them is used."""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.parse
import urllib.request

REGIONS = ({'PUSH_RELAY_URI': 'https://push.bitwarden.com', 'PUSH_IDENTITY_URI': 'https://identity.bitwarden.com'},
           {'PUSH_RELAY_URI': 'https://api.bitwarden.eu', 'PUSH_IDENTITY_URI': 'https://identity.bitwarden.eu'})
OFF = {'PUSH_ENABLED': 'false', 'PUSH_INSTALLATION_ID': '', 'PUSH_INSTALLATION_KEY': '', **REGIONS[0]}
UNKNOWN = 'Bitwarden does not know this ID with this key. Copy both again.'


class PushError(RuntimeError):
    """Why the ID and the key cannot be used. The key is never in the text."""


def id_problem(value: str) -> str | None:
    return None if re.fullmatch(r'[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}', value) else 'copy the whole ID, for example 1234abcd-12ab-34cd-56ef-1234567890ab'


def _accepted(region: dict, identifier: str, key: str, opener) -> bool:
    """The same login that Vaultwarden makes."""
    form = urllib.parse.urlencode({'grant_type': 'client_credentials', 'scope': 'api.push', 'client_id': 'installation.' + identifier, 'client_secret': key})
    request = urllib.request.Request(region['PUSH_IDENTITY_URI'] + '/connect/token', data=form.encode(), method='POST',
                                     headers={'Content-Type': 'application/x-www-form-urlencoded', 'Accept': 'application/json', 'User-Agent': 'melSanKel'})
    try:
        with opener.open(request, timeout=20) as answer:
            return bool(json.load(answer).get('access_token'))
    except urllib.error.HTTPError as error:
        if error.code in (400, 401):
            return False
        raise PushError(f'Bitwarden answered with HTTP {error.code}. Try again later.') from None
    except (OSError, ValueError, AttributeError):
        raise PushError('Bitwarden does not answer. Check the internet connection.') from None


def settings(identifier: str, key: str, opener=None) -> dict:
    """The settings of Vaultwarden for this ID and key. Raises PushError with what is wrong."""
    opener = opener or urllib.request.build_opener()
    for region in REGIONS:
        if _accepted(region, identifier, key, opener):
            return {'PUSH_ENABLED': 'true', 'PUSH_INSTALLATION_ID': identifier, 'PUSH_INSTALLATION_KEY': key, **region}
    raise PushError(UNKNOWN)
