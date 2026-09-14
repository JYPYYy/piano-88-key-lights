"""Install only project collaboration documents and helper via existing SSH.
No accounts, credentials, ports, services, schedules, model launches or WP1 edits.
Root-owned seed documents intentionally do NOT claim actor isolation is wired.
"""
import json
from pathlib import Path
import shlex
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
REMOTE = r'''
import datetime as dt,json,os,stat,tempfile,subprocess,sys
from pathlib import Path
payload=json.load(sys.stdin)
root=Path('/srv/piano-collaboration')
if root.exists():
 print(json.dumps({'result':'EXISTS_NOT_OVERWRITTEN'}));sys.exit(2)
root.mkdir(mode=0o755)
for actor in ('executor','supervisor'):
 (root/actor).mkdir(mode=0o755)
for name,content in payload.items():
 path=root/name
 with path.open('x',encoding='utf-8') as f:f.write(content)
 path.chmod(0o444)
# Real kernel negative permissions fixture: disjoint unprivileged numeric UIDs,
# not installed users and explicitly not the existing root Hermes identity.
results={}
with tempfile.TemporaryDirectory(prefix='piano-collab-permissions-',dir='/run') as tmp:
 base=Path(tmp);base.chmod(0o755)
 for actor,uid in (('executor',60011),('supervisor',60012)):
  d=base/actor;d.mkdir();os.chown(d,uid,uid);d.chmod(0o755)
  p=d/'document';p.write_text('SYNTHETIC_NON_SECRET');os.chown(p,uid,uid);p.chmod(0o644)
 for actor,uid in (('executor',60011),('supervisor',60012)):
  peer='supervisor' if actor=='executor' else 'executor'
  def drop(uid=uid):
   os.setgroups([]);os.setgid(uid);os.setuid(uid)
  code="""import os,sys
from pathlib import Path
own=Path(sys.argv[1]);peer=Path(sys.argv[2])
assert peer.read_text()=='SYNTHETIC_NON_SECRET'
with own.open('a') as f:f.write('_OWN_WRITE')
try:
 peer.open('a').close()
except PermissionError:pass
else:raise AssertionError('PEER_WRITE_ALLOWED')
try:peer.unlink()
except PermissionError:pass
else:raise AssertionError('PEER_UNLINK_ALLOWED')
"""
  # Reset contents as fixture administrator before each independent identity test.
  for a in ('executor','supervisor'):(base/a/'document').write_text('SYNTHETIC_NON_SECRET')
  result=subprocess.run(['/usr/bin/python3.11','-I','-B','-c',code,str(base/actor/'document'),str(base/peer/'document')],preexec_fn=drop,cwd='/',capture_output=True,timeout=10)
  results[actor+'_fixture_read_peer_write_own_deny_peer_write_unlink']=result.returncode==0
out={'observed_at':dt.datetime.now(dt.timezone.utc).isoformat(),'root':str(root),'documents_installed':True,'permissions_fixture':results,'live_actor_isolation':False,'hermes_started_by_this_run':False,'existing_wp1_execution_state':'UNKNOWN_NO_CANONICAL_TASK_STATUS','blocker':'Existing Hermes tools run as root; no independent restricted executor/supervisor authenticated channels configured. Need project-only non-root tool transport; do not reuse opc/root credentials in cloud automation.'}
(root/'installation-evidence.json').write_text(json.dumps(out,indent=2)+'\n');(root/'installation-evidence.json').chmod(0o444)
print(json.dumps(out))
'''


def main():
    sources = {
        'piano_collaboration.py': ROOT / 'tools/piano_collaboration.py',
        'test_piano_collaboration.py': ROOT / 'deploy/test_piano_collaboration.py',
        'protocol.md': ROOT / 'docs/collaboration/protocol.md',
        'executor/000001.md': ROOT / 'docs/collaboration/executor-status.md',
        'supervisor/000001.md': ROOT / 'docs/collaboration/supervisor-directives.md',
        'executor-status.md': ROOT / 'docs/collaboration/executor-status.md',
        'supervisor-directives.md': ROOT / 'docs/collaboration/supervisor-directives.md',
    }
    payload = {k: p.read_text(encoding='utf-8') for k,p in sources.items()}
    ssh = next(str(p) for p in (Path('C:/Windows/Sysnative/OpenSSH/ssh.exe'), Path('C:/Windows/System32/OpenSSH/ssh.exe')) if p.exists())
    command = [ssh,'-o','BatchMode=yes','-o','ConnectTimeout=15','arm-free','sudo -n /usr/bin/python3.11 -B -c '+shlex.quote(REMOTE)]
    result = subprocess.run(command,input=json.dumps(payload).encode(),capture_output=True,timeout=70)
    if result.returncode:
        print('COLLAB_INSTALL_STOPPED_NO_RAW_OUTPUT')
        return 1
    value = json.loads(result.stdout)
    (ROOT/'.ai/evidence/piano-collaboration-20260909.json').write_text(json.dumps(value,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(value,indent=2))
    return 0

if __name__ == '__main__':
    raise SystemExit(main())
