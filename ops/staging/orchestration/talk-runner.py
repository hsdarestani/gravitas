"""Control the locked host job. The browser never receives an SSH key or a host secret."""
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys

root = Path(__file__).resolve().parent
run = os.environ['GITHUB_RUN_ID']
if not re.fullmatch('[1-9][0-9]{0,19}', run):
    sys.exit('Invalid run')
passwords = [secrets.token_hex(32) for _ in range(2)]
host = (root / 'enable-talk.sh').read_text()
qa = (root / 'talk-qa.py').read_text()
script = host.replace('__QA_PYTHON__', qa).encode()
# Exactly this many bytes form the script. Authentication material is sent
# separately, after preflight, over stdin. It never forms part of a command.
command = ("sudo -n " if os.environ['LOGIN'] != 'root' else '') + (
    "/bin/bash -c 'set -eu; body=$(head -c " + str(len(script)) +
    "); exec /bin/bash -c \"$body\" talk " + run + "'")
private = Path(sys.argv[1])
ssh = ['ssh', '-F', '/dev/null', '-T', '-p', '22', '-i', str(private / 'key'),
       '-o', 'BatchMode=yes', '-o', 'IdentitiesOnly=yes', '-o', 'IdentityAgent=none',
       '-o', 'ConnectTimeout=10', '-o', 'StrictHostKeyChecking=yes',
       '-o', 'GlobalKnownHostsFile=/dev/null', '-o', 'UserKnownHostsFile='+str(private/'known_hosts'),
       os.environ['LOGIN']+'@'+os.environ['HOST'], command]
passed = sent = retired = verified = False
with subprocess.Popen(ssh, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
    try:
        proc.stdin.write(script)
        proc.stdin.flush()
        for raw in proc.stdout:
            line = raw.decode().strip()
            if line == 'QA_INPUT' and not sent:
                (private / 'key').unlink()
                proc.stdin.write((json.dumps(passwords)+'\n').encode())
                proc.stdin.flush()
                sent = True
            elif line.startswith('QA_READY ') and sent and not passed:
                ids = [int(x) for x in line.split()[1:]]
                if len(ids) != 2 or min(ids) <= 0 or ids[0] == ids[1]:
                    raise RuntimeError('invalid test pair')
                try:
                    result = subprocess.run(
                        [sys.argv[2], '-I', str(root / 'talk-ui.py')],
                        env={k: os.environ[k] for k in ('HOME','PATH','LANG') if k in os.environ},
                        input=json.dumps([run, ids, passwords]).encode(), timeout=290)
                    passed = result.returncode == 0
                except subprocess.TimeoutExpired:
                    passed = False
                proc.stdin.write(b'PASS\n' if passed else b'FAIL\n')
                proc.stdin.flush()
            else:
                print(line, flush=True)
                retired |= line == 'qa_access_retired'
                verified |= line == 'staging_talk_verified=a806203698d43b800951fdfb4a1bee651b147b30'
    finally:
        proc.stdin.close()
if proc.returncode or not (sent and passed and retired and verified):
    sys.exit('Protected Staging Talk acceptance incomplete')
