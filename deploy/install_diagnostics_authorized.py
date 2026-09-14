"""Fresh-only authorized ARM diagnostics install. Input reviewed files on stdin.
No admin/bootstrap/provider secrets. Rollback exact new objects and prior ACLs.
"""
import base64
import hashlib
import json
import os
from pathlib import Path
import pwd
import secrets
import subprocess
import sys
import time
import signal

def transaction_timeout(signum,frame):raise RuntimeError('TRANSACTION_DEADLINE')

BASE=Path('/opt/piano-diagnostics')
PRIVATE=Path('/root/.config/piano-diagnostics-install')
DATA=Path('/var/lib/piano-backend/data')
UNITS=Path('/etc/systemd/system')
NAMES=('piano-readonly','piano-toolhost','piano-sampler')
MODULES=('readonly_api.py','readonly_config.py','readonly_store.py','readonly_projection.py')
DROP=UNITS/'piano-backend.service.d/diagnostics-acl.conf'
created=[]
users=[]
acl_backup=None
started=False
acl_changed=False
stage='preflight'


def mark(value):
    global stage
    stage=value
    print(json.dumps({'stage':stage,'event':'entered'}),flush=True)


def observed(name, actual, expected):
    # Callers supply fixed names and booleans/integers only, never raw exceptions.
    if type(actual) not in (int,bool) or type(expected) not in (int,bool):
        raise RuntimeError('INTERNAL')
    print(json.dumps({'stage':stage,'check':name,'actual':actual,'expected':expected}),flush=True)
    if actual!=expected:raise RuntimeError('COMMAND_FAILED')




def run(argv,timeout=30):
    p=subprocess.run(argv,capture_output=True,timeout=timeout)
    if p.returncode:
        print(json.dumps({'stage':stage,'command_exit':p.returncode,'expected_exit':0}),flush=True)
        raise RuntimeError('COMMAND_FAILED')
    return p.stdout


def write(path,data,mode=0o644,uid=0,gid=0):
    path=Path(path)
    if path.exists():raise RuntimeError('EXISTS')
    with path.open('xb') as stream:stream.write(data)
    os.chmod(path,mode);os.chown(path,uid,gid);created.append(path)


def directory(path,mode=0o700,uid=0,gid=0):
    path=Path(path)
    path.mkdir(mode=mode);os.chown(path,uid,gid);created.append(path)


