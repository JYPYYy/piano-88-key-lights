"""Install only fresh piano nginx objects, test before reload; no DNS writes."""
import hashlib
import json
import os
from pathlib import Path
import socket
import ssl
import stat
import subprocess
import sys

BASE=Path('/root/.config/piano-cloudflare')
TLS=BASE/'tls'
HOST='piano.ddou427.me'
DEST=Path('/etc/nginx/piano-origin')
CONF=Path('/etc/nginx/conf.d/piano-origin.conf')
CONFIG='''limit_req_zone $binary_remote_addr zone=piano_device:1m rate=120r/m;
server {
    listen 443 ssl http2;
    listen [::]:443 ssl http2;
    server_name piano.ddou427.me;
    ssl_certificate /etc/nginx/piano-origin/origin.crt;
    ssl_certificate_key /etc/nginx/piano-origin/origin.key;
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_client_certificate /etc/nginx/piano-origin/aop-ca.crt;
    ssl_verify_client on;
    ssl_verify_depth 1;
    if ($ssl_server_name != "piano.ddou427.me") { return 421; }
    if ($host != "piano.ddou427.me") { return 421; }
    if ($ssl_client_verify != SUCCESS) { return 403; }
    add_header Cache-Control "no-store" always;
    add_header X-Content-Type-Options "nosniff" always;
    client_max_body_size 64k;
    limit_req_status 429;
    access_log off;
    location /api/v1/device/ {
        limit_req zone=piano_device burst=30 nodelay;
        proxy_pass http://127.0.0.1:9310;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto https;
        proxy_set_header Cf-Access-Jwt-Assertion "";
        proxy_set_header Cookie "";
        proxy_read_timeout 60s;
        proxy_buffering off;
        proxy_cache off;
    }
    location / { return 404; }
}
'''

def run(args):
    p=subprocess.run(args,capture_output=True,timeout=30)
    if p.returncode: raise RuntimeError('COMMAND_FAILED_'+args[0])
    return p.stdout

def write(path,data,mode=0o600):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,mode)
    with os.fdopen(fd,'wb') as f: f.write(data);f.flush();os.fsync(f.fileno())

def http(port,path,client=True):
    # Local server chain is authenticated against this exact issued Origin certificate;
    # no insecure mode. Public edge trust remains system trust in external probes.
    ctx=ssl.create_default_context(cafile=str(TLS/'origin.crt'))
    ctx.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
    if client: ctx.load_cert_chain(str(TLS/'aop-client.crt'),str(TLS/'aop-client.key'))
    try:
        with socket.create_connection(('127.0.0.1',port),timeout=8) as raw:
            with ctx.wrap_socket(raw,server_hostname=HOST) as connection:
                connection.sendall(('GET '+path+' HTTP/1.1\r\nHost: '+HOST+'\r\nConnection: close\r\n\r\n').encode())
                data=connection.recv(8192)
                return int(data.split(b' ',2)[1])
    except ssl.SSLError: return 'TLS_REJECTED'

