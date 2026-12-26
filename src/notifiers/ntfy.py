"""Notification channel: ntfy (push messages from the own ntfy server)."""
import wud_texts

ID = "ntfy"
LABEL = "ntfy"
ORDER = 10
SHOWS_COMMAND = True  # no buttons here: the text names the Telegram command that deals with the message
NOTE = ("Messages from your own server. Your phone needs the ntfy app.\n"
        "Outside your network it also needs Cloudflare or Tailscale.")

# WUD sends a rollback notice from EVERY notifier trigger, whatever its EVENTS say (checked in WUD 9.7.0): the fewer
# the triggers of a channel, the fewer the copies. ntfy has two: the one for lab-info also says "Rolled back" (a copy on the quiet
# topic), the one for lab-alerts is the notice that matters.
# Updates are information (lab-info); a failure needs attention (lab-alerts).
# THRESHOLD "all" lets minor, patch and major updates pass (for a notice of an available update WUD's "minor" would
# stop the major ones); a changed digest always passes a threshold. With pinned versions ONDIGEST=false keeps digests out of the
# notices (they are listed by `mlsk updates`). With the newest versions every update is a changed digest, so there it is `true`.
WUD_TRIGGERS = {
    'MEL': {'EVENTS': 'available,success', 'THRESHOLD': 'all', 'ONDIGEST': 'false',
            'texts': {**wud_texts.AVAILABLE, **wud_texts.UPDATED, **wud_texts.ROLLBACK},
            'values': {'TOPIC': 'lab-info', 'PRIORITY': '2', 'TAGS': 'information_source'}},
    'MELFAIL': {'EVENTS': 'failure,rollback', 'texts': {**wud_texts.FAILED, **wud_texts.ROLLBACK},
                'values': {'TOPIC': 'lab-alerts', 'PRIORITY': '4', 'TAGS': 'warning'}},
}
WUD_OBSOLETE = ('MELMAJOR', 'MELOK')  # of earlier versions of this file; they would send the same notice a second time


def _token():
    import notifications
    token = notifications.read_env(notifications.root() / 'ntfy/.env').get('NTFY_PUBLISHER_TOKEN', '')
    if not token:
        raise RuntimeError('ntfy has no publisher token yet. Run: mlsk internal ntfy-init')
    return token


def wud_connection(domain):
    """N8: over the Docker network, not through DNS and the proxy; the publisher token (N3)."""
    return {'URL': 'http://ntfy', 'AUTH_TOKEN': _token(), 'CLICK': 'https://wud.' + domain}


def kuma_notification(_alone):
    import kuma_api
    return kuma_api.ntfy_notification(_token())


def send(level, title, body, url, topic, silent):
    """Publish one message. Raises OSError, RuntimeError or ValueError when it does not go out."""
    import notifications
    notifications.send_ntfy(title, body, level=level, url=url, topic=topic)