def main():
    global acl_backup,started,acl_changed
    resume=sys.argv[1:]==['--resume']
    if sys.argv[1:] and not resume:raise RuntimeError('PAYLOAD')
    if resume:
        mark('current_identity_audit')
        current=audit()
        if digest(current)!=RECOVERY_AUDIT_HASH:raise RuntimeError('PREEXISTING_ACL_POLICY')
    payload=json.loads(sys.stdin.read())
    files={key:base64.b64decode(value,validate=True) for key,value in payload.items()}
    expected=set(MODULES)|{'piano-readonly.service','diagnostics_runtime.py','diagnostics_acl.py','diagnostics_units.py','hermes_readonly.py'}
    if set(files)!=expected:raise RuntimeError('PAYLOAD')
    for name in (() if resume else NAMES):
        try:pwd.getpwnam(name)
        except KeyError:pass
        else:raise RuntimeError('USER_EXISTS')
    targets=[BASE,PRIVATE,DROP,Path('/etc/piano-readonly'),Path('/etc/piano-toolhost'),Path('/var/lib/piano-sampler'),Path('/run/piano-toolhost')]
    targets += [UNITS/(name+'.service') for name in NAMES]
    targets += [Path('/opt/piano-backend/server/app')/name for name in MODULES]
    if resume:targets.remove(PRIVATE)
    if any(p.exists() or p.is_symlink() for p in targets):raise RuntimeError('TARGET_EXISTS')
    if run(['systemctl','is-active','piano-backend']).strip()!=b'active':raise RuntimeError('BACKEND_NOT_ACTIVE')
    acl_paths=[str(DATA.parent),str(DATA),str(DATA/'piano.sqlite3')]
    acl_paths += [str(DATA/('piano.sqlite3'+suffix)) for suffix in ('-wal','-shm') if (DATA/('piano.sqlite3'+suffix)).exists()]
    acl_backup=run(['/usr/bin/getfacl','-pn',*acl_paths])
    # Exact original private policy, no unrelated ACL/defaults to clobber.
    for path in acl_paths:
        actual=run(['/usr/bin/getfacl','-cn',path]).decode().strip()
        expected='user::rwx\ngroup::---\nother::---' if Path(path).is_dir() else 'user::rw-\ngroup::---\nother::---'
        if actual!=expected:raise RuntimeError('PREEXISTING_ACL_POLICY')
    if resume:
        write(PRIVATE/'recovery-attestation.json',json.dumps({'audit':current,'sha256':RECOVERY_AUDIT_HASH}).encode(),0o600)
        write(PRIVATE/'recovery-intent.json',json.dumps({'files':{k:hashlib.sha256(v).hexdigest() for k,v in files.items()}}).encode(),0o600)
    else:
        directory(PRIVATE)
        write(PRIVATE/'before-acl.txt',acl_backup,0o600)
        write(PRIVATE/'intent.json',json.dumps({'files':{k:hashlib.sha256(v).hexdigest() for k,v in files.items()},'backend_was_active':True,'hermes_untouched':True}).encode(),0o600)
        for name in NAMES:
            run(['useradd','--system','--no-create-home','--shell','/sbin/nologin','--user-group',name]);users.append(name)
    ids={name:pwd.getpwnam(name) for name in NAMES}
    directory(BASE,0o755)
    for name in ('diagnostics_runtime.py','diagnostics_acl.py','diagnostics_units.py','hermes_readonly.py'):
        write(BASE/name,files[name])
    sys.path.insert(0,str(BASE))
    import diagnostics_units as units
    import diagnostics_acl
    for name in MODULES:write(Path('/opt/piano-backend/server/app')/name,files[name])
    directory('/etc/piano-readonly')
    directory('/etc/piano-toolhost',0o700,ids['piano-toolhost'].pw_uid,ids['piano-toolhost'].pw_gid)
    token=secrets.token_urlsafe(48)
    write('/etc/piano-toolhost/token',token.encode(),0o600,ids['piano-toolhost'].pw_uid,ids['piano-toolhost'].pw_gid)
    env='PIANO_READONLY_DEVICE_ID=pf0f5bd7685dc\nPIANO_READONLY_TOKEN_SHA256='+hashlib.sha256(token.encode()).hexdigest()+'\n'
    write('/etc/piano-readonly/readonly.env',env.encode(),0o600)
    del token,env
    write(BASE/'toolhost_entry.py',units.ENTRY.format(function='serve').encode())
    write(BASE/'sampler_entry.py',units.ENTRY.format(function='sample').encode())
    write(UNITS/'piano-readonly.service',files['piano-readonly.service'])
    write(UNITS/'piano-toolhost.service',units.TOOLHOST.encode())
    write(UNITS/'piano-sampler.service',units.SAMPLER.encode())
    if not DROP.parent.exists():directory(DROP.parent,0o755)
    write(DROP,units.DROPIN.encode())
    run(['systemd-analyze','verify',*[str(UNITS/(n+'.service')) for n in NAMES]])
    acl_changed=True
    diagnostics_acl.apply()
    run(['systemctl','daemon-reload'])
    started=True
    before=time.monotonic()
    run(['systemctl','restart','piano-backend'],45)
    downtime=time.monotonic()-before
    mark('start_toolhost')
    run(['systemctl','start','piano-toolhost'],30)
    mark('bridge_readiness')
    # Focused acceptance runs before sampler admission. No bearer read in probes.
    import urllib.request,urllib.error
    def status(url):
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url,timeout=5) as r:return r.status
        except urllib.error.HTTPError as e:
            code=e.code;e.close();return code
    for attempt in range(15):
        try:
            if status('http://127.0.0.1:9310/healthz')==200 and status('http://127.0.0.1:9311/readonly/v1/overview')==401:break
        except Exception:pass
        time.sleep(1)
    else:raise RuntimeError('READINESS')
    # Execute a credential-free client as the exact admitted UID/group.
    client=CLIENT
    def identity(name):
        p=ids[name]
        groups=[p.pw_gid]+([ids['piano-toolhost'].pw_gid] if name=='piano-sampler' else [])
        def drop():os.setgroups(groups);os.setgid(p.pw_gid);os.setuid(p.pw_uid)
        return drop
    mark('sampler_uid_client')
    client_run=subprocess.run([sys.executable,'-I','-B','-c',client],cwd='/',preexec_fn=identity('piano-sampler'),capture_output=True,timeout=20)
    if client_run.returncode:
        # The reviewed child prints only a fixed error schema. Never relay stderr.
        try:
            failure=json.loads(client_run.stdout)
            if type(failure) is dict and set(failure)<= {'client_failed','stage','category','errno'} and failure.get('client_failed') is True:
                if failure.get('stage') in {'import','overview','logs','output_schema'} and failure.get('category') in {'PermissionError','FileNotFoundError','ConnectionRefusedError','TimeoutError','ValueError','KeyError','ModuleNotFoundError','JSONDecodeError','ConnectionResetError','BrokenPipeError','INTERNAL'}:
                    if 'errno' not in failure or type(failure['errno']) is int:print(json.dumps(failure),flush=True)
        except (ValueError,UnicodeError):pass
    observed('sampler_client_exit',client_run.returncode,0)
    initial=json.loads(client_run.stdout)
    # OS checks use actual distinct UIDs and report booleans only, no DB content.
    access="import os,json;print(json.dumps({'db_r':os.access('/var/lib/piano-backend/data/piano.sqlite3',os.R_OK),'db_w':os.access('/var/lib/piano-backend/data/piano.sqlite3',os.W_OK),'dir_w':os.access('/var/lib/piano-backend/data',os.W_OK),'token_r':os.access('/etc/piano-toolhost/token',os.R_OK)}))"
    mark('identity_permissions')
    permissions={}
    for name in NAMES:
        r=subprocess.run([sys.executable,'-I','-B','-c',access],cwd='/',preexec_fn=identity(name),capture_output=True,timeout=5)
        observed(name+'_probe_exit',r.returncode,0)
        permissions[name]=json.loads(r.stdout)
        for key, value in permissions[name].items():
            expected=(key=='db_r' and name=='piano-readonly') or (key=='token_r' and name=='piano-toolhost')
            observed(name+'_'+key,value,expected)
    if permissions['piano-readonly']!={'db_r':True,'db_w':False,'dir_w':False,'token_r':False}:raise RuntimeError('BRIDGE_ACCESS')
    if permissions['piano-toolhost']!={'db_r':False,'db_w':False,'dir_w':False,'token_r':True}:raise RuntimeError('TOOLHOST_ACCESS')
    if permissions['piano-sampler']!={'db_r':False,'db_w':False,'dir_w':False,'token_r':False}:raise RuntimeError('SAMPLER_ACCESS')
    denied=subprocess.run([sys.executable,'-I','-B','-c',client],cwd='/',preexec_fn=identity('piano-toolhost'),capture_output=True,timeout=15)
    mark('unauthorized_peer')
    observed('rejected_client_nonzero',denied.returncode!=0,True)
    mark('arm_public_unauthenticated')
    observed('manifest_http_status',status('https://piano.ddou427.me/api/v1/device/update/manifest'),401)
    mark('service_acceptance')
    for service in ('nginx','cloudflared','hermes-gateway','piano-backend','piano-readonly','piano-toolhost'):
        if run(['systemctl','is-active',service]).strip()!=b'active':raise RuntimeError('SERVICE_ACCEPTANCE')
    run(['systemctl','start','--no-block','piano-sampler'])
    sample_path=Path('/var/lib/piano-sampler/samples.jsonl')
    for attempt in range(25):
        state=run(['systemctl','show','piano-sampler','-p','ActiveState','--value']).strip()
        result=run(['systemctl','show','piano-sampler','-p','Result','--value']).strip()
        if state not in (b'activating',b'active') or result!=b'success':raise RuntimeError('SAMPLER_SERVICE_FAILED')
        if sample_path.exists():
            s=sample_path.lstat()
            if sample_path.is_symlink() or s.st_uid!=ids['piano-sampler'].pw_uid or s.st_mode & 0o777!=0o600 or s.st_size>16384:raise RuntimeError('SAMPLER_OUTPUT_POLICY')
            lines=sample_path.read_text().splitlines()
            if lines:
                first=json.loads(lines[0])
                if first.get('success') is not True or first.get('device_id')!='pf0f5bd7685dc' or first.get('sample')!=0:raise RuntimeError('SAMPLER_FIRST_RECORD')
                break
        time.sleep(1)
    else:raise RuntimeError('SAMPLER_START_TIMEOUT')
    evidence={'installed':True,'backend_restart_command_seconds':round(downtime,3),'uids':{k:v.pw_uid for k,v in ids.items()},'sampling':'12 samples, 60 second interval, fixed single file','hermes_connected':False,'initial_sample':initial,'permissions':permissions,'unauthorized_peer_rejected':True,'health':200,'public_unauthenticated':401}
    write(PRIVATE/'installed.json',json.dumps(evidence).encode(),0o600)
    print(json.dumps(evidence))


