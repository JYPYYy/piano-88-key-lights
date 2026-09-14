"""Resume only verified piano staging after recorded successful rollback."""
import json
import os
import time
from piano_nginx_apply import BASE,TLS,DEST,CONF,CONFIG,run,write,http

def main():
    if os.geteuid()!=0 or os.path.lexists(CONF): raise RuntimeError('NOT_FRESH_INCLUDE')
    old=json.loads((BASE/'nginx-result.json').read_text())
    if old.get('passed') is not False or old['candidate_tests'].get('/api/v1/device/update/manifest')!=401:
        raise RuntimeError('UNEXPECTED_PRIOR_STATE')
    for name in ('origin.crt','origin.key','aop-ca.crt'):
        if (DEST/name).read_bytes()!=(TLS/name).read_bytes(): raise RuntimeError('STAGED_CERT_CHANGE')
    if run(['/usr/sbin/nginx','-T'])!=(BASE/'nginx-before.txt').read_bytes(): raise RuntimeError('NGINX_CHANGED')
    import hashlib
    intent=json.loads((BASE/'nginx-install-intent.json').read_text())
    if intent.get('config')!=str(CONF) or intent.get('sha256')!=hashlib.sha256(CONFIG.encode()).hexdigest():
        raise RuntimeError('TESTED_CONFIG_CHANGED')
    write(CONF,CONFIG.encode(),0o644)
    try:
        run(['/usr/sbin/nginx','-t']);run(['/usr/bin/systemctl','reload','nginx'])
        # systemctl reload submits SIGHUP; wait boundedly for the new certificate/worker.
        status=None
        for attempt in range(10):
            time.sleep(0.5)
            status=http(443,'/api/v1/device/update/manifest')
            if status==401: break
        live={p:http(443,p) for p in ('/api/v1/device/update/manifest','/admin','/healthz','/unknown')}
        live['no_client_certificate']=http(443,'/api/v1/device/update/manifest',False)
        ok=live['/api/v1/device/update/manifest']==401 and all(live[p]==404 for p in ('/admin','/healthz','/unknown')) and live['no_client_certificate'] in (400,403,'TLS_REJECTED')
        print(json.dumps({'live_origin_tests':live,'passed':ok,'bounded_readiness_attempts':attempt+1}))
        if not ok: raise RuntimeError('LIVE_ORIGIN_FAILED')
        write(BASE/'nginx-resume-result.json',json.dumps({'live_origin_tests':live,'passed':True}).encode())
    except Exception:
        try:
            if CONF.read_bytes()!=CONFIG.encode(): raise RuntimeError('CONFIG_CHANGED')
            CONF.unlink();run(['/usr/sbin/nginx','-t']);run(['/usr/bin/systemctl','reload','nginx'])
            print(json.dumps({'rollback_reload_succeeded':True}))
        except Exception: print(json.dumps({'rollback_failed':True}))
        raise
if __name__=='__main__':
    try: main()
    except Exception as e:
        print(json.dumps({'error_type':type(e).__name__,'details':'suppressed'}));raise SystemExit(1)
