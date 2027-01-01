"""A free certificate of Let's Encrypt for the whole domain. The proof is a DNS record, which Nginx Proxy Manager makes with the
token of the domain provider (src/providers/). Nginx Proxy Manager also renews it."""
import datetime, re, subprocess, time
from terminal_format import blank_line, format_time, status as _status
from terminal_format import output as print, Progress, web_address
import catalogue
import plugins
import domain_address
import shared_domain
from interaction import ask
import cli.base as base
import cli.proxy as proxy

ID='letsencrypt'
NPM_PROVIDER='letsencrypt'  # what Nginx Proxy Manager calls such a certificate
FILES=('letsencrypt/live','npm-*/fullchain.pem')  # folder below nginx-proxy-manager, pattern

def step_note(provider):
    return f'About 5 minutes. You enter your {provider.TOKEN_LABEL}.'

def _provider():
    """The domain provider plugin chosen at setup."""
    return plugins.get('providers',catalogue.PROVIDER)

def _intro():
    """What the owner needs to know and do before the token of the domain provider is asked for."""
    print(f'  All services share one HTTPS certificate for {base.WILDCARD}. No router ports have to be opened.')
    print()
    print('  '+_provider().token_help())
    web_address(_provider().SITE)
    steps=getattr(_provider(),'token_steps',None)
    if steps:
        blank_line()
        for line in steps():print(line)

CONTACT_REJECTION_MARKERS=('invalidcontact','invalid contact','contact email','invalid email','unable to register an account',
                           'error creating new account','forbidden domain')

def contact_rejected(text):
    """True when Let's Encrypt refused the contact address (it checks that the address domain exists)."""
    lowered=(text or '').lower()
    return any(marker in lowered for marker in CONTACT_REJECTION_MARKERS)

def _certificate_log():
    """What NPM and certbot wrote since the last request; only read here, never printed."""
    text=''
    for args in (('logs','--since',f'{int(time.monotonic()-REQUESTED)+5}s','--tail','200'),
                 ('exec','-T','app','sh','-c','tail -n 200 /tmp/letsencrypt-log/*.log 2>/dev/null')):
        try:
            result=base.compose('nginx-proxy-manager',*args,capture_output=True,text=True)
            text+=(result.stdout or '')+(result.stderr or '')
        except (subprocess.CalledProcessError,OSError):
            pass
    return text

API_ERROR=''    # what NPM answered to the last certificate request (the token is removed)
API_REASON=''   # the reason in it, when it is a common one; found before a short token is removed from the text
REQUESTED=0.0   # when that was

def _redacted(text,data):
    secret=str(data.get('meta',{}).get('dns_provider_credentials','')).partition('=')[2].strip()
    if secret:text=text.replace(secret,'***')
    return _provider().redact(text)

def _request_certificate(client,data):
    """One request to NPM. True when the wildcard certificate exists afterwards."""
    global API_ERROR,API_REASON,REQUESTED
    API_ERROR=API_REASON='';REQUESTED=time.monotonic()
    with Progress('Requesting the certificate') as progress:
        progress.note('about 3 minutes')
        try:
            client.request('/nginx/certificates',data,timeout=660)
        except (OSError,RuntimeError,ValueError) as error:
            # NPM can finish issuance even if the API request timed out.
            answer=f"{error}\n{getattr(error,'detail','')}".strip()
            API_ERROR,API_REASON=_redacted(answer,data),_known_reason(answer)
        issued=bool(proxy.existing_wildcard(client))
        progress.done(issued,f'Certificate for {base.WILDCARD} is ready' if issued else 'The certificate was not issued')
    return issued

_NO_RECORD=re.compile(r'No TXT record found|Incorrect TXT record|looking up TXT|Some challenges have failed')
_LIMIT=re.compile(r'too many \w+|rateLimited',re.IGNORECASE)
_AGAIN=re.compile(r'retry after (\d{4}-\d\d-\d\d)[T ](\d\d:\d\d:\d\d)')
# Lines of certbot that do not say why: warnings of Python with the source line below them, and where to look for help.
_NOISE=re.compile(r'\w+Warning: |^\s|^Saving debug log|^Ask for help|^See the logfile|^Certbot failed:?\s*$|^NPM API ')

def _known_reason(text):
    """The common reasons in one sentence, or nothing."""
    explain=getattr(_provider(),'failure_reason',None)
    reason=explain(text,catalogue.DOMAIN) if explain else ''
    if reason:return reason
    if _LIMIT.search(text):
        when=_AGAIN.search(text)
        again='Try again after '+format_time(datetime.datetime.fromisoformat(f'{when[1]}T{when[2]}+00:00'))+'.' if when else 'Try again later.'
        weekly='too many certificates' in text.lower()
        return ("Let's Encrypt has reached its weekly limit for this domain. " if weekly else "Let's Encrypt allows no more attempts for now. ")+again
    if _NO_RECORD.search(text):
        return f"Let's Encrypt could not find the DNS record at {_provider().LABEL} in time. Try again."
    return ''

