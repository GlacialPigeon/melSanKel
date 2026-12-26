"""Notification channel: Telegram (messages from the own bot)."""
import json

import wud_texts

ID = "telegram"
LABEL = "Telegram"
ORDER = 20
NOTE = ("Messages from your own bot. Your phone needs the Telegram app. Tailscale is not needed.\n"
        "The bot can also control the server.")
PREPARE = "The Telegram app on your phone or computer"
MANUAL_STEP = "connecting Telegram"
FAILED_HINT = " Telegram sometimes answers slowly: look in the chat, the message may still arrive, then run the selftest again."

WUD_TRIGGERS = {  # one is enough, see ntfy.py
    'MEL': {'EVENTS': 'available,success,failure,rollback', 'THRESHOLD': 'all', 'ONDIGEST': 'false',
            'texts': {**wud_texts.AVAILABLE, **wud_texts.UPDATED, **wud_texts.FAILED, **wud_texts.ROLLBACK}},
}
WUD_OBSOLETE = ('MELMAJOR', 'MELOK', 'MELFAIL')


def _saved():
    import notifications
    path = notifications.root() / '_lab/telegram.json'
    if not path.exists():
        raise RuntimeError('Telegram is not set up yet. Run: mlsk telegram setup')
    return json.loads(path.read_text())


def wud_connection(_domain):
    saved = _saved()
    return {'BOTTOKEN': saved['token'], 'CHATID': str(saved['chat_id'])}


def kuma_notification(alone):
    """None while Telegram is not connected and another channel brings the alerts."""
    import kuma_api
    try:
        saved = _saved()
    except RuntimeError:
        if alone:
            raise
        return None
    return kuma_api.telegram_notification(saved['token'], saved['chat_id'])


def send(level, title, body, url, topic, silent):
    """Send one message to the saved chat. Raises OSError, RuntimeError, ValueError or KeyError when it does not go out."""
    import notifications
    saved = json.loads((notifications.root() / '_lab/telegram.json').read_text())
    notifications._telegram_send(saved['token'], saved['chat_id'], notifications.telegram_text(level, title, body, url), silent)
