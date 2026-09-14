"""Isolated Linux root test: synthetic DB only, numeric non-root identities.
No production paths/credentials/users touched. Temporary mount namespace exits.
"""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import diagnostics_acl

WRITER = '''import os,sqlite3,sys
os.setgroups([]);os.setgid(60001);os.setuid(60001)
c=sqlite3.connect(sys.argv[1]);c.execute('pragma journal_mode=wal');c.execute('create table if not exists sample(n integer)');c.execute('insert into sample values(1)');c.commit();print('READY',flush=True)
for line in sys.stdin:
 if line.strip()=='commit':
  c.execute('insert into sample values(2)');c.commit();print('COMMIT',flush=True)
 else: break
c.close()
'''
READER = '''import os,sqlite3,sys,subprocess
p=sys.argv[1];subprocess.run(['mount','--bind',p,p],check=True,capture_output=True);subprocess.run(['mount','-o','remount,bind,ro',p],check=True,capture_output=True)
os.setgroups([]);os.setgid(60002);os.setuid(60002)
c=sqlite3.connect('file:'+p+'/piano.sqlite3?mode=ro',uri=True);c.execute('pragma query_only=on');n=c.execute('select count(*) from sample').fetchone()[0]
assert n==int(sys.argv[2])
try:c.execute('insert into sample values(9)');raise AssertionError('WRITE_ALLOWED')
except sqlite3.OperationalError:pass
for name in ('piano.sqlite3','piano.sqlite3-wal','piano.sqlite3-shm'):
 assert not os.access(p+'/'+name,os.W_OK)
assert not os.access(p,os.W_OK)
print('READ_VISIBLE_WRITE_DENIED')
'''


def main():
    with tempfile.TemporaryDirectory(prefix='piano-acl-test-') as temp:
        root=Path(temp);os.chmod(root,0o711)
        base=root/'backend';data=base/'data';data.mkdir(parents=True)
        for p in (base,data):os.chown(p,60001,60001);os.chmod(p,0o700)
        db=data/'piano.sqlite3'
        c=sqlite3.connect(db);c.execute('create table sample(n integer)');c.commit();c.close()
        os.chown(db,60001,60001);os.chmod(db,0o600)
        snapshot=subprocess.run(['getfacl','-pn',str(base),str(data),str(db)],check=True,capture_output=True).stdout
        diagnostics_acl.apply(base,data,db,60001,60002)
        result=[]
        for cycle in range(2):
            # Match systemd resetting StateDirectory modes before ExecStartPre.
            os.chmod(base,0o700);os.chmod(data,0o700)
            diagnostics_acl.apply(base,data,db,60001,60002)
            p=subprocess.Popen([sys.executable,'-I','-B','-c',WRITER,str(db)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
            try:
                assert p.stdout.readline().strip()=='READY'
                for step in range(2):
                    if step:
                        p.stdin.write('commit\n');p.stdin.flush();assert p.stdout.readline().strip()=='COMMIT'
                    r=subprocess.run(['unshare','--mount','--propagation','private',sys.executable,'-I','-B','-c',READER,str(data),str(cycle*2+step+1)],capture_output=True,text=True,timeout=10)
                    assert r.returncode==0, 'ISOLATED_READER_FAILED'
                result.append('restart_recreate_live_commit_ro_mount_pass')
            finally:
                p.stdin.close();p.wait(timeout=10)
        # Writer fully stopped. Synthetic sidecars only: simulate new and missing
        # files across rollback, never delete or touch production SQLite sidecars.
        for suffix in ('-wal','-shm'):
            p=Path(str(db)+suffix)
            if not p.exists():p.write_bytes(b'')
            os.chown(p,60001,60001)
        diagnostics_acl.restore(snapshot,base,data,db)
        with_sidecars=subprocess.run(['getfacl','-pn',str(base),str(data),str(db),str(db)+'-wal',str(db)+'-shm'],check=True,capture_output=True).stdout
        Path(str(db)+'-wal').unlink()
        diagnostics_acl.apply(base,data,db,60001,60002)
        diagnostics_acl.restore(with_sidecars,base,data,db)
        print(json.dumps({'isolated_wal_acl':result,'rollback_new_missing_sidecars':'PASS','production_touched':False}))


if __name__=='__main__':
    try:main()
    except Exception:
        print('ISOLATED_DIAGNOSTICS_FAILED');sys.exit(1)
