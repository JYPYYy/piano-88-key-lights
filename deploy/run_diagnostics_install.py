"""Authorized module-only transfer in SSH stdin; prints sanitized installer result."""
import base64,json,shlex,subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
files={name:(ROOT/'server/app'/name).read_bytes() for name in ('readonly_api.py','readonly_config.py','readonly_store.py','readonly_projection.py')}
for name in ('diagnostics_runtime.py','diagnostics_acl.py','diagnostics_units.py'):
    files[name]=(ROOT/'deploy'/name).read_bytes()
files['hermes_readonly.py']=(ROOT/'tools/hermes_readonly.py').read_bytes()
files['piano-readonly.service']=(ROOT/'deploy/piano-readonly.service.candidate').read_bytes()
import sys
resume=sys.argv[1:]==['--resume']
if sys.argv[1:] and not resume:raise SystemExit('INVALID_MODE')
source=(ROOT/'deploy/diagnostics_client.py').read_text()+'\n'+(ROOT/'deploy/install_diagnostics_authorized.py').read_text()
if resume:
    evidence=json.loads((ROOT/'.ai/evidence/diagnostics-identity-audit-20260909.json').read_text())
    source=(ROOT/'deploy/diagnostics_identity_audit.py').read_text()+'\nRECOVERY_AUDIT_HASH='+repr(evidence['sha256'])+'\n'+source
command='sudo -n /usr/bin/python3.11 -B -c '+shlex.quote(source)+(' --resume' if resume else '')
try:
    r=subprocess.run(['C:/Windows/System32/OpenSSH/ssh.exe','-o','BatchMode=yes','-o','ConnectTimeout=15','arm-free',command],input=json.dumps({k:base64.b64encode(v).decode() for k,v in files.items()}).encode(),capture_output=True,timeout=900)
except subprocess.TimeoutExpired:
    value={'indeterminate_transport_loss':True,'automatic_retry_forbidden':True,'reconciliation_required':True}
    (ROOT/'.ai/evidence/diagnostics-recovery-transport-20260909.json').write_text(json.dumps(value)+'\n')
    print(json.dumps(value));raise SystemExit(2)
# Installer outputs fixed error codes and whitelisted metadata, never raw stderr.
lines=[]
for line in r.stdout.decode().splitlines():
    try:lines.append(json.loads(line))
    except ValueError:pass
print(json.dumps({'exit_code':r.returncode,'results':lines}))
(ROOT/('.ai/evidence/diagnostics-recovery-20260909.json' if resume else '.ai/evidence/diagnostics-install-20260909.json')).write_text(json.dumps({'exit_code':r.returncode,'results':lines},indent=2)+'\n')
raise SystemExit(r.returncode)
