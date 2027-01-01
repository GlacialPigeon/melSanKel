"""Cloudflare: an own domain whose DNS is at Cloudflare, certificate proof through the DNS-01 challenge.

This file is everything melSanKel knows about Cloudflare. The token is checked as soon as it is
entered, only by reading. The two records with the address of the server are the only thing that is written."""
import json
import re
import urllib.error
import urllib.parse
import urllib.request

ID = "cloudflare"
LABEL = "Cloudflare"
NOTE = "Your own domain. Needed if you want to reach services from outside without a VPN."
DOMAIN_EXAMPLE = "example.com"
CAN_BE_IN_USE = True  # every name can have a record of its own
RENEWED = True  # a domain that is paid for ends one day
TOKEN_LABEL = "Cloudflare API token"
SITE = "https://dash.cloudflare.com/profile/api-tokens"
HOME = "https://dash.cloudflare.com"
API = "https://api.cloudflare.com/client/v4"
_LABEL_RE = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
# Names that never exist in the public DNS, so there is no certificate for them, and names that belong to another provider.
_NOT_PUBLIC = {"test", "invalid", "example", "localhost", "local", "lan", "home", "internal", "arpa", "onion"}
_OF_OTHERS = (".duckdns.org",)
_TOKEN_IN_TEXT = re.compile(r"dns_cloudflare_api_token\s*=\s*\S+")
_REFUSED = re.compile(r"Invalid access token|Invalid API Token|Invalid request headers|Authentication error|valid Cloudflare API credentials", re.IGNORECASE)
_NO_ZONE = re.compile(r"Unable to determine zone_id", re.IGNORECASE)

SILENT = "Cloudflare does not answer. Try again in a few minutes."
NOT_ACCEPTED = "Cloudflare did not accept this token. Copy it again or create a new one."


def domain_ok(name: str) -> bool:
    parts = name.split(".")
    return (len(name) <= 200 and len(parts) >= 2 and all(_LABEL_RE.fullmatch(part) for part in parts)
            and not parts[-1].isdigit() and parts[-1] not in _NOT_PUBLIC and not name.endswith(_OF_OTHERS))


DOMAIN_READY = "Is your domain in Cloudflare and shown there as Active?"
DOMAIN_DONE = "It is Active, go on"


def domain_steps() -> list[str]:
    return ["  You need a domain of your own. You can buy one at any registrar, or in",
            "  Cloudflare: then it is Active without steps 3 to 6.",
            "",
            f"  1. Create a free account: {HOME}",
            "  2. Turn on two-factor sign-in in your profile. This account controls your",
            "     domain.",
            "  3. Choose Domains, then Onboard a domain. Enter your domain and choose the",
            "     Free plan.",
            "  4. Look through the DNS records. If the domain has a website or mail, compare",
            "     them with the records at your registrar and add what is missing.",
            "  5. Cloudflare shows two nameservers. Sign in where you bought the domain,",
            "     turn off DNSSEC if it is on, and replace the nameservers there with",
            "     these two.",
            "  6. Wait until Domains shows Active. It can take up to 24 hours, and",
            "     Cloudflare sends you an email."]


def domain_help() -> list[str]:
    return [f"  Enter the domain that Cloudflare shows as Active, for example {DOMAIN_EXAMPLE}.",
            "  Best is a domain that has no website or mail. One that is in use works too, the next question asks for it."]


def domain_prompt() -> str:
    return "  Domain in Cloudflare"


def domain_error() -> str:
    return f"Use a domain of your own that is in Cloudflare, for example {DOMAIN_EXAMPLE}."


MAIL = {"server": "smtp.mx.cloudflare.net", "port": "465", "username": "api_token"}
MAIL_TEXT = "Mail comes from your own domain. On the free plan everybody confirms their address once."

MAIL_CONFIRM = "Look for the email from Cloudflare, or add the address again in Email Routing, Destination addresses."


