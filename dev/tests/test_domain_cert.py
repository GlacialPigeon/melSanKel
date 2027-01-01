#!/usr/bin/env python3
"""No network: verify issuance payload, valid/expired cert handling, and no token leaks."""
import contextlib,datetime,io,sys
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'src'))
from cli import base as cli_base
from cli import kuma as cli_kuma
from cli import proxy as cli_proxy
import domain_address, plugins
letsencrypt = plugins.get('certificate_ways', 'letsencrypt')
from cli import services as cli_services
import kuma_api
import sys
import time
from _sample_config import sample_config
from unittest.mock import patch as config_patch
import plugins
# The domain leads to this server already; what happens before that: test_domain_address.py
patch.object(domain_address,'look',lambda domain,*_a,**_k:(domain_address.OK,domain)).start()
patch.object(plugins.get('providers','duckdns'),'set_address',lambda *_a,**_k:'').start()
with config_patch.object(cli_base,'load_setup',side_effect=lambda:sample_config()):
    cli_base.apply_runtime()
assert cli_base.WILDCARD=='*.test-lab.duckdns.org'
today=datetime.datetime.now(datetime.timezone.utc)
future=(today+datetime.timedelta(days=60)).isoformat()
past=(today-datetime.timedelta(days=2)).isoformat()
base={'provider':'letsencrypt','domain_names':[cli_base.WILDCARD],'expires_on':future,'id':5}
assert cli_proxy.valid_certificate(base)
assert not cli_proxy.valid_certificate({**base,'expires_on':past})
assert not cli_proxy.valid_certificate({**base,'provider':'other'})
class MockNpm:
    certs=[]
    posts=[]
    def authenticate(self): pass
    def request(self,path,data=None,timeout=40):
        if path=='/nginx/certificates' and data is None:return self.certs
        assert path=='/nginx/certificates'
        assert timeout>=600
        self.posts.append(data.copy())
        assert data['domain_names']==[cli_base.WILDCARD]
        assert data['meta']['dns_provider']=='duckdns'
        assert data['meta']['dns_challenge'] is True
        assert data['meta']['key_type']=='rsa'
        assert data['meta']['propagation_seconds']==120
        assert data['meta']['dns_provider_credentials']=='dns_duckdns_token=FAKE_TEST_SECRET\n'
        type(self).certs=[base]
        return base
with patch.object(cli_proxy,'Npm',MockNpm),patch('getpass.getpass',return_value='FAKE_TEST_SECRET'):
    b=io.StringIO()
    with contextlib.redirect_stdout(b): cli_proxy.domain_cert()
    assert 'FAKE_TEST_SECRET' not in b.getvalue()
    assert len(MockNpm.posts)==1
    with contextlib.redirect_stdout(b): cli_proxy.domain_cert()
    assert len(MockNpm.posts)==1, 'duplicate certificate should not be requested'
print('DUCKDNS TEST OK: wildcard, DNS-01 credential, single issuance, secret redaction')


# The certificate was not issued: the owner enters the token again or pauses, and nothing is requested twice.
def attempts(results,typed,*,late=False,tokens=('WRONG_SECRET','RIGHT_SECRET'),log=''):
    """`results`: what NPM answers to each request (an error or a certificate); `typed`: the answers to the menu."""
    left=list(results);sent=[];certs=[];tokens=list(tokens);typed=list(typed);keys=[]
    class Client:
        def authenticate(self):pass
        def request(self,path,data=None,timeout=40):
            if data is None:return certs
            sent.append(data['meta']['dns_provider_credentials'])
            result=left.pop(0)
            if isinstance(result,Exception):
                if late:certs.append(base)
                raise result
            certs.append(result);return result
    def menu(prompt=''):
        if not typed:raise EOFError
        value=typed.pop(0)
        if isinstance(value,BaseException):raise value
        return value
    def lookup(key,*,secret=False):
        keys.append(key);return None
    screen=io.StringIO();paused=False
    import answers
    with patch.object(cli_proxy,'Npm',Client),patch.object(letsencrypt,'_certificate_log',return_value=log),patch.object(answers,'lookup',lookup), \
         patch('getpass.getpass',lambda _p:tokens.pop(0)),patch('builtins.input',menu),patch.dict('os.environ',{'COLUMNS':'80','LC_ALL':'C.UTF-8'}),patch.object(letsencrypt.catalogue,'DOMAIN','test-lab.duckdns.org'), \
         contextlib.redirect_stdout(screen),contextlib.redirect_stderr(screen):
        try:cli_proxy._run_domain_cert(None)
        except cli_proxy.interaction.Paused:paused=True
    text=screen.getvalue()
    assert 'WRONG_SECRET' not in text and 'RIGHT_SECRET' not in text
    return text,sent,paused,keys

