"""Read only fixed sampler output and service metadata; no credentials/DB read."""
import json
from pathlib import Path
import subprocess
import sys

REMOTE='''import json,subprocess,stat
from pathlib import Path
p=Path('/var/lib/piano-sampler/samples.jsonl')
rows=[]
if p.exists():
 if p.stat().st_size>16384:raise RuntimeError('OUTPUT_SIZE')
 for line in p.read_text().splitlines():
  item=json.loads(line)
  rows.append({k:item[k] for k in ('sample','observed_at','device_id','last_seen','max_log_id','page_count','success') if k in item})
metadata={}
for name in ('piano-backend','piano-readonly','piano-toolhost','piano-sampler','nginx','cloudflared','hermes-gateway'):
 r=subprocess.run(['systemctl','show',name,'-p','ActiveState','-p','SubState','-p','Result','-p','User'],capture_output=True,text=True)
 metadata[name]=r.stdout.splitlines()
permissions={}
for name in ('/etc/piano-toolhost','/etc/piano-toolhost/token','/etc/piano-readonly','/etc/piano-readonly/readonly.env','/var/lib/piano-backend/data/piano.sqlite3','/var/lib/piano-backend/data/piano.sqlite3-wal','/var/lib/piano-backend/data/piano.sqlite3-shm'):
 p=Path(name)
 if p.exists():
  s=p.stat();permissions[name]={'uid':s.st_uid,'gid':s.st_gid,'mode':oct(stat.S_IMODE(s.st_mode))}
print(json.dumps({'samples':rows,'services':metadata,'permissions':permissions}))
'''
import shlex
r=subprocess.run(['C:/Windows/System32/OpenSSH/ssh.exe','-o','BatchMode=yes','-o','ConnectTimeout=15','arm-free','sudo -n /usr/bin/python3.11 -B -c '+shlex.quote(REMOTE)],capture_output=True,timeout=25)
if r.returncode:print('SAMPLING_VERIFY_FAILED');sys.exit(1)
value=json.loads(r.stdout);print(json.dumps(value))
Path(__file__).resolve().parents[1].joinpath('.ai/evidence/diagnostics-sampling-20260909.json').write_text(json.dumps(value,indent=2)+'\n')
