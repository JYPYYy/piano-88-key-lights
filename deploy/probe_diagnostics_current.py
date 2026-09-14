"""Bounded read-only ARM metadata; no messages, secrets, or production DB reads."""
import json
import shlex
import subprocess
from pathlib import Path

REMOTE = r'''import json,subprocess,time,urllib.request
from pathlib import Path
out={'observed_at':int(time.time()),'services':{},'journal_classes':{}}
for name in ('piano-backend','piano-readonly','piano-toolhost','piano-sampler','nginx','cloudflared','hermes-gateway'):
 r=subprocess.run(['systemctl','show',name,'--property=LoadState,ActiveState,SubState,Result,User,MainPID,DropInPaths'],capture_output=True,text=True,timeout=5)
 out['services'][name]=dict(line.split('=',1) for line in r.stdout.splitlines() if '=' in line)
for name in ('piano-readonly','piano-toolhost','piano-sampler'):
 r=subprocess.run(['journalctl','-u',name,'--since','2026-09-09 06:20:00 UTC','--no-pager','-o','json','-n','40'],capture_output=True,text=True,timeout=5)
 events=[]
 for line in r.stdout.splitlines():
  try:
   row=json.loads(line)
   for category in ('Application startup complete','DIAGNOSTICS_FAILED','Main process exited','Started','Stopped','Permission denied'):
    if category in row.get('MESSAGE',''):events.append({'category':category,'timestamp_us':row.get('__REALTIME_TIMESTAMP')})
  except ValueError:pass
 out['journal_classes'][name]=events
p=Path('/home/opc/piano-build/HERMES_DIAG_HANDOFF_20260909/job-status.json')
if p.exists() and p.stat().st_size<=4096:
 value=json.loads(p.read_text())
 out['old_cli_job']={k:v for k,v in value.items() if k in ('exit_code','pid','started_at','finished_at','running') and type(v) in (int,bool)}
else:out['old_cli_job']={'bounded_status_available':False}
out['diagnostic_paths_present']={p:Path(p).exists() for p in ('/opt/piano-diagnostics','/run/piano-toolhost','/var/lib/piano-sampler/samples.jsonl')}
try:
 with urllib.request.build_opener(urllib.request.ProxyHandler({})).open('http://127.0.0.1:9310/healthz',timeout=5) as r:out['health']=r.status
except Exception:out['health']='UNAVAILABLE'
out['hermes_live_model_task']='NOT_QUERIED_AUTHENTICATION_AND_SESSION_BOUNDARY'
out['device_current_online']='UNKNOWN_NO_DEVICE_SAMPLING'
print(json.dumps(out))
'''

def main():
    result = subprocess.run(['C:/Windows/System32/OpenSSH/ssh.exe', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=15', 'arm-free', 'sudo -n /usr/bin/python3.11 -B -c ' + shlex.quote(REMOTE)], capture_output=True, timeout=65)
    if result.returncode:
        print('READONLY_PROBE_FAILED_NO_RAW_OUTPUT')
        return 1
    value = json.loads(result.stdout)
    path = Path(__file__).resolve().parents[1] / '.ai/evidence/diagnostics-current-20260909.json'
    path.write_text(json.dumps(value, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(value, indent=2))
    return 0

if __name__ == '__main__':
    raise SystemExit(main())