wrong=RuntimeError('NPM API /nginx/certificates HTTP 500');wrong.detail='The TXT update dns_duckdns_token=WRONG_SECRET was refused'
text,sent,paused,keys=attempts([wrong,base],['1'])
assert not paused and [s.strip()[-12:] for s in sent]==['WRONG_SECRET','RIGHT_SECRET']
assert '✗ The certificate was not issued' in text and '  Reason: The TXT update ' in text and '  Full log: mlsk logs nginx-proxy-manager\n' in text
assert '  [1] Enter the token again\n  [2] Pause installation\n' in text and f'✓ Certificate for {cli_base.WILDCARD} is ready' in text
assert 'ssh -L' not in text
assert keys==['domain_token'],'a prepared token that failed is not used again'
for typed in (['2'],[],[KeyboardInterrupt()]):
    try:text,sent,paused,_=attempts([wrong],typed)
    except EOFError:paused=True;sent=['x']   # cli.main.entry turns it into the same pause
    assert paused and len(sent)==1,typed
# NPM finished after the request had failed: found again, not requested a second time.
text,sent,paused,_=attempts([wrong],[],late=True)
assert not paused and len(sent)==1 and 'is ready' in text and 'not issued' not in text

# The reason in one sentence. The warnings are the real start of the answer on the Raspberry Pi; the texts below them are those of
# certbot-dns-duckdns 1.10.0, certbot 5 and Let's Encrypt.
WARNINGS='''Certbot failed:
/opt/certbot/lib/python3.13/site-packages/acme/crypto_util.py:80: CryptographyDeprecationWarning: DSA is deprecated and support will be removed in a future release. Use a more modern signature algorithm.
  dsa.DSAPrivateKey,
/opt/certbot/lib/python3.13/site-packages/certbot/crypto_util.py:25: CryptographyDeprecationWarning: DSA is deprecated and support will be removed in a future release. Use a more modern signature algorithm.
  from cryptography.hazmat.primitives.asymmetric.dsa import DSAPublicKey
Saving debug log to /tmp/letsencrypt-log/letsencrypt.log
'''
HELP='Ask for help or search for solutions at https://community.letsencrypt.org. See the logfile /tmp/letsencrypt-log/letsencrypt.log or re-run Certbot with -v for more details.\n'
def reason(detail,log='',tokens=('WRONG_SECRET',)):
    error=RuntimeError('NPM API /nginx/certificates HTTP 400');error.detail=detail
    text,_,paused,_=attempts([error],['2'],tokens=tokens,log=log)
    assert paused
    lines=text[text.index('not issued')+len('not issued'):text.index('  [1]')].strip('\n').splitlines()
    return ' '.join(line.strip() for line in lines)
KO='The TXT update "KO" for domain "abc" could not be set.\nRequest status code: test-lab.duckdns.org\nRequest response text: 200\n'
REFUSED='DuckDNS did not accept this token for test-lab.duckdns.org.'
LOGLINE='Full log: mlsk logs nginx-proxy-manager'
assert reason(WARNINGS+KO+HELP)==REFUSED
assert reason(WARNINGS+KO+HELP,tokens=('T',))==REFUSED,'a short token that is removed from the text does not hide the reason'
assert reason(WARNINGS[:300],log='noise\n'+KO)==REFUSED,'an answer that was cut off: the reason is in the log'
with patch.dict('os.environ',{'TZ':'Europe/Ljubljana'}):
    time.tzset()
    for stamp in ('2026-12-28 13:05:00 UTC','2026-12-28T13:05:00Z'):
        assert reason(WARNINGS+'An unexpected error occurred:\ntoo many certificates (5) already issued for this exact set of identifiers in the last 168h0m0s, retry after '+stamp+': see https://letsencrypt.org/docs/rate-limits/\n'+HELP) \
            =="Let's Encrypt has reached its weekly limit for this domain. Try again after 2026-12-28 14:05."
    assert reason('too many failed authorizations (5) for "test-lab.duckdns.org" in the last 1h0m0s, retry after 2026-12-28 13:05:00 UTC') \
        =="Let's Encrypt allows no more attempts for now. Try again after 2026-12-28 14:05."
