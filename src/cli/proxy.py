"""Nginx Proxy Manager: the HTTPS certificate and the proxy hosts."""
import datetime, json, re, subprocess, sys, time
import urllib.error, urllib.request
from datetime import timezone
from terminal_format import blank_line, columns, format_time, status as _status
from terminal_format import output as print, command_block as _commands, Progress, web_address
import catalogue
import plugins
from catalogue import read_env
import default_site
import domain_address
import devices
import interaction
from interaction import ask
import cli.registry as registry
import cli.base as base

def valid_le_certificate(cert):
    if cert.get('provider')!='letsencrypt' or base.WILDCARD not in cert.get('domain_names',[]):return False
    expiry=cert.get('expires_on')
    if not expiry:return False
    try:
        when=datetime.datetime.fromisoformat(expiry.replace('Z','+00:00'))
        if when.tzinfo is None:when=when.replace(tzinfo=timezone.utc)
        return when>datetime.datetime.now(timezone.utc)
    except ValueError:return False

def existing_wildcard(client):
    return next((x for x in client.request('/nginx/certificates') if valid_le_certificate(x)),None)

def certificate_end(client):
    """(when it expires, days left) of the certificate in the proxy, or None."""
    cert=existing_wildcard(client)
    if not cert:return None
    expiry=datetime.datetime.fromisoformat(cert['expires_on'].replace('Z','+00:00'))
    if expiry.tzinfo is None:expiry=expiry.replace(tzinfo=timezone.utc)
    return expiry,(expiry-datetime.datetime.now(timezone.utc)).days

def cert_check(quiet=False):
    """True while the certificate is valid. `quiet`: nothing is said about one that is all right (a continued installation)."""
    try:
        client=Npm();client.authenticate(timeout=12)
        found=certificate_end(client)
        if not found or found[1]<0:
            _status('','There is no valid certificate for '+base.WILDCARD+'. Get one with:','error');blank_line();_commands('bash install.sh continue')
            return False
        expiry,days=found
        if days>=30 and quiet:return True
        when=format_time(expiry)
        if days<30:
            _status('','The certificate ends soon and was not renewed yet. See why:','warning')
            blank_line();_commands('mlsk logs nginx-proxy-manager')
        else:_status('','The certificate is valid, it renews by itself','success')
        blank_line()
        columns([('For',base.WILDCARD),('Until',when+(f' (in {days} days)' if days>1 else ' (in 1 day)' if days==1 else ' (today)' if days==0 else ''))])
        return True
    except interaction.Paused:
        interaction.paused();sys.exit(3)
    except (OSError,ValueError,RuntimeError,KeyError,urllib.error.URLError):
        _status('','The certificate could not be checked, Nginx Proxy Manager does not answer. Look at:','warning');blank_line();_commands('mlsk doctor')
        return False

def _provider():
    """The domain provider plugin chosen at setup."""
    return plugins.get('providers',catalogue.PROVIDER)

def _certificate_intro():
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
        issued=bool(existing_wildcard(client))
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
    email=catalogue.ADMIN_EMAIL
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
                _set_account_email(client,catalogue.ADMIN_EMAIL)
            except (OSError,RuntimeError,ValueError):
                print(f'  The NPM administrator address could not be set back to {catalogue.ADMIN_EMAIL}. '
                      'melSanKel asks for the NPM login if it cannot sign in.')

def _certificate_ready(client):
    """Say so when the certificate is there already. NPM can also finish after our request has timed out."""
    if not existing_wildcard(client):return False
    _status('',f'Certificate for {base.WILDCARD} is ready','success')
    return True

def _choose(first,second=None):
    """1 for the first choice, 2 for the second one; the last choice pauses."""
    options=[first,*([second] if second else []),'Pause installation']
    print('\n'+''.join(f'  [{number}] {text}\n' for number,text in enumerate(options,1)))
    selected=int(interaction.choice(tuple(str(number) for number in range(1,len(options)+1))))
    if selected==len(options):raise interaction.Paused()
    print()
    return selected

