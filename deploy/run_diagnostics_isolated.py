"""Execute only synthetic Linux ACL/WAL tests in a temporary ARM directory."""
import base64,json,subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parent
REMOTE='''import base64,json,subprocess,tempfile,pathlib,sys
files=json.loads(sys.stdin.read())
with tempfile.TemporaryDirectory(prefix='piano-diagnostics-test-') as directory:
 for name,data in files.items():pathlib.Path(directory,name).write_bytes(base64.b64decode(data))
 for test in ('test_diagnostics_chain.py',):
  result=subprocess.run(['/usr/bin/python3.11','-B',directory+'/'+test],capture_output=True,timeout=50)
  print(result.stdout.decode() if result.returncode==0 else 'ISOLATED_TEST_FAILED_NO_RAW_EXCEPTION')
  if result.returncode:sys.exit(result.returncode)
 print('EXACT_CLIENT_ARGV_FIXTURE_PASS')
'''
files={name:base64.b64encode((ROOT/name).read_bytes()).decode() for name in ('diagnostics_acl.py','test_diagnostics_linux.py','diagnostics_runtime.py','test_diagnostics_runtime.py','install_diagnostics_authorized.py','test_diagnostics_rollback.py')}
files['diagnostics_client.py']=base64.b64encode((ROOT/'diagnostics_client.py').read_bytes()).decode()
files['test_diagnostics_chain.py']=base64.b64encode((ROOT/'test_diagnostics_chain.py').read_bytes()).decode()
files['hermes_readonly.py']=base64.b64encode((ROOT.parent/'tools/hermes_readonly.py').read_bytes()).decode()
for name in ('readonly_api.py','readonly_config.py','readonly_store.py','readonly_projection.py'):
    files[name]=base64.b64encode((ROOT.parent/'server/app'/name).read_bytes()).decode()
command='sudo -n /usr/bin/python3.11 -B -c '+ __import__('shlex').quote(REMOTE)
r=subprocess.run(['C:/Windows/System32/OpenSSH/ssh.exe','-o','BatchMode=yes','-o','ConnectTimeout=15','arm-free',command],input=json.dumps(files).encode(),capture_output=True,timeout=70)
print(r.stdout.decode() if r.returncode==0 else 'ISOLATED_TEST_FAILED')
raise SystemExit(r.returncode)
