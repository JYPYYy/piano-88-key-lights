"""Isolated actual toolhost/wrapper/HTTP chain, no production DB or credentials."""
import json,os,socket,subprocess,sys,tempfile,threading,time
from pathlib import Path
from http.server import BaseHTTPRequestHandler,HTTPServer
import diagnostics_runtime as d
import hermes_readonly as h


def main():
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_GET(self):
            if self.path.endswith('overview'):
                value={'device_id':d.DEVICE,'server_time':1,'enabled':True,'last_seen':1,'last_seen_semantics':h.SEMANTICS,'status':{key:None for key in h.NUMBERS}}
            else:value={'device_id':d.DEVICE,'logs':[],'next_before_id':None,'filtered_count':0,'order':'id_desc','cursor_semantics':'exclusive_before_id'}
            body=json.dumps(value).encode();self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
    import sqlite3,hashlib,urllib.request,urllib.error
    reserve=socket.socket();reserve.bind(('127.0.0.1',0));port=reserve.getsockname()[1];reserve.close()
    with tempfile.TemporaryDirectory(prefix='piano-chain-',dir='/run') as tmp:
        root=Path(tmp);os.chmod(root,0o755)
        app=root/'app';app.mkdir();(app/'__init__.py').write_text('')
        for name in ('readonly_api.py','readonly_config.py','readonly_store.py','readonly_projection.py'):
            (app/name).write_bytes(Path(__file__).with_name(name).read_bytes())
        data=root/'data';data.mkdir();os.chown(data,984,984);os.chmod(data,0o700)
        db=data/'piano.sqlite3'
        writer=sqlite3.connect(db);writer.execute('pragma journal_mode=wal');writer.execute('create table devices(device_id text, enabled integer, last_seen integer, last_status text)');writer.execute('create table logs(id integer primary key, device_id text, ts integer, line text)');writer.execute('insert into devices values(?,1,1,?)',(d.DEVICE,'{}'));writer.execute('insert into logs values(1,?,1,?)',(d.DEVICE,'untrusted synthetic secret must be filtered'));writer.commit()
        for path in data.iterdir():os.chown(path,984,984);os.chmod(path,0o600)
        subprocess.run(['setfacl','-m','u:983:x',str(data)],check=True,capture_output=True)
        for path in data.iterdir():subprocess.run(['setfacl','-m','u:983:r',str(path)],check=True,capture_output=True)
        bridge_entry=root/'bridge.py';bridge_entry.write_text('import sys,os\nsys.path.insert(0,'+repr(tmp)+')\nos.environ.update('+repr({'PIANO_READONLY_ENABLED':'1','PIANO_READONLY_DB_PATH':str(db),'PIANO_READONLY_DEVICE_ID':d.DEVICE,'PIANO_READONLY_TOKEN_SHA256':hashlib.sha256(b'x'*64).hexdigest()})+')\nimport uvicorn\nuvicorn.run("app.readonly_api:app",host="127.0.0.1",port='+str(port)+',access_log=False)\n')
        bridge_unit='piano-bridge-fixture-'+str(os.getpid())
        subprocess.run(['systemd-run','--quiet','--collect','--unit='+bridge_unit,'-p','User=piano-readonly','-p','ProtectSystem=strict','-p','ReadOnlyPaths='+str(data),'-p','RuntimeMaxSec=30','/opt/piano-backend/server/.venv/bin/python','-I','-B',str(bridge_entry)],check=True,capture_output=True,timeout=10)
        for attempt in range(50):
            try:
                urllib.request.urlopen('http://127.0.0.1:'+str(port)+'/readonly/v1/overview',timeout=.3)
            except urllib.error.HTTPError as e:
                code=e.code;e.close()
                if code==401:break
            except Exception:pass
            time.sleep(.1)
        else:raise RuntimeError('BRIDGE_READINESS')
        run=root/'run';run.mkdir();os.chown(run,982,982);os.chmod(run,0o750)
        token=root/'token';token.write_text('x'*64);os.chown(token,982,982);os.chmod(token,0o600)
        source=Path(d.__file__).read_text().replace("'/run/piano-toolhost/diagnostics.sock'",repr(str(run/'socket'))).replace("'/etc/piano-toolhost/token'",repr(str(token)))
        (root/'diagnostics_runtime.py').write_text(source)
        (root/'hermes_readonly.py').write_text(Path(h.__file__).read_text().replace('http://127.0.0.1:9311/readonly/v1/',f'http://127.0.0.1:{port}/readonly/v1/'))
        def identity(uid,gid,groups):
            def drop():os.setgroups(groups);os.setgid(gid);os.setuid(uid)
            return drop
        # Match service's -I entrypoint and sandbox, only fixture paths/UIDs differ.
        entry=root/'entry.py';entry.write_text('import sys\nsys.path.insert(0,'+repr(tmp)+')\nimport diagnostics_runtime as d\nd.serve()\n')
        unit='piano-diagnostics-fixture-'+str(os.getpid())
        args=['systemd-run','--quiet','--collect','--unit='+unit,'--property=User=piano-toolhost','--property=Group=piano-toolhost','--property=UMask=0077','--property=NoNewPrivileges=yes','--property=ProtectSystem=strict','--property=ProtectHome=yes','--property=PrivateTmp=yes','--property=PrivateDevices=yes','--property=CapabilityBoundingSet=','--property=RestrictAddressFamilies=AF_UNIX AF_INET','--property=IPAddressDeny=any','--property=IPAddressAllow=localhost','--property=ReadWritePaths='+str(run),'--property=RuntimeMaxSec=30',sys.executable,'-I','-B',str(entry)]
        launch=subprocess.run(args,capture_output=True,timeout=10)
        if launch.returncode:raise RuntimeError('FIXTURE_UNIT_START')
        p=None
        try:
            for _ in range(50):
                if (run/'socket').exists():break
                time.sleep(.02)
            from diagnostics_client import CLIENT
            code=CLIENT.replace('/opt/piano-diagnostics',tmp)
            r=subprocess.run([sys.executable,'-I','-B','-c',code],cwd='/',preexec_fn=identity(981,981,[981,982]),capture_output=True,timeout=20)
            child=json.loads(r.stdout)
            if r.returncode:print(json.dumps(child))
            else:assert child=={'last_seen':1,'max_log_id':1}
            print(json.dumps({'isolated_chain_exit':r.returncode,'passed':r.returncode==0,'raw_stderr_suppressed':True}))
            if r.returncode:raise RuntimeError('CLIENT_EXIT')
        finally:
            subprocess.run(['systemctl','stop',unit],check=True,capture_output=True,timeout=10)
            subprocess.run(['systemctl','stop',bridge_unit],check=True,capture_output=True,timeout=10)
            writer.close()

if __name__=='__main__':
    try:main()
    except Exception as e:
        print(json.dumps({'failure_class':type(e).__name__}));sys.exit(1)
