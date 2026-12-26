#!/usr/bin/env python3
"""Pi-hole must resolve public names; a network that blocks 9.9.9.9 switches it to its own DNS server (VM found)."""
import io
import struct
import sys
import tempfile
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
import dns_upstream as d

# --- the packets ---------------------------------------------------------------------------------------------------------------
query = d.build_query('pypi.org', 0x1234)
assert query[:2] == b'\x12\x34' and query.endswith(b'\x00\x00\x01\x00\x01') and b'\x04pypi\x03org\x00' in query
ok = struct.pack('!HHHHHH', 0x1234, 0x8180, 1, 1, 0, 0) + b'xxxx'
assert d.answered(ok, 0x1234)
assert not d.answered(ok, 0x4321), 'another identifier'
assert not d.answered(struct.pack('!HHHHHH', 0x1234, 0x8183, 1, 0, 0, 0), 0x1234), 'NXDOMAIN'
assert not d.answered(struct.pack('!HHHHHH', 0x1234, 0x8180, 1, 0, 0, 0), 0x1234), 'no answer'
assert not d.answered(struct.pack('!HHHHHH', 0x1234, 0x0100, 1, 1, 0, 0), 0x1234), 'a question, not a reply'
assert not d.answered(b'\x00', 0x1234)

# --- the servers of the network ------------------------------------------------------------------------------------------------
with tempfile.TemporaryDirectory() as tmp:
    stub = Path(tmp) / 'stub'
    real = Path(tmp) / 'real'
    stub.write_text('nameserver 127.0.0.53\noptions edns0\nsearch .\n')
    real.write_text('# comment\nnameserver 172.24.160.1\nnameserver fe80::1\nnameserver 172.24.160.1\nnameserver 10.0.0.2\n')
    assert d.host_resolvers((str(stub), str(real))) == ['172.24.160.1', '10.0.0.2']
    assert d.host_resolvers((str(stub),)) == []
    assert d.host_resolvers((str(Path(tmp) / 'missing'),)) == []

# --- the decision --------------------------------------------------------------------------------------------------------------
HOST = '172.24.160.75'


def world(*working):
    return lambda server, name=d.NAME, **kw: server in working


assert d.plan(HOST, ['9.9.9.9'], ['172.24.160.1'], world(HOST, '9.9.9.9')) == {'state': 'ok'}
assert d.plan(HOST, ['9.9.9.9'], ['172.24.160.1'], world('9.9.9.9')) == {'state': 'pihole'}
# the case of the VM: only the gateway answers, Pi-hole (which asks 9.9.9.9) does not
assert d.plan(HOST, ['9.9.9.9', '149.112.112.112'], ['172.24.160.1'], world('172.24.160.1')) == {'state': 'replace', 'servers': ['172.24.160.1']}
# the device itself is never a source (it would ask itself), and a server that does not answer is skipped
assert d.plan(HOST, ['9.9.9.9'], [HOST, '10.0.0.9', '10.0.0.2'], world('10.0.0.2')) == {'state': 'replace', 'servers': ['10.0.0.2']}
assert d.plan(HOST, ['9.9.9.9'], ['10.0.0.1', '10.0.0.2', '10.0.0.3'], world('10.0.0.1', '10.0.0.2', '10.0.0.3'))['servers'] == ['10.0.0.1', '10.0.0.2']
assert d.plan(HOST, ['9.9.9.9'], ['172.24.160.1'], world()) == {'state': 'none'}


# --- the commands --------------------------------------------------------------------------------------------------------------
def go(mode, working, resolvers, apply=None, later=None):
    """Run once. `later` is the set of working servers after the change was applied."""
    state = {'working': set(working)}
    can = lambda server, name=d.NAME, **kw: server in state['working']
    applied = []

    def do_apply(value):
        applied.append(value)
        if later is not None:
            state['working'] = set(later)
        return True if apply is None else apply

    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = d.run(mode, str(ROOT), can=can, resolvers=resolvers, upstreams=['9.9.9.9', '149.112.112.112'], host_ip=HOST, apply=do_apply)
    return code, out.getvalue() + err.getvalue(), applied


