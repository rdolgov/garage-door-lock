"""Configure a dedicated desktop-to-Pi identity for the authorized overnight task.

The existing password is prompted only for commissioning, never persisted.
The key is restricted to the observed desktop address, without forwarding or PTY.
"""
import getpass
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import subprocess
import sys

import paramiko
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, NoEncryption, PrivateFormat, PublicFormat

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from ops.deploy_reviewed_model import Remote


def main():
    directory=Path.home()/'.ssh';directory.mkdir(exist_ok=True)
    identity=directory/'garage_capture_ed25519'
    if not identity.exists():
        key=Ed25519PrivateKey.generate()
        with identity.open('xb') as stream:
            stream.write(key.private_bytes(Encoding.PEM,PrivateFormat.OpenSSH,NoEncryption()))
        if os.name=='nt':
            subprocess.run(['icacls',str(identity),'/inheritance:r','/grant:r',getpass.getuser()+':(R,W)'],
                           check=True,capture_output=True,text=True)
        else:identity.chmod(0o600)
        identity.with_suffix('.pub').write_bytes(key.public_key().public_bytes(Encoding.OpenSSH,PublicFormat.OpenSSH)+b' garage-capture-nightly-desktop\n')
    private=paramiko.Ed25519Key.from_private_key_file(str(identity))
    public=private.get_name()+' '+private.get_base64()
    remote=Remote('192.168.1.47','robot')
    try:
        source=remote.python("import json,os;print(json.dumps(os.environ['SSH_CONNECTION'].split()[0]))")
        if not ipaddress.ip_address(source).is_private:
            raise RuntimeError('Expected an existing LAN connection from this desktop.')
        entry='from="'+source+'",restrict '+public+' garage-capture-nightly-desktop'
        result=remote.python('ENTRY='+repr(entry)+'\nPUBLIC='+repr(public)+'\n'+r'''
from pathlib import Path
from datetime import datetime,timezone
import json,os
folder=Path.home()/'.ssh';folder.mkdir(mode=0o700,exist_ok=True)
path=folder/'authorized_keys';before=path.read_text() if path.exists() else ''
found=any(PUBLIC in line for line in before.splitlines())
if not found:
    if before:(folder/('authorized_keys.before-garage-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ'))).write_text(before)
    temporary=folder/'authorized_keys.garage-next'
    with temporary.open('x') as stream:stream.write(before+('' if not before or before.endswith('\n') else '\n')+ENTRY+'\n');stream.flush();os.fsync(stream.fileno())
    temporary.chmod(0o600);os.replace(temporary,path)
folder.chmod(0o700);path.chmod(0o600)
print(json.dumps({'added':not found,'existing_entries_preserved':True}))
''')
    finally:remote.close()
    # An explicit key-only connection must succeed; a password fallback cannot mask it.
    check=paramiko.SSHClient();check.load_host_keys(str(directory/'known_hosts'));check.set_missing_host_key_policy(paramiko.RejectPolicy())
    try:
        check.connect('192.168.1.47',username='robot',key_filename=str(identity),allow_agent=False,look_for_keys=False,timeout=10)
        _,stdout,stderr=check.exec_command('id -un',timeout=10)
        if stdout.read().decode().strip()!='robot':raise RuntimeError('Key-only remote identity verification failed.')
        sftp=check.open_sftp();sftp.stat('/var/lib/garage-capture/capture.sqlite3');sftp.close()
    finally:check.close()
    print(json.dumps({'verified_key_only':True,'identity':str(identity),'allowed_source':source,
                      'restrictions':'No port/agent/X11 forwarding, PTY or user rc. Exact desktop source address.',**result}))


if __name__=='__main__':main()
