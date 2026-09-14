"""Root-only fixed ACL lifecycle helper, no arguments and no DB content access.
Installed as a backend ExecStartPre after StateDirectory setup. Never deletes WAL.
Default ACLs affect only this dedicated data directory. Main-file read mask makes
SQLite sidecars inherit a read-capable creation mode; isolate-test before use.
"""
import os
from pathlib import Path
import pwd
import stat
import subprocess
import sys

BASE = Path('/var/lib/piano-backend')
DATA = BASE / 'data'
DB = DATA / 'piano.sqlite3'


def apply(base=BASE, data=DATA, db=DB, backend_uid=None, bridge_uid=None):
    backend_uid = pwd.getpwnam('piano-backend').pw_uid if backend_uid is None else backend_uid
    bridge_uid = pwd.getpwnam('piano-readonly').pw_uid if bridge_uid is None else bridge_uid
    targets = [(base, True), (data, True), (db, False)]
    targets += [(Path(str(db) + suffix), False) for suffix in ('-wal', '-shm') if Path(str(db) + suffix).exists()]
    for path, directory in targets:
        s = path.lstat()
        if s.st_uid != backend_uid or stat.S_ISLNK(s.st_mode) or (stat.S_ISDIR(s.st_mode) != directory):
            raise ValueError('ACL_TARGET')
        if not directory and (not stat.S_ISREG(s.st_mode) or s.st_nlink != 1):
            raise ValueError('ACL_TARGET')
    for path, directory in targets:
        subprocess.run(['/usr/bin/setfacl', '-m', f'u:{bridge_uid}:'+('x' if directory else 'r'), str(path)], check=True, capture_output=True,timeout=5)
    subprocess.run(['/usr/bin/setfacl', '-m', f'd:u::rwx,d:u:{bridge_uid}:r-x,d:g::---,d:m::r-x,d:o::---', str(data)], check=True, capture_output=True,timeout=5)


def restore(snapshot, base=BASE, data=DATA, db=DB):
    """Caller MUST have stopped backend and readers. Restore ACL policy, not data.

    Missing sidecars are skipped; new sidecars take the original main DB ACL.
    This is valid only for the preflight-verified identical private file policy.
    """
    blocks = {}
    for block in snapshot.decode().split('\n\n'):
        lines = block.splitlines()
        headers = [line[8:] for line in lines if line.startswith('# file: ')]
        if headers:
            blocks[headers[0]] = '\n'.join(line for line in lines if line and not line.startswith('#')) + '\n'
    for path in (base, data, db, Path(str(db)+'-wal'), Path(str(db)+'-shm')):
        if not path.exists():
            if path in (base,data,db):raise ValueError('MISSING_CORE_PATH')
            continue
        if path.is_symlink():raise ValueError('SYMLINK')
        policy = blocks.get(str(path), blocks[str(db)])
        subprocess.run(['/usr/bin/setfacl','--set-file=-',str(path)],input=policy.encode(),check=True,capture_output=True,timeout=5)
        # --set-file removes old defaults when absent only with explicit -k.
        if path.is_dir() and 'default:' not in policy:
            subprocess.run(['/usr/bin/setfacl','-k',str(path)],check=True,capture_output=True,timeout=5)
        actual=subprocess.run(['/usr/bin/getfacl','-cn',str(path)],check=True,capture_output=True,timeout=5).stdout.decode()
        normalize=lambda text: sorted(line.strip() for line in text.splitlines() if line.strip())
        if normalize(actual)!=normalize(policy):raise ValueError('ACL_RESTORE_MISMATCH')


if __name__ == '__main__':
    try:
        if os.geteuid() != 0 or len(sys.argv) != 1:
            raise ValueError('IDENTITY')
        apply()
    except Exception:
        print('DIAGNOSTICS_ACL_FAILED')
        sys.exit(1)