def _say_reason():
    """Why there is no certificate. NPM answers with everything certbot wrote, so only the reason is taken from it."""
    reason=API_REASON or _known_reason(_certificate_log())
    if reason:
        print('  '+reason);return
    lines=[line.strip() for line in API_ERROR.splitlines() if line.strip() and not _NOISE.search(line)]
    if lines or API_ERROR:print('  Reason: '+(lines[-1] if lines else API_ERROR.splitlines()[0])[:200])
    print('  Full log: mlsk logs nginx-proxy-manager')

def _set_account_email(client,email):
    """The e-mail of the NPM administrator account is the one NPM registers at Let's Encrypt.

    This NPM refuses `letsencrypt_email` in the request (HTTP 400, additional properties), so the
    account address is the only way to choose it.
    """
    client.request('/users/me',{'email':email},method='PUT')

def _issue(client,token):
    """Request the certificate; when Let's Encrypt refuses our contact address, ask for another one. True when it was issued."""
    account=email=getattr(client,'login',{}).get('identity') or catalogue.ADMIN_EMAIL
    changed=False
    try:
        for attempt in range(3):
            data={'provider':'letsencrypt','domain_names':[base.WILDCARD],
                  'meta':_provider().npm_certificate_meta(token)}
            issued=_request_certificate(client,data)
            data.clear()
            if issued or attempt==2 or not contact_rejected(API_ERROR+' '+_certificate_log()):
                return issued
            print()
            print(f"  Let's Encrypt did not accept the address {email}. It only checks that the domain of the address exists.")
            print('  Enter an address you own. It is used only for this registration and is not saved by melSanKel.')
            from setup_config import EMAIL_RE
            email=ask("Email for Let's Encrypt",key='letsencrypt_email',check=lambda v:None if EMAIL_RE.fullmatch(v) else 'enter an address such as name@example.org.')
            print()
            _set_account_email(client,email)
            changed=True
    finally:
        if changed:
            try:
                _set_account_email(client,account)
            except (OSError,RuntimeError,ValueError):
                print(f'  The NPM administrator address could not be set back to {account}. '
                      'melSanKel asks for the NPM login if it cannot sign in.')

def _leads_here():
    """Whether a device in this network finds the server by its domain. A router that holds the answer back is explained."""
    domain,address=catalogue.DOMAIN,catalogue.HOST
    while True:
        with Progress('Checking the domain') as progress:
            found,name=domain_address.wait(domain,address,domain_address.routers(catalogue.ROUTER))
            progress.clear()
        if not shared_domain.saved():name=domain  # every name below it leads here, so the domain says it better than the one that was tried
        if found==domain_address.OK:
            _status('',f'Checked with the DNS of your network: {name} leads to {address}','success')
            return
        if found==domain_address.UNKNOWN:
            _status('',f'It could not be checked whether {name} leads to this server, because no DNS server answers','warning')
            return
        if found==domain_address.MISSING:
            _status('',f'{name} does not lead to {address} yet','error')
            proxy.choose('Check again')
            continue
        _status('',f'Your router does not pass on the address of {name}','error')
        print('  Many routers block names that lead to a device at home (DNS rebind protection).')
        print(f'  In the router, add {domain} to the exceptions.')
        if proxy.choose('Done, check it','My router cannot do this')==2:
            print(f'  Then set the DNS server of your computer and phones to {address}.')
            print()
            return

def _set_address(token):
    """In a domain that is in use, every service has a record of its own."""
    if not shared_domain.saved():return _provider().set_address(catalogue.DOMAIN,catalogue.HOST,token)
    hosts=shared_domain.names(base.apps())
    problem=_provider().set_address(catalogue.DOMAIN,catalogue.HOST,token,names=hosts)
    if not problem:shared_domain.remember(base.ROOT,hosts)
    return problem

def step(client):
    """The token of the domain is entered once: the domain leads to this server, then the certificate is requested.
    The token only lives inside NPM afterwards."""
    ready=proxy.certificate_ready(client)
    routers=domain_address.routers(catalogue.ROUTER)
    if ready and domain_address.state(catalogue.DOMAIN,catalogue.HOST,routers) in (domain_address.OK,domain_address.UNKNOWN):return
    set_address=getattr(_provider(),'set_address',None)
    _intro()
    key='domain_token';leads=not set_address
    while True:
        token=ask(_provider().TOKEN_LABEL,secret=True,key=key,check=lambda v:'a token without line breaks is required.' if '\n' in v or '\r' in v else None)
        print()
        check=getattr(_provider(),'token_problem',None)
        problem=check(token,catalogue.DOMAIN) if check else ''
        try:
            if not problem and not leads:
                problem=_set_address(token)
                if not problem:
                    _leads_here();leads=True
            if not problem and (ready or _issue(client,token)):return
        finally:
            token=''
        if problem:_status('',problem,'error')
        else:_say_reason()
        proxy.choose('Enter the token again')
        ready=proxy.certificate_ready(client)
        if ready and leads:return
        key=None  # a prepared answer (--answers) did not work, so now it is typed