code, text, applied = go('repair', {HOST}, ['172.24.160.1'])
assert code == 0 and applied == [] and 'resolves public names' in text

code, text, applied = go('repair', {'172.24.160.1'}, ['172.24.160.1'], later={HOST, '172.24.160.1'})
assert code == 0 and applied == ['172.24.160.1'], (code, text, applied)
assert 'does not let Pi-hole reach 9.9.9.9, 149.112.112.112' in text and 'through 172.24.160.1' in text

code, text, applied = go('repair', {'172.24.160.1'}, ['172.24.160.1'], later={'172.24.160.1'})
assert code == 1 and applied == ['172.24.160.1'] and 'still does not resolve' in text and 'mlsk logs pihole' in text

code, text, applied = go('repair', {'172.24.160.1'}, ['172.24.160.1'], apply=False)
assert code == 1 and 'still does not resolve' in text

code, text, applied = go('repair', set(), ['172.24.160.1'])
assert code == 1 and applied == [] and 'No DNS server of this network' in text and 'bash install.sh continue' in text

code, text, applied = go('repair', {'9.9.9.9'}, [])
assert code == 1 and applied == [] and 'upstream servers do' in text

# step 6 changes nothing and tells the command
code, text, applied = go('check', {'172.24.160.1'}, ['172.24.160.1'])
assert code == 1 and applied == [], 'check must not change anything'
assert 'sudo mlsk config set dns.upstream 172.24.160.1' in text and 'bash install.sh continue' in text
code, text, applied = go('check', {HOST}, ['172.24.160.1'])
assert code == 0 and applied == []
assert d.main(['nonsense', 'x']) == 2 and d.main([]) == 2

# --- the names of the devices ------------------------------------------------------------------------------------------------------
assert d.build_query('1.2.0.192.in-addr.arpa', 1, d.PTR).endswith(b'\x04arpa\x00\x00\x0c\x00\x01')
NETWORK = {'host_ip': '192.168.50.13', 'gateway': '192.168.50.1', 'interface': 'eth0'}


def names(known, before='[]', back=True):
    """The values that were set, and whether it stayed on. `known`: the addresses that the router has a name for."""
    done, waited = [], []

    def can(server, name=d.NAME, *, kind=1, **kw):
        if kind == d.PTR:
            assert server == NETWORK['gateway'], 'only the router is asked for names'
            return name in {address + '.in-addr.arpa' for address in known}
        return back or done[-1] == '[]'

    def setting(*value):
        done.extend(value)
        return before
    return d.device_names(NETWORK, can=can, prefix=lambda *_: 24, setting=setting, sleep=waited.append), done, waited


assert names(['13.50.168.192']) == (True, ['["true,192.168.50.0/24,192.168.50.1"]'], [3])
assert names(['1.50.168.192'])[0], 'a router that knows only itself is asked too'
assert names([]) == (False, [], []), 'a router without names changes nothing'
assert names(['13.50.168.192'], before='[ "true,10.0.0.0/8,10.0.0.1" ]')[1] == [], 'what the person has set stays'
assert names(['13.50.168.192'], before='')[1] == [], 'Pi-hole did not answer'
result, done, waited = names(['13.50.168.192'], back=False)
assert (result, done[-1], len(waited)) == (False, '[]', 11), 'when Pi-hole does not come back, the setting goes'
asked = []
for mode, working in (('repair', {HOST}), ('check', {HOST})):
    with redirect_stdout(io.StringIO()):
        d.run(mode, str(ROOT), can=world(*working), resolvers=[], upstreams=['9.9.9.9'], host_ip=HOST, quiet=True, names=lambda: asked.append(mode))
assert asked == ['repair'], 'step 6 changes nothing'

# --- the scripts call it, in the right place -----------------------------------------------------------------------------------
core = (ROOT / 'scripts/dns-core.sh').read_text()
assert core.index('PYDNS\n# Pi-hole answers') < core.index('dns_upstream.py" repair') < core.index('complete dns-core')
cert = (ROOT / 'scripts/domain-cert.sh').read_text()
assert cert.index('dns_upstream.py" check') < cert.index('mlsk internal domain-cert')
print('DNS UPSTREAM OK: packets, servers of the network, decision, repair, check, scripts')
