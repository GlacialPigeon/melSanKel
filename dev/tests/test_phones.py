#!/usr/bin/env python3
"""Phone selection, the way back to it, real per-phone confirmation and no secret output."""
import tempfile
from pathlib import Path
from _shell_fixture import fixture,executable,terminal,REPO
with tempfile.TemporaryDirectory(prefix='melsankel-phones-') as name:
    root=Path(name);env=fixture(root);env.update(LC_ALL='C.UTF-8',COLUMNS='80');(root/'state/core.done').touch();(root/'stacks/ntfy').mkdir()
    (root/'stacks/ntfy/.env').write_text('NTFY_READER_USER="reader"\nNTFY_READER_PASSWORD="SECRET_TEST_ONLY"\nNTFY_ADMIN_USER="operator"\nNTFY_ADMIN_PASSWORD="SECRET_ADMIN_ONLY"\n')
    executable(root,'mlsk',f'if [[ "$1" == ntfy-test ]]; then echo sent >>"{root}/state/sent"; fi\n')
    command=['bash',str(REPO/'scripts/phones.sh'),str(root)]
    code,output=terminal(command,env,'4\n')
    again='\n  Continue with:\n\n    bash install.sh phones\n'
    assert code==0 and output.endswith(again) and not (root/'state/sent').exists(),output
    assert output.startswith('\nPHONES\n──────\n\n  At home a phone reaches your services by itself. Away from home it needs\n  Tailscale.\n'
                             '  Which phones do you want to connect?\n\n  [1] iPhone\n  [2] Android\n  [3] Both\n  [4] Not now\n\n'),output
    # The installation is finished: the end of the input leads back to the phones too, never to `continue`.
    code,output=terminal(command,env,'\x04')
    assert code==3 and output.endswith(again) and 'paused' not in output,output
    code,output=terminal(command,env,'3\n3\n')
    assert output.endswith(again) and 'install.sh continue' not in output,output
    assert '  3. Open this address:\n\n    https://vault.test-lab.duckdns.org\n\n  It also works on Wi-Fi. Turn Wi-Fi off once, to be sure that Tailscale works.\n\n  [1] It opens, continue\n  [2] It does not open\n  [3] Not now\n' in output,output
    assert code==3,output
    # Rule 12: an answer of "no" says what to look at and asks again, in the same place
    code,output=terminal(command,env,'1\n2\n2\n1\n2\n')
    assert output.count('  Check on the phone:\n    Tailscale is on and signed in with the same account\n    The phone has internet, over Wi-Fi or mobile data\n\n  [1] It opens')==2 and 'NTFY ON THE PHONE' in output,output
    code,output=terminal(command,env,'3\n1\n1\n1\n1\n')
    assert code==0 and '\n\n\n' not in output,output
    # What to do about silent hours stands below the phone it is for
    assert 'on Android also background activity' in output and '  3. In Settings > Users (Android: Manage users), add a user:\n' in output,output
    apple=output.index('Your iPhone is connected');android=output.index('Your Android phone is connected')
    assert apple<output.index('Allow ntfy in your Focus.')<android<output.index('Override Do Not Disturb'),output
    assert 'SECRET_TEST_ONLY' not in output and 'SECRET_ADMIN_ONLY' not in output
    # N6: phones get the reader, never the administrator, and both topics
    assert 'Username    reader' in output and 'operator' not in output
    assert 'lab-alerts' in output and 'lab-info' in output and 'ntfy (phones)' in output
    # The message did not arrive: it is sent again, and the iPhone that stays without it does not stop the Android phone
    sent=len((root/'state/sent').read_text().splitlines())
    code,output=terminal(command,env,'3\n1\n1\n2\n1\n2\n2\n1\n')
    assert code==3 and len((root/'state/sent').read_text().splitlines())==sent+2,output
    check=('  Check on the phone:\n    Tailscale is on\n    Default server is https://ntfy.test-lab.duckdns.org\n'
           '    User reader has the password from Vaultwarden, entry "ntfy (phones)"\n    You are subscribed to lab-alerts\n\n  [1] Send it again\n  [2] Skip this phone\n')
    assert output.count(check)==2 and output.index('arrive on your Android phone?')>output.rindex(check),output
    assert 'Your Android phone is connected' in output and output.endswith('\n\n  ! Your iPhone is not connected yet. When it is ready:\n\n    bash install.sh phones\n'),output
    code,output=terminal(command,env,'3\n1\n1\n2\n2\n2\n2\n')
    assert code==3 and '    You are subscribed to lab-alerts\n    The app may run in the background\n' in output,output
    assert 'Your iPhone and your Android phone are not connected yet. When they are ready:' in ' '.join(output.split()),output
    code,output=terminal(command,env,'1\n1\n1\n2\n1\n1\n')
    assert code==0 and output.endswith('  \u2713 Your iPhone is connected\n\n  A Focus can hold back critical alerts. Allow ntfy in your Focus.\n'),output
    # ntfy itself does not accept the message: the reason, and another try without starting again
    executable(root,'mlsk',f'if [[ -f "{root}/state/broken" ]]; then rm "{root}/state/broken"; echo "  no answer" >&2; exit 1; fi; echo sent >>"{root}/state/sent"\n')
    (root/'state/broken').touch()
    code,output=terminal(command,env,'1\n1\n1\n1\n1\n')
    assert code==0 and '  no answer\n\n  [1] Try again\n  [2] Not now\n' in output and 'Your iPhone is connected' in output,output
    # A second iPhone gets the whole way again: nothing is remembered about the first one
    code,output=terminal(command,env,'1\n1\n2\n')
    assert code==3 and 'TAILSCALE ON THE PHONE' in output and 'NTFY ON THE PHONE' in output and 'Android' not in output.partition('Choice')[2],output
    # The default server first: without it every topic needs `Use another server` and the address once more
    assert '  2. In Settings > Default server, enter:\n\n    https://ntfy.test-lab.duckdns.org\n\n  3. In Settings > Users, add a user:\n\n    Server      https://ntfy.test-lab.duckdns.org\n' in output,output
    assert '  4. Subscribe to these topics:\n\n    lab-alerts' in output,output
    code,output=terminal(command,env,'2\n1\n2\n')
    assert '  3. In Settings > Manage users, add a user:\n' in output,output
    assert sorted(path.name for path in (root/'state').iterdir())==['core.done','sent'] and not (root/'stacks/_lab').exists()