def mail_steps() -> list[str]:
    return ["  1. Open Email Sending. If your domain is not in the list yet, choose Onboard Domain and select it.",
            f"{HOME}/?to=/:account/email-service/sending",
            "  2. On the free plan, add everybody on your list in Email Routing, Destination addresses.",
            "     Each of them gets an email from Cloudflare and has to confirm it.",
            "  3. Create a token that can only send mail:",
            SITE,
            "     Choose Create token, then Start from scratch, then Start with an Account policy",
            '  4. Enter a name for the token, for example your domain name and "mail"',
            '  5. Choose your account. Search for "Email Sending" and select Edit. Close it with the X above the field.',
            '  6. Make sure that the token does not expire: "No expiration" is selected.',
            "  7. Choose Continue to summary, then Create Token",
            "  8. Copy the token now, it is shown only once."]


def token_help() -> str:
    """Where the token is; the address of the site follows on the next line."""
    return "Create a token for this domain in Cloudflare:"


def token_steps() -> list[str]:
    return ['  1. Choose Create token, then the template "Edit zone DNS"',
            "  2. Enter a name for the token, for example your domain name",
            '  3. At Zone policy choose the pencil, then your domain in the field "Select...". Close it with the X above the field.',
            '  4. Make sure that the token does not expire: "No expiration" is selected. Leave everything else as it is.',
            "  5. Choose Continue to summary, then Create Token",
            "  6. Copy the token now, it is shown only once. Keep it until step 5 is finished."]


class Problem(Exception):
    """One sentence for the person."""


def ask(path: str, token: str, opener, method: str = "GET", body: dict | None = None) -> tuple[int, dict]:
    headers = {"Authorization": "Bearer " + token, "Accept": "application/json", "User-Agent": "melSanKel", "Content-Type": "application/json"}
    request = urllib.request.Request(API + path, headers=headers, method=method, data=json.dumps(body).encode() if body is not None else None)
    try:
        with opener(request, timeout=20) as answer:
            return answer.status, json.load(answer)
    except urllib.error.HTTPError as error:
        return error.code, {}


def wrong_domain(domain: str) -> str:
    return f"This token cannot change {domain}. Create one for this domain."


def zone(domain: str, token: str, opener=urllib.request.urlopen) -> dict | None:
    """What Cloudflare knows about the domain; None when Cloudflare gives no clear answer. Raises Problem."""
    if not re.fullmatch(r"[!-~]+", token):
        raise Problem(NOT_ACCEPTED)
    parts = domain.split(".")
    for start in range(len(parts) - 1):  # the server can also have a name below the domain, for example lab.example.com
        name = ".".join(parts[start:])
        status, answer = ask("/zones?" + urllib.parse.urlencode({"name": name}), token, opener)
        if status in (400, 401, 403):
            raise Problem(NOT_ACCEPTED)
        if status != 200:
            return None
        found = answer.get("result") or []
        if found and found[0].get("status") != "active":
            raise Problem(f"{name} is not active in Cloudflare yet. Check the nameservers at your registrar.")
        if found:
            return found[0]
    raise Problem(wrong_domain(domain))


def _zone(domain: str, token: str, opener) -> str | None:
    found = zone(domain, token, opener)
    return found and found["id"]


def token_problem(token: str, domain: str, opener=urllib.request.urlopen) -> str:
    """Why this token cannot be used for the domain, or ''. Without an answer from Cloudflare nothing is claimed: the request
    of the certificate decides then."""
    try:
        zone = _zone(domain, token, opener)
        if zone is None:
            return ""
        status, _ = ask(f"/zones/{zone}/dns_records?per_page=5", token, opener)
        return wrong_domain(domain) if status in (401, 403) else ""
    except Problem as problem:
        return str(problem)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return ""


def foreign_record(name: str) -> str:
    return f"Cloudflare already has a record for {name}. If you do not need it, delete it there: DNS, Records."


OURS = "melSanKel"  # the comment of our records: no other record is ever changed
ADDRESS_TYPES = ("A", "AAAA", "CNAME")


