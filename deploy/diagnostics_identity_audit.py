"""Current authorized identity audit, NOT historical creation attestation."""
import grp,hashlib,json,os,pwd,stat,subprocess,time
from pathlib import Path
EXPECTED={'piano-readonly':983,'piano-toolhost':982,'piano-sampler':981}
PRIVATE=Path('/root/.config/piano-diagnostics-install')

def audit():
    result={'basis':'current_user_authorized_reconciliation_not_historical_proof','identities':{},'owned_paths':[]}
    for name,uid in EXPECTED.items():
        p=pwd.getpwnam(name);g=grp.getgrgid(uid)
        groups=sorted(x.gr_name for x in grp.getgrall() if name in x.gr_mem)
        if (p.pw_uid,p.pw_gid,p.pw_shell,p.pw_dir,g.gr_name,groups)!=(uid,uid,'/sbin/nologin','/home/'+name,name,[]):raise RuntimeError('IDENTITY_DRIFT')
        if Path(p.pw_dir).exists():raise RuntimeError('HOME_EXISTS')
        result['identities'][name]={'uid':uid,'gid':uid,'home':p.pw_dir,'shell':p.pw_shell,'supplementary_groups':groups}
    for p in Path('/proc').iterdir():
        if p.name.isdigit():
            try:
                if p.stat().st_uid in EXPECTED.values():raise RuntimeError('IDENTITY_IN_USE')
            except FileNotFoundError:pass
    # Bounded metadata-only ownership scan on service/config/state/home roots.
    count=0
    deadline=time.monotonic()+45
    def walk_error(error):raise RuntimeError('AUDIT_TRAVERSAL_FAILED')
    for root in ('/opt','/etc','/var/lib','/run','/home'):
        s=Path(root).lstat()
        if not stat.S_ISDIR(s.st_mode) or s.st_uid in EXPECTED.values() or s.st_gid in EXPECTED.values():raise RuntimeError('AUDIT_ROOT_POLICY')
        for directory,dirs,files in os.walk(root,followlinks=False,onerror=walk_error):
            for name in dirs+files:
                count+=1
                if count>2000000 or time.monotonic()>deadline:raise RuntimeError('AUDIT_BUDGET')
                p=Path(directory)/name
                try:s=p.lstat()
                except FileNotFoundError:continue
                if s.st_uid in EXPECTED.values() or s.st_gid in EXPECTED.values():raise RuntimeError('OWNERSHIP_CONFLICT')
    for name in ('intent.json','before-acl.txt'):
        p=PRIVATE/name;s=p.lstat()
        if not stat.S_ISREG(s.st_mode) or s.st_uid!=0 or stat.S_IMODE(s.st_mode)!=0o600:raise RuntimeError('AUDIT_FILE_POLICY')
        result[name+'_sha256']=hashlib.sha256(p.read_bytes()).hexdigest()
    s=PRIVATE.lstat()
    if not stat.S_ISDIR(s.st_mode) or s.st_uid!=0 or stat.S_IMODE(s.st_mode)!=0o700:raise RuntimeError('AUDIT_PARENT_POLICY')
    return result

def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True).encode()).hexdigest()