time.tzset()
assert reason('urn:ietf:params:acme:error:rateLimited :: too many certificates already issued')=="Let's Encrypt has reached its weekly limit for this domain. Try again later."
for detail in ('Some challenges have failed.\n','No TXT record found at _acme-challenge.test-lab.duckdns.org','DNS problem: NXDOMAIN looking up TXT for _acme-challenge.test-lab.duckdns.org'):
    assert reason(WARNINGS+detail+'\n'+HELP)=="Let's Encrypt could not find the DNS record at DuckDNS in time. Try again.",detail
# An unknown reason is one line without the warnings; without any other line it is what NPM said about the request.
assert reason(WARNINGS+'issue resoling TXT record\n'+HELP)=='Reason: issue resoling TXT record '+LOGLINE
assert reason(WARNINGS)=='Reason: NPM API /nginx/certificates HTTP 400 '+LOGLINE
assert reason('')=='Reason: NPM API /nginx/certificates HTTP 400 '+LOGLINE
assert len(reason('x'*900))<300
print('CERTIFICATE RETRY TEST OK: token again, pause, prepared answers once, a late certificate')
# Verify proxy creation references existing public wildcard certificate.
from tempfile import TemporaryDirectory
from pathlib import Path
import json
with TemporaryDirectory() as d:
    directory=Path(d);(directory/'_lab').mkdir()
    (directory/'_lab/apps.json').write_text(json.dumps([{'slug':'mailpit','port':18001,'internal_port':8025,'scheme':'http','main':'app','hostnet':False,'hostname':'mail.test-lab.duckdns.org','routes':[]}]))
    state={'certs':[base], 'created':[]}
    class Api:
        def authenticate(self):pass
        def request(self,path,data=None,timeout=40):
            if path=='/nginx/certificates':return state['certs']
            if path=='/nginx/proxy-hosts':
                if data:
                    state['created'].append(data)
                    return {'meta':{'nginx_online':True}}
                return []
            raise AssertionError(path)
    with patch.object(cli_base,'ROOT',directory),patch.object(cli_proxy,'Npm',Api),patch.object(cli_base,'run') as run,patch.object(cli_base,'compose'):
        run.return_value.stdout='mlsk-mailpit\n'
        cli_proxy.proxy_sync()
        assert state['created'][0]['certificate_id']==base['id']
        assert state['created'][0]['domain_names']==['mail.test-lab.duckdns.org']
        assert state['created'][0]['ssl_forced'] is True
print('NPM PROXY TEST OK: cert ID and DuckDNS host used for HTTPS')

# A restored NPM account can have a different current password from its initial .env.
with TemporaryDirectory() as d:
    root=Path(d);(root/'nginx-proxy-manager').mkdir()
    (root/'nginx-proxy-manager/.env').write_text('HOST_PORT="18044"\nINITIAL_ADMIN_EMAIL="old@example.org"\nINITIAL_ADMIN_PASSWORD="old"\n')
    with patch.object(cli_base,'ROOT',root),patch.object(sys.stdin,'isatty',return_value=True), \
         patch.object(cli_proxy.Npm,'request',side_effect=[cli_proxy.NpmLoginRequired(),{'token':'PRIVATE_TOKEN'}]), \
         patch('builtins.input',return_value='current@example.org'),patch('getpass.getpass',return_value='PRIVATE_PASSWORD'), \
         patch.object(cli_base,'env_update') as saved:
        output=io.StringIO()
        with contextlib.redirect_stdout(output):cli_proxy.Npm().authenticate()
        assert saved.call_args.args[1]=={'INITIAL_ADMIN_EMAIL':'current@example.org','INITIAL_ADMIN_PASSWORD':'PRIVATE_PASSWORD'}
        assert 'PRIVATE_PASSWORD' not in output.getvalue() and 'PRIVATE_TOKEN' not in output.getvalue()
    # The two-step login: nothing to wait for, so it is said at once, with what helps.
    with patch.object(cli_base,'ROOT',root),patch.object(cli_proxy.Npm,'request',return_value={'requires_2fa':True,'challenge_token':'PRIVATE_TOKEN'}) as asked, \
         patch.object(cli_proxy.time,'sleep',side_effect=AssertionError('no waiting')):
        try:cli_proxy.Npm().authenticate()
        except cli_proxy.NpmTwoStep as refused:
            assert 'asks for a code at login' in str(refused) and 'Two-Factor Auth' in str(refused) and 'PRIVATE_TOKEN' not in str(refused)
            assert refused.commands==('mlsk repair proxy',) and asked.call_count==1
        else:raise AssertionError('a login that needs a code is no login')

