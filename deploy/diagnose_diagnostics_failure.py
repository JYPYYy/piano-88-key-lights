"""Bounded metadata and classified diagnostics only; no raw journal/credentials."""
import json,subprocess,shlex
from pathlib import Path
REMOTE=r'''import json,subprocess,pwd,os,stat,urllib.request,urllib.error
from pathlib import Path
out={'accounts':{},'paths':{},'journal_classes':{}}
for name in ('piano-readonly','piano-toolhost','piano-sampler'):
 try:
  p=pwd.getpwnam(name);out['accounts'][name]={'uid':p.pw_uid,'gid':p.pw_gid,'home':p.pw_dir,'shell':p.pw_shell}
  r=subprocess.run(['pgrep','-u',str(p.pw_uid)],capture_output=True,text=True);out['accounts'][name]['processes']=r.stdout.splitlines()
 except KeyError:out['accounts'][name]={'missing':True}
for name in ('/opt/piano-diagnostics','/etc/piano-readonly','/etc/piano-toolhost','/run/piano-toolhost','/var/lib/piano-sampler','/root/.config/piano-diagnostics-install','/root/.config/piano-diagnostics-install/intent.json','/root/.config/piano-diagnostics-install/before-acl.txt'):
 p=Path(name)
 if p.exists():
  s=p.lstat();out['paths'][name]={'uid':s.st_uid,'gid':s.st_gid,'mode':oct(stat.S_IMODE(s.st_mode)),'directory':p.is_dir()}
 else:out['paths'][name]={'missing':True}
for name in ('piano-backend','piano-readonly','piano-toolhost','piano-sampler'):
 r=subprocess.run(['journalctl','-u',name,'--since','2026-09-09 06:20:00 UTC','--no-pager','-o','json','-n','80'],capture_output=True,text=True)
 classes=[]
 for line in r.stdout.splitlines():
  try:
   row=json.loads(line);message=row.get('MESSAGE','')
   for text in ('Permission denied','Failed at step','Failed to start','READONLY_CONFIG_INVALID','ModuleNotFoundError','No such file or directory','Started','Stopped','DIAGNOSTICS_FAILED','READONLY_TOOL','READONLY_STORE_UNAVAILABLE','Application startup complete','Uvicorn running','status=','code=','Main process exited'):
    if text in message:classes.append({'class':text,'timestamp_us':row.get('__REALTIME_TIMESTAMP')})
  except ValueError:pass
 out['journal_classes'][name]=classes
paths=['/var/lib/piano-backend','/var/lib/piano-backend/data']+[ '/var/lib/piano-backend/data/piano.sqlite3'+s for s in ('','-wal','-shm')]
r=subprocess.run(['getfacl','-cp',*paths],capture_output=True,text=True);out['acl_exit']=r.returncode;out['acl']=r.stdout.splitlines()
try:
 with urllib.request.urlopen('http://127.0.0.1:9310/healthz',timeout=5) as r:out['health']=r.status
except Exception:out['health']='FAILED'
print(json.dumps(out))
'''
r=subprocess.run(['C:/Windows/System32/OpenSSH/ssh.exe','-o','BatchMode=yes','arm-free','sudo -n /usr/bin/python3.11 -B -c '+shlex.quote(REMOTE)],capture_output=True,timeout=30)
if r.returncode:print('DIAGNOSE_FAILED');raise SystemExit(1)
data=json.loads(r.stdout);print(json.dumps(data,indent=2))
Path(__file__).resolve().parents[1].joinpath('.ai/evidence/diagnostics-failure-metadata-20260909.json').write_text(json.dumps(data,indent=2)+'\n')
