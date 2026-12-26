"""Remove secrets (always) and identifiers (on request) from text.

Used for commands written to the event log, the lines shown after a failed step
and the diagnostic report. Secrets are always replaced with `<redacted>`.
Identifiers (domain, LAN IP, e-mail) stay visible unless asked for: a report is
local and meant for debugging (38.2).
"""
import re

REDACTED = '<redacted>'

# Order matters: the specific shapes come first.
_SECRET_PATTERNS = [
    # Recovery key and other age identities.
    (re.compile(r'AGE-SECRET-KEY-1[0-9A-Z]+'), REDACTED),
    # Tailscale auth keys and login URLs.
    (re.compile(r'tskey-[A-Za-z0-9_-]+'), REDACTED),
    (re.compile(r'https://login\.tailscale\.com/\S+'), 'https://login.tailscale.com/' + REDACTED),
    # Telegram bot tokens, also inside api.telegram.org/bot<token>/method.
    (re.compile(r'(?<!\d)\d{6,}:[A-Za-z0-9_-]{30,}'), REDACTED),  # no \b in front: `bot` and the number are one word
    # The address of the outside alarm: whoever has it can keep the alarm quiet.
    (re.compile(r'(?i)(HEARTBEAT_URL["\']?\s*[=:]\s*)("[^"\n]*"|\S+)'), r'\1' + REDACTED),
    (re.compile(r'(https?://hc-ping\.com/)[^\s"\']+'), r'\1' + REDACTED),
    # Authorization headers.
    (re.compile(r'(?i)(authorization:\s*(?:basic|bearer)\s+)\S+'), r'\1' + REDACTED),
    (re.compile(r'(?i)\b(basic|bearer)\s+[A-Za-z0-9+/=._~-]{16,}'), r'\1 ' + REDACTED),
    # Credentials inside URLs: https://user:password@host
    (re.compile(r'(?i)(\b[a-z][a-z0-9+.-]*://[^/\s:@]+:)[^@\s/]+(@)'), r'\1' + REDACTED + r'\2'),
    # Tokens in query strings and token-bearing paths.
    (re.compile(r'(?i)([?&](?:token|access_token|auth|key|apikey|api_key|secret|password|passwd)=)[^&\s]+'),
     r'\1' + REDACTED),
    # KEY=value / key: value where the key names a secret (.env files, logs, JSON).
    (re.compile(r'(?i)(["\']?[A-Za-z0-9_.-]*(?:password|passwd|secret|token|api[_-]?key|private[_-]?key|credential)'
                r'[A-Za-z0-9_.-]*["\']?\s*[=:]\s*)("[^"\n]*"|\'[^\'\n]*\'|[^\s,;}\]]+)'),
     r'\1' + REDACTED),
    # Remaining bare *_KEY= assignments (BESZEL KEY, NTFY keys).
    (re.compile(r'(\b[A-Z][A-Z0-9_]*_KEY\s*=\s*)("[^"\n]*"|\S+)'), r'\1' + REDACTED),
]


def redact_secrets(text):
    """Replace secrets with <redacted>. Safe to apply repeatedly."""
    for pattern, replacement in _SECRET_PATTERNS:
        text = pattern.sub(replacement, text)
    return text


def redact_identifiers(text, *, domain=None, lan_ip=None, email=None):
    """Replace the known domain, LAN IP and e-mail with placeholders."""
    # The e-mail first: it may contain the domain.
    if email:
        text = re.sub(re.escape(email), '<EMAIL>', text, flags=re.IGNORECASE)
    if domain:
        text = re.sub(re.escape(domain), '<DOMAIN>', text, flags=re.IGNORECASE)
    if lan_ip:
        text = re.sub(r'(?<![\d.])' + re.escape(lan_ip) + r'(?![\d])', '<LAN_IP>', text)
    return text


def redact(text, *, identifiers=None):
    """Secrets always; identifiers when `identifiers` is a dict with the known values."""
    text = redact_secrets(text)
    if identifiers:
        text = redact_identifiers(text, **identifiers)
    return text