# A domain only for this network: the certificate comes before the address, and the DNS server is one of the things to check.
with tempfile.TemporaryDirectory(prefix='melsankel-phones-') as name:
    import setup_config
    from _sample_config import sample_config
    root=Path(name);env=fixture(root);env.update(LC_ALL='C.UTF-8',COLUMNS='80');(root/'state/core.done').touch()
    for outside,steps,first,last in (('none','1. Connect the phone to your Wi-Fi\n  2.','It uses your Wi-Fi, not a guest network','    The DNS server of your Wi-Fi is 192.0.2.20\n      Best: set it in your router, then turn Wi-Fi off and on\n      iPhone: Settings > Wi-Fi > (i) > Configure DNS > Manual\n      Android: Wi-Fi network > IP settings > Static > DNS 1\n'),
                                     ('tailscale','2. Allow the VPN and leave Tailscale on\n  3.','Tailscale is on and signed in with the same account','')):
        cfg=sample_config();cfg['domain']={'name':'office.home.arpa','provider':'lan'};cfg['access']={'outside':outside};cfg['notifications']={'channel':'telegram'}
        setup_config.save(Path(env['MLSK_CONFIG']),cfg,replace=True)
        code,output=terminal(['bash',str(REPO/'scripts/phones.sh'),str(root)],env,'1\n2\n3\n')
        assert ('A phone in your network needs the certificate and the DNS of this server.' in output)==(outside=='none'),output
        assert ('At home a phone needs the certificate and the DNS of this server. Away from home it needs Tailscale.' in ' '.join(output.split()))==(outside=='tailscale'),output
        number=3 if outside=='none' else 4
        assert f'  {steps} Install the certificate from http://192.0.2.20/certificate\n  {number}. Open this address:\n\n    https://vault.office.home.arpa\n' in output,output
        assert f'  Check on the phone:\n    {first}\n    The phone has internet, over Wi-Fi or mobile data\n    The certificate is installed and trusted\n{last}\n  [1] It opens' in output,output
print('PHONES TEST OK: optional selection, a way back to the phones, both confirmations and hidden credentials')