def set_address(domain: str, address: str, token: str, opener=urllib.request.urlopen, names=None) -> str:
    """The domain and every name below it that has no record of its own lead to this address, or only `names`. Not through the proxy of Cloudflare:
    the address is one of the own network."""
    try:
        zone = _zone(domain, token, opener)
        if zone is None:
            return SILENT
        plan = []
        for name in names or (domain, "*." + domain):  # look at everything first, then change
            status, answer = ask(f"/zones/{zone}/dns_records?" + urllib.parse.urlencode({"name": name, "per_page": 100}), token, opener)
            if status in (401, 403):
                return wrong_domain(domain)
            if status != 200:
                return SILENT
            records = [record for record in answer.get("result") or [] if record.get("type") in ADDRESS_TYPES]
            if any(record["type"] == "A" and record.get("content") == address and not record.get("proxied") for record in records) and len(records) == 1:
                continue
            if any(record.get("comment") != OURS for record in records):
                return foreign_record(name)
            plan.append((name, records))
        for name, records in plan:
            body = {"type": "A", "name": name, "content": address, "ttl": 1, "proxied": False, "comment": OURS}
            path, method = (f"/zones/{zone}/dns_records/{records[0]['id']}", "PUT") if records else (f"/zones/{zone}/dns_records", "POST")
            status, _ = ask(path, token, opener, method, body)
            if status in (401, 403):
                return wrong_domain(domain)
            if status != 200:
                return f"Cloudflare did not save the record for {name}."
        return ""
    except Problem as problem:
        return str(problem)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return SILENT


def follow_names(domain: str, address: str, token: str, hosts, gone, opened=None, opener=urllib.request.urlopen) -> tuple[list[str], str]:
    """A record for every host, none for those that are gone. `opened`: {a host that is open from outside: the address of the tunnel, or ''
    when it is not known; then its record stays as it is}. Returns (hosts that belong to somebody else, what went wrong or '')."""
    foreign, opened = [], opened or {}
    try:
        zone = _zone(domain, token, opener)
        if zone is None:
            return [], SILENT
        for name in (*hosts, *gone):
            status, answer = ask(f"/zones/{zone}/dns_records?" + urllib.parse.urlencode({"name": name, "per_page": 100}), token, opener)
            if status != 200:
                return foreign, wrong_domain(domain) if status in (401, 403) else SILENT
            records = [record for record in answer.get("result") or [] if record.get("type") in ADDRESS_TYPES]
            tunnel = opened.get(name)
            body = {"type": "CNAME" if tunnel else "A", "name": name, "content": tunnel or address, "ttl": 1, "proxied": bool(tunnel), "comment": OURS}
            right = len(records) == 1 and all(records[0].get(field) == body[field] for field in ("type", "content")) and bool(records[0].get("proxied")) == body["proxied"]
            if any(record.get("comment") != OURS for record in records) and not right:
                foreign += [name] if name in hosts else []
                continue
            if right and name in hosts or name in opened and records and (not tunnel or name not in hosts):
                continue
            path = f"/zones/{zone}/dns_records"
            if name in hosts:
                status, _ = ask(f"{path}/{records[0]['id']}" if records else path, token, opener, "PUT" if records else "POST", body)
                records = records[1:]
            for record in records if status == 200 else ():
                if record.get("comment") == OURS:
                    status, _ = ask(f"{path}/{record['id']}", token, opener, "DELETE")
            if status != 200:
                return foreign, wrong_domain(domain) if status in (401, 403) else f"Cloudflare did not save the record for {name}."
        return foreign, ""
    except Problem as problem:
        return foreign, str(problem)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return foreign, SILENT


def removal(domain: str, in_use: bool = False) -> str:
    return f'delete the records with the comment "{OURS}", and no others' if in_use else f"delete the records {domain} and *.{domain}"


def npm_certificate_meta(token: str) -> dict:
    """The `meta` part of the NPM certificate request. The token only lives in this value."""
    return {"dns_challenge": True, "dns_provider": "cloudflare",
            "dns_provider_credentials": "dns_cloudflare_api_token=" + token + "\n",
            "propagation_seconds": 30, "key_type": "rsa"}


def failure_reason(text: str, domain: str) -> str:
    """What certbot-dns-cloudflare says when Cloudflare refused the token, or when the token does not reach the domain."""
    if _REFUSED.search(text):
        return NOT_ACCEPTED
    return wrong_domain(domain) if _NO_ZONE.search(text) else ""


def redact(text: str) -> str:
    return _TOKEN_IN_TEXT.sub("dns_cloudflare_api_token=***", text)
