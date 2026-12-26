"""Notification channel: Telegram (messages from the own bot)."""
import json

ID = "telegram"
LABEL = "Telegram"
ORDER = 20
NOTE = ("Messages from your own bot. Your phone needs the Telegram app. Tailscale is not needed.\n"
        "The bot can also control the server.")


def send(level, title, body, url, topic, silent):
    """Send one message to the saved chat. Raises OSError, RuntimeError, ValueError or KeyError when it does not go out."""
    import notifications
    saved = json.loads((notifications.root() / '_lab/telegram.json').read_text())
    notifications._telegram_send(saved['token'], saved['chat_id'], notifications.telegram_text(level, title, body, url), silent)
