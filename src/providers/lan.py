"""No domain provider: a name that exists only in this network, with a certificate that this server makes itself.

`home.arpa` is reserved for home networks, so the name can never belong to somebody on the internet. Browsers refuse a certificate
for `*.home.arpa`, that is why the server has a name of its own in between."""
import re

ID = "lan"
LABEL = "No domain, only this network"
NOTE = "No account needed. You install a certificate on every device.\nEvery device must use this server for DNS."
ORDER = 200  # after the providers with a real domain
DOMAIN_EXAMPLE = "office.home.arpa"
CERTIFICATE = "own"
ONLY_PIHOLE = True
_ZONE = ".home.arpa"
_DOMAIN_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.home\.arpa$")


def domain_ok(name: str) -> bool:
    return bool(_DOMAIN_RE.fullmatch(name))


def full_name(text: str) -> str:
    return text if "." in text else text + _ZONE


def domain_help() -> list[str]:
    return ["  Choose a short name for this server, for example office.",
            "  Your services get addresses such as vault.office.home.arpa."]


def domain_prompt() -> str:
    return "  Name"


def domain_error() -> str:
    return "Without a domain provider the name is <name>.home.arpa."


def removal(domain: str) -> str:
    return ""
