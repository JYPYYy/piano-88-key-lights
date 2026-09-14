import json,shlex,subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
source=(ROOT/'deploy/diagnostics_identity_audit.py').read_text()+"\ntry:\n value=audit();print(json.dumps({'audit':value,'sha256':digest(value)}))\nexcept Exception as e:\n print(json.dumps({'audit_failed':True,'category':str(e) if type(e) is RuntimeError else type(e).__name__}));raise SystemExit(1)\n"
r=subprocess.run(['C:/Windows/System32/OpenSSH/ssh.exe','-o','BatchMode=yes','arm-free','sudo -n /usr/bin/python3.11 -B -c '+shlex.quote(source)],capture_output=True,timeout=90)
v=json.loads(r.stdout);print(json.dumps(v));(ROOT/'.ai/evidence/diagnostics-identity-audit-20260909.json').write_text(json.dumps(v,indent=2)+'\n');raise SystemExit(r.returncode)