def rollback():
    failures=[]
    if not created and not started and not acl_changed:
        print(json.dumps({'rollback_needed':False,'production_write':False}))
        return
    def report():
        print(json.dumps({'rollback_attempted':True,'manual_reconciliation_required':bool(failures or users),'failures':failures,'reserved_accounts':users}))
    if started:
        for name in reversed(NAMES):
            try:
                run(['systemctl','stop',name],20)
                if run(['systemctl','show',name,'-p','ActiveState','--value']).strip() not in (b'inactive',b'failed'):raise RuntimeError('STILL_ACTIVE')
            except Exception:failures.append('STOP_'+name)
        if failures:report();return
    # Quiesce writer before restoring defaults/current sidecars. Never remove files.
    if acl_changed:
        try:
            run(['systemctl','stop','piano-backend'],45)
            if run(['systemctl','show','piano-backend','-p','ActiveState','--value']).strip()!=b'inactive':raise RuntimeError('BACKEND_ACTIVE')
            if DROP in created:
                DROP.unlink();created.remove(DROP)
            run(['systemctl','daemon-reload'])
            import diagnostics_acl
            diagnostics_acl.restore(acl_backup)
        except Exception:
            failures.append('QUIESCE_OR_ACL_RESTORE');report();return
    # Preserve private audit intent and exact backups. Never remove device data.
    for path in reversed(created):
        if path==PRIVATE or PRIVATE in path.parents:continue
        try:
            if path.is_dir():path.rmdir()
            else:path.unlink()
        except Exception:failures.append('REMOVE_OBJECT')
    try:
        run(['systemctl','daemon-reload'])
        if started or acl_changed:run(['systemctl','restart','piano-backend'],45)
    except Exception:failures.append('RESTORE_BACKEND')
    # Keep accounts if generated state files remain; avoid recycled-UID ownership.
    # Reserved accounts/state require explicit reconciliation, never claim full rollback.
    print(json.dumps({'rollback_attempted':True,'manual_reconciliation_required':bool(failures or users),'failures':failures,'reserved_accounts':users}))