def main():
    os.umask(0o077)
    info=BASE.lstat()
    if os.geteuid()!=0 or info.st_uid!=0 or not stat.S_ISDIR(info.st_mode) or stat.S_IMODE(info.st_mode)!=0o700:
        raise RuntimeError('ROOT_STORAGE_REQUIRED')
    if os.path.lexists(CONF) or os.path.lexists(DEST): raise RuntimeError('EXISTING_OBJECT_STOP')
    # Private before-state excludes full nginx text from all output.
    original=run(['/usr/sbin/nginx','-T'])
    if HOST.encode() in original or b'zone=piano_device:' in original: raise RuntimeError('NGINX_NAME_CONFLICT')
    write(BASE/'nginx-before.txt',original)
    keypub=run(['/usr/bin/openssl','pkey','-in',str(TLS/'origin.key'),'-pubout'])
    certpub=run(['/usr/bin/openssl','x509','-in',str(TLS/'origin.crt'),'-pubkey','-noout'])
    if keypub!=certpub: raise RuntimeError('ORIGIN_KEY_MISMATCH')
    run(['/usr/bin/openssl','x509','-in',str(TLS/'origin.crt'),'-checkend','604800','-noout'])
    run(['/usr/bin/openssl','verify','-purpose','sslclient','-CAfile',str(TLS/'aop-ca.crt'),str(TLS/'aop-client.crt')])
    DEST.mkdir(mode=0o700)
    for name in ('origin.crt','origin.key','aop-ca.crt'):
        p=TLS/name; st=p.lstat()
        if st.st_uid!=0 or stat.S_IMODE(st.st_mode)!=0o600 or not stat.S_ISREG(st.st_mode): raise RuntimeError('TLS_PERMISSIONS')
        write(DEST/name,p.read_bytes())
    # Test exact candidate via independent localhost-only master before live include.
    staged=CONFIG.replace('listen 443 ssl http2;','listen 127.0.0.1:19443 ssl http2;').replace('    listen [::]:443 ssl http2;\n','')
    testconf=BASE/'nginx-candidate-test.conf'
    write(testconf,('pid '+str(BASE/'nginx-test.pid')+';\nerror_log '+str(BASE/'nginx-test-error.log')+';\nevents {}\nhttp {\n'+staged+'}\n').encode())
    run(['/usr/sbin/nginx','-t','-c',str(testconf)])
    run(['/usr/sbin/nginx','-c',str(testconf)])
    try:
        tests={p:http(19443,p) for p in ('/api/v1/device/update/manifest','/admin','/healthz','/unknown')}
        tests['no_client_certificate']=http(19443,'/api/v1/device/update/manifest',False)
        if tests['/api/v1/device/update/manifest']!=401 or any(tests[p]!=404 for p in ('/admin','/healthz','/unknown')) or tests['no_client_certificate'] not in (400,403,'TLS_REJECTED'):
            print(json.dumps({'candidate_tests':tests}));raise RuntimeError('CANDIDATE_HTTP_FAILED')
    finally:
        run(['/usr/sbin/nginx','-s','quit','-c',str(testconf)])
    if run(['/usr/sbin/nginx','-T'])!=original: raise RuntimeError('CONCURRENT_NGINX_CHANGE')
    write(BASE/'nginx-install-intent.json',json.dumps({'config':str(CONF),'sha256':hashlib.sha256(CONFIG.encode()).hexdigest(),
          'new_cert_directory':str(DEST),'rollback':'Remove only this exact config after hash check; nginx -t before reload. Keep private certificate evidence.'}).encode())
    write(CONF,CONFIG.encode(),0o644)
    # If syntax fails the running master is untouched; remove just our new include.
    try: run(['/usr/sbin/nginx','-t'])
    except Exception:
        if CONF.read_bytes()==CONFIG.encode(): CONF.unlink()
        raise
    try:
        run(['/usr/bin/systemctl','reload','nginx'])
        live={p:http(443,p) for p in ('/api/v1/device/update/manifest','/admin','/healthz','/unknown')}
        live['no_client_certificate']=http(443,'/api/v1/device/update/manifest',False)
        ok=live['/api/v1/device/update/manifest']==401 and all(live[p]==404 for p in ('/admin','/healthz','/unknown')) and live['no_client_certificate'] in (400,403,'TLS_REJECTED')
        evidence={'candidate_tests':tests,'live_origin_tests':live,'nginx_reload':True,'passed':ok}
        write(BASE/'nginx-result.json',json.dumps(evidence).encode())
        print(json.dumps(evidence))
        if not ok: raise RuntimeError('LIVE_ORIGIN_FAILED')
    except Exception:
        try:
            if CONF.read_bytes()!=CONFIG.encode(): raise RuntimeError('CONFIG_CONCURRENT_CHANGE')
            CONF.unlink();run(['/usr/sbin/nginx','-t']);run(['/usr/bin/systemctl','reload','nginx'])
            print(json.dumps({'own_include_removed':True,'rollback_reload_succeeded':True}))
        except Exception:
            print(json.dumps({'rollback_failed':True,'manual_reconciliation_required':True}))
        raise

if __name__=='__main__':
    try: main()
    except Exception as e:
        print(json.dumps({'error_type':type(e).__name__,'details':'suppressed'}));sys.exit(1)
