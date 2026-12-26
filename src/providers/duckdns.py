"""DuckDNS: free names of the form <name>.duckdns.org, certificate proof through the DNS-01 challenge.

This file is everything melSanKel knows about DuckDNS. Another provider is another file in this
folder with the same names (see dev/plugins.md)."""
import re
import urllib.parse
import urllib.request

ID = "duckdns"
LABEL = "DuckDNS"
NOTE = "A free name such as mylab.duckdns.org."
DOMAIN_EXAMPLE = "mylab.duckdns.org"
TOKEN_LABEL = "DuckDNS token"
SITE = "https://www.duckdns.org"
_DOMAIN_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.duckdns\.org$")
_TOKEN_IN_TEXT = re.compile(r"dns_duckdns_token\s*=\s*\S+")
_REFUSED = re.compile(r"TXT update \"KO\"|response text: KO\b|not valid a duckdns token")


def domain_ok(name: str) -> bool:
    return bool(_DOMAIN_RE.fullmatch(name))


def domain_help() -> list[str]:
    return [f"  Sign in at {SITE}, add a domain and enter its full name, for example {DOMAIN_EXAMPLE}."]


def domain_prompt() -> str:
    return "  DuckDNS domain"


def domain_error() -> str:
    return "Only <name>.duckdns.org (DuckDNS DNS-01) is supported."


def token_help() -> str:
    """Where the token is; the address of the site follows on the next line."""
    return "Sign in to DuckDNS and copy the token at the top of the page:"


def npm_certificate_meta(token: str) -> dict:
    """The `meta` part of the NPM certificate request. The token only lives in this value."""
    return {"dns_challenge": True, "dns_provider": "duckdns",
            "dns_provider_credentials": "dns_duckdns_token=" + token + "\n",
            "propagation_seconds": 120, "key_type": "rsa"}


def set_address(domain: str, address: str, token: str, opener=urllib.request.urlopen) -> str:
    """The name and everything below it lead to this address. DuckDNS takes the token only in the address of the request."""
    query = urllib.parse.urlencode({"domains": domain.split(".")[0], "token": token, "ip": address})
    try:
        with opener("https://www.duckdns.org/update?" + query, timeout=20) as answer:
            said = answer.read(200).decode(errors="replace").strip()
    except (OSError, ValueError):
        return "DuckDNS does not answer. Check the internet connection."
    return "" if said.startswith("OK") else f"DuckDNS did not accept this token for {domain}."


def removal(domain: str) -> str:
    return f"delete the domain {domain} in your account"


def failure_reason(text: str, domain: str) -> str:
    """DuckDNS answers only `KO`, for a wrong token and for a domain of another account. certbot-dns-duckdns puts that answer
    in the place of the record in its message (`The TXT update "KO" for domain ...`)."""
    return f"DuckDNS did not accept this token for {domain}." if _REFUSED.search(text) else ""


def redact(text: str) -> str:
    return _TOKEN_IN_TEXT.sub("dns_duckdns_token=***", text)