def _leads_here():
    """Whether a device in this network finds the server by its domain. A router that holds the answer back is explained."""
    domain,address=catalogue.DOMAIN,catalogue.HOST
    while True:
        with Progress('Checking the domain') as progress:
            found=domain_address.wait(domain,address,domain_address.routers(catalogue.ROUTER))
            progress.clear()
        if found==domain_address.OK:
            _status('',f'{domain} leads to {address} in your network','success')
            return
        if found==domain_address.UNKNOWN:
            _status('',f'It could not be checked whether {domain} leads to this server, because no DNS server answers','warning')
            return
        if found==domain_address.MISSING:
            _status('',f'{domain} does not lead to {address} yet','error')
            _choose('Check again')
            continue
        _status('',f'Your router does not pass on the address of {domain}','error')
        print('  Many routers block names that lead to a device at home (DNS rebind protection).')
        print(f'  In the router, add {domain} to the exceptions.')
        if _choose('Done, check it','My router cannot do this')==2:
            print(f'  Then set the DNS server of your computer and phones to {address}.')
            print()
            return

def domain_cert():
    """The token of the domain is entered once: the domain leads to this server, then the certificate is requested.
    The token only lives inside NPM afterwards."""
    client=Npm();client.authenticate()
    ready=_certificate_ready(client)
    routers=domain_address.routers(catalogue.ROUTER)
    if ready and domain_address.state(catalogue.DOMAIN,catalogue.HOST,routers) in (domain_address.OK,domain_address.UNKNOWN):return
    set_address=getattr(_provider(),'set_address',None)
    _certificate_intro()
    key='domain_token';leads=not set_address
    while True:
        token=ask(_provider().TOKEN_LABEL,secret=True,key=key,check=lambda v:'a token without line breaks is required.' if '\n' in v or '\r' in v else None)
        print()
        check=getattr(_provider(),'token_problem',None)
        problem=check(token,catalogue.DOMAIN) if check else ''
        try:
            if not problem and not leads:
                problem=set_address(catalogue.DOMAIN,catalogue.HOST,token)
                if not problem:
                    _leads_here();leads=True
            if not problem and (ready or _issue(client,token)):return
        finally:
            token=''
        if problem:_status('',problem,'error')
        else:_say_reason()
        _choose('Enter the token again')
        ready=_certificate_ready(client)
        if ready and leads:return
        key=None  # a prepared answer (--answers) did not work, so now it is typed

def _api_message(error):
    """What NPM says about a refused request: its error message only, never the request, shortened."""
    try:
        message=str(json.load(error).get('error',{}).get('message',''))
    except (OSError,ValueError,AttributeError):
        return ''
    return message.strip()[:20000]

class NpmLoginRequired(RuntimeError):
    pass

class NpmTwoStep(RuntimeError):
    """The administrator turned on the two-step login. A program cannot type the code of a phone, so waiting changes nothing."""
    commands=('mlsk repair proxy',)
    def __init__(self):
        super().__init__('Nginx Proxy Manager asks for a code at login, so melSanKel cannot add addresses. Turn it off there: your name, Two-Factor Auth. Then:')

