"""One bounded retrieval attempt, only three known non-secret build evidence files."""
import pathlib
import subprocess
root=pathlib.Path(__file__).resolve().parents[1]
out=root/'.tmp/research/p0-signing-validation-20260908'
ssh='C:/Windows/System32/OpenSSH/scp.exe'
remote='arm-free:piano-build/NON_RELEASE_PUBLIC_TEST_ONLY_20260908/'
cmd=[ssh,'-o','BatchMode=yes','-o','ConnectTimeout=10','-o','ServerAliveInterval=5','-o','ServerAliveCountMax=2']+[remote+n for n in ('build.log','size.log','artifact-sha256.txt')]+[str(out)]
try:
    result=subprocess.run(cmd,capture_output=True,text=True,timeout=60)
    summary=f'exit={result.returncode}\n'+result.stderr
except subprocess.TimeoutExpired:
    summary='BLOCKED: single bounded SCP attempt exceeded 60 seconds; Python terminated its direct client. No retry.\n'
(out/'retrieval-status.txt').write_text(summary)
print(summary)