from types import SimpleNamespace
values={'AUTOKUMA__KUMA__USERNAME':'operator','AUTOKUMA__KUMA__PASSWORD':'PRIVATE_PASSWORD'}
refused='{"ok": false, "step": "login", "message": "Incorrect username or password."}\n'
for returncode,reply,expected in [(0,'{"ok": true, "result": {}}\n',True),(0,refused,False),(1,'',False)]:
    with patch.object(cli_base,'compose',return_value=SimpleNamespace(returncode=returncode,stdout=reply,stderr='')) as request:
        assert cli_kuma.kuma_login_valid(values) is expected
        assert 'PRIVATE_PASSWORD' not in str(request.call_args.args)
        assert 'PRIVATE_PASSWORD' in request.call_args.kwargs['input']
# restored or earlier credentials are reused: no question, no new account
with patch.object(cli_kuma,'read_env',return_value=values),patch.object(cli_kuma,'kuma_login_valid',return_value=True), \
     patch.object(kuma_api,'configure',return_value={}) as configure, \
     patch.object(kuma_api,'need_setup',side_effect=AssertionError('no account must be created')), \
     patch.object(cli_services,'is_running',return_value=True),patch.object(cli_services,'start') as start, \
     patch('builtins.input',side_effect=AssertionError('valid restored credentials must be reused')):
    cli_kuma.kuma_setup();start.assert_called_once_with('autokuma');configure.assert_called_once()
# Kuma slow to answer a login: the saved password is not thrown away and the owner is not asked for it (found on a VM)
def run_setup(first,states):
    asked=[]
    with patch.object(cli_kuma,'read_env',return_value=values),patch.object(cli_kuma,'kuma_login_valid',return_value=first), \
         patch.object(cli_kuma,'kuma_login_state',side_effect=list(states)) as state,patch.object(time,'sleep') as sleep, \
         patch.object(kuma_api,'configure',return_value={}),patch.object(cli_services,'is_running',return_value=True), \
         patch.object(cli_services,'start'),patch.object(kuma_api,'need_setup',return_value=False), \
         patch.object(cli_kuma,'login_kuma',side_effect=lambda:asked.append('asked')),patch.object(sys.stdin,'isatty',return_value=True), \
         contextlib.redirect_stdout(io.StringIO()):
        try:cli_kuma.kuma_setup();error=None
        except RuntimeError as failure:error=str(failure)
    return asked,error,state.call_count,sleep.call_count
assert run_setup(False,['silent','ok'])==([],None,2,2)                        # answers on the second try
assert run_setup(False,['refused'])==(['asked'],None,1,1)                     # a wrong password: ask as before
asked,error,calls,pauses=run_setup(False,['silent','silent'])                  # still silent: stop, never ask
assert asked==[] and 'does not answer a login' in error and 'PRIVATE_PASSWORD' not in error and calls==2
with patch.object(cli_kuma,'read_env',return_value={}):
    assert cli_kuma._kuma_saved_login_recovers({}) is False                      # nothing saved: the old behaviour
print('ACCOUNT RECOVERY TEST OK: NPM current login, real Kuma acknowledgement, hidden secrets and restored credential reuse')
