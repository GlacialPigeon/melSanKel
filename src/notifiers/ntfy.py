"""Notification channel: ntfy (push messages from the own ntfy server)."""
ID = "ntfy"
LABEL = "ntfy"
ORDER = 10
SHOWS_COMMAND = True  # no buttons here: the text names the Telegram command that deals with the message
NOTE = "Messages from your own server. Your phone needs the ntfy app, and Tailscale must be on."


def send(level, title, body, url, topic, silent):
    """Publish one message. Raises OSError, RuntimeError or ValueError when it does not go out."""
    import notifications
    notifications.send_ntfy(title, body, level=level, url=url, topic=topic)