class Npm:
    def __init__(self):
        e=read_env(base.ROOT/'nginx-proxy-manager/.env');self.base=f'http://127.0.0.1:{e["HOST_PORT"]}/api';self.token=''
        self.login={'identity':e['INITIAL_ADMIN_EMAIL'],'secret':e['INITIAL_ADMIN_PASSWORD']}
    def request(self,path,data=None,method=None,content_type=None,timeout=40):
        headers={}
        if self.token:headers['Authorization']='Bearer '+self.token
        if data is not None:
            if not isinstance(data,bytes):data=json.dumps(data).encode();content_type='application/json'
            headers['Content-Type']=content_type
        req=urllib.request.Request(self.base+path,data=data,headers=headers,method=method)
        try:
            with urllib.request.urlopen(req,timeout=timeout) as r:return json.load(r)
        except urllib.error.HTTPError as ex:
            # Never echo an API response that could contain private credentials.
            if path=='/tokens' and ex.code in (400,401,403):
                raise NpmLoginRequired('NPM administrator credentials need to be updated.') from None
            error=RuntimeError('NPM API '+path+' HTTP '+str(ex.code))
            error.detail=_api_message(ex)
            raise error from None
    def authenticate(self,timeout=240,quiet=False):
        deadline=time.monotonic()+timeout
        changed=False
        while True:
            try:
                answer=self.request('/tokens',self.login)
                if answer.get('requires_2fa'):raise NpmTwoStep
                self.token=answer['token']
                if changed:base.env_update('nginx-proxy-manager',{'INITIAL_ADMIN_EMAIL':self.login['identity'],'INITIAL_ADMIN_PASSWORD':self.login['secret']})
                return
            except NpmTwoStep:raise
            except NpmLoginRequired:
                if not sys.stdin.isatty():
                    raise RuntimeError('NPM login needs attention. Update it in an interactive SSH terminal.') from None
                print('  Sign in using the current Nginx Proxy Manager administrator account.')
                email=ask('NPM administrator email')
                password=ask('NPM administrator password',secret=True,strip=False)
                self.login={'identity':email,'secret':password};changed=True
                deadline=time.monotonic()+timeout
            except (OSError,ValueError,RuntimeError,KeyError):
                if time.monotonic()>deadline:
                    if not quiet:
                        print('  NPM is unreachable. Check its service, then run:')
                        _commands('mlsk repair proxy')
                    raise RuntimeError('NPM could not be reached.') from None
                time.sleep(3)

def _nginx(*arguments):
    """Run nginx inside NPM without printing; its output appears only when it fails."""
    try:
        base.compose('nginx-proxy-manager','exec','-T','app','nginx',*arguments,capture_output=True,text=True)
    except subprocess.CalledProcessError as failure:
        detail=((failure.stderr or '')+(failure.stdout or '')).strip()
        raise RuntimeError('The nginx check of Nginx Proxy Manager failed:\n'+detail) from None

def unknown_addresses(client,certificate_id):
    """Unknown names answer with a real 404 (24.8). A cosmetic page never stops an installation (N1).

    A failure is written to the operations log only; the next `mlsk repair proxy` tries again and
    `mlsk doctor` and `mlsk selftest` show whether it worked.
    """
    try:
        _,errors=default_site.ensure(client.request,certificate_id,base.WILDCARD)
    except Exception as error:  # nothing here may end the installation
        errors=['unexpected '+error.__class__.__name__]
    for error in errors:
        base._operations_log('NPM: the answer for unknown addresses was not set ('+error+'). Run: mlsk repair proxy')
    return not errors

def app_registry_project(slug):
    import app_registry
    return app_registry.project_name(slug)