if __name__=='__main__':
    signal.signal(signal.SIGALRM,transaction_timeout)
    signal.alarm(240)
    try:
        main()
        signal.alarm(0)
    except Exception as exc:
        signal.alarm(0)  # rollback has its own bounded subprocess calls, reserve 300s
        allowed={'COMMAND_FAILED','EXISTS','USER_EXISTS','TARGET_EXISTS','BACKEND_NOT_ACTIVE','PREEXISTING_ACL_POLICY','PAYLOAD','READINESS','SAMPLER_CLIENT','BRIDGE_ACCESS','TOOLHOST_ACCESS','SAMPLER_ACCESS','PEER_NOT_REJECTED','PUBLIC_ACCEPTANCE','SERVICE_ACCEPTANCE','SAMPLER_SERVICE_FAILED','SAMPLER_OUTPUT_POLICY','SAMPLER_FIRST_RECORD','SAMPLER_START_TIMEOUT'}
        category=str(exc) if isinstance(exc,RuntimeError) and str(exc) in allowed else type(exc).__name__
        if category not in allowed and category not in {'TimeoutExpired','PermissionError','FileNotFoundError','ValueError','KeyError','OSError'}:category='INTERNAL'
        print(json.dumps({'installation_failed':True,'stage':stage,'category':category,'exit_code':1}))
        rollback()
        sys.exit(1)