def proxy_sync(announce=False):
    """Create the missing HTTPS proxy hosts. Silent unless `announce` (the explicit commands)."""
    client=Npm();client.authenticate()
    certificate=existing_wildcard(client)
    if not certificate:
        base.abort('Complete the Let\'s Encrypt wildcard certificate setup:','bash install.sh continue')
    cid=certificate['id']
    proxies=client.request('/nginx/proxy-hosts');routes=[]
    live=set(base.run(['docker','ps','--format','{{.Names}}'],capture_output=True,text=True).stdout.splitlines())
    for a in base.apps():
        if a['port'] and ('mlsk-'+a['slug']+('' if a['main']=='app' else '-'+a['main'])) in live:
            target=base.HOST if a.get('hostnet') else a['slug']
            routes.append((a['hostname'],a['internal_port'],a['scheme'],a['slug'],target))
        for host,port,scheme,_ in a['routes']:
            if 'mlsk-'+a['slug'] not in live:continue
            if host=='cryptpad-sandbox.'+base.DOMAIN:target,internal='cryptpad',3001
            elif host=='bar-api.'+base.DOMAIN:target,internal='bar-assistant-api',8080
            elif host=='bar-search.'+base.DOMAIN:target,internal='bar-assistant-search',7700
            else:target,internal=base.HOST,port
            routes.append((host,internal,scheme,a['slug'],target))
    # User apps reuse this exact NPM client, wildcard certificate and proxy
    # creation path. Only running Compose services attached to mlsk_lab qualify.
    for user in base.apps():
        if user.get('always', False) or user.get('deployment') != 'deployed':
            continue
        if not user.get('integrations', {}).get('npm', False):
            continue
        if not user.get('hostname') or not user.get('internal_port') or not user.get('main'):
            continue
        containers = base.run(
            ['docker', 'ps', '-q', '--filter',
             'label=com.docker.compose.project='+app_registry_project(user['slug']),
             '--filter', 'label=com.docker.compose.service='+user['main']],
            capture_output=True, text=True).stdout.split()
        if len(containers) != 1:
            continue
        detail = json.loads(base.run(
            ['docker', 'inspect', '--format', '{{json .}}', containers[0]],
            capture_output=True, text=True).stdout)
        if 'mlsk_lab' not in (detail.get('NetworkSettings', {}).get('Networks') or {}):
            continue
        target = detail['Name'].lstrip('/')
        routes.append((user['hostname'], user['internal_port'], user['scheme'],
                       user['slug'], target))
    # A NAS or a printer of the person: nothing runs here, its own address is the target.
    routes+=[(devices.hostname(d,base.DOMAIN),d['port'],d['scheme'],d['slug'],d['host']) for d in devices.read(base.ROOT)]
    failures=[]
    for host,port,scheme,slug,target in routes:
        found=next((p for p in proxies if host in p.get('domain_names',[])),None)
        if found:continue  # Don't overwrite custom user overrides.
        # N9: without these nginx limits an upload to 1 MB (Vaultwarden attachments) and ends a connection after 60 s.
        extra='client_max_body_size 0;\nproxy_read_timeout 600s;\nproxy_send_timeout 600s;'
        data={'domain_names':[host],'forward_scheme':scheme,'forward_host':target,
              'forward_port':int(port),'certificate_id':cid,'ssl_forced':True,
              'hsts_enabled':False,'hsts_subdomains':False,'http2_support':True,
              # N10: block_exploits stays off; on a private network it adds little and can refuse WebDAV-style requests.
              'allow_websocket_upgrade':True,'block_exploits':False,
              'caching_enabled':False,'access_list_id':0,'advanced_config':extra,
              'locations':[],'meta':{}}
        try:
            result=client.request('/nginx/proxy-hosts',data)
            if result.get('meta',{}).get('nginx_online') is False:failures.append(host)
        except RuntimeError:failures.append(host)
    if failures:base.abort('Check NPM proxies: '+', '.join(failures),'mlsk repair proxy')
    unknown_addresses(client,cid)
    _nginx('-t')
    _nginx('-s','reload')
    if announce:
        _status('',f'HTTPS is set up for {len(routes)} addresses (certificate {base.WILDCARD})','success')

def _cert_check_args(q):
    q.add_argument('--quiet', action='store_true', help='print only what needs attention')

@registry.command('cert-check', setup=_cert_check_args, rows=[('ADVANCED', 940, 'mlsk cert-check', 'Show until when the HTTPS certificate is valid')])
def _run_cert_check(a):
    sys.exit(0 if cert_check(a.quiet) else 1)

@registry.command('domain-cert', internal=True)
def _run_domain_cert(a):
    try:domain_cert()
    except KeyboardInterrupt:raise interaction.Paused() from None
