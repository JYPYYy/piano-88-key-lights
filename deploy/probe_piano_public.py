"""Unauthenticated public HTTPS checks; system trust, no redirects or proxies."""
import json
from pathlib import Path
import urllib.request
import urllib.error

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None

def main():
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    checks=[]
    for path,expected in [('/api/v1/device/update/manifest',401),('/admin',404),('/admin/ui',404),
                           ('/healthz',404),('/unknown',404),('/api/v1/device/unknown',404)]:
        try:
            try: response=opener.open('https://piano.ddou427.me'+path,timeout=15)
            except urllib.error.HTTPError as error: response=error
            with response:
                body=response.read(65536).decode('utf-8',errors='replace')
                checks.append({'path':path,'http_status':response.status,'expected':expected,
                               'challenge':response.headers.get('cf-mitigated')=='challenge',
                               'content_type':response.headers.get('Content-Type'), 'body_length':len(body),
                               'known_denials':{s:s in body for s in ('Forbidden','forbidden','Access denied','1010','1020','1006','country','error code')},

                               'body_signals':{s:s.lower() in body.lower() for s in ('Just a moment','cloudflare','nginx','Attention Required','Sorry, you have been blocked')},

                               'server':response.headers.get('Server'),'no_store':'no-store' in response.headers.get('Cache-Control',''),
                               'cf_ray_present':bool(response.headers.get('CF-Ray'))})
        except Exception as error:
            checks.append({'path':path,'error_type':type(error).__name__,'expected':expected})
    result={'host':'piano.ddou427.me','system_tls_validation':True,'checks':checks,
            'passed':all(x.get('http_status')==x['expected'] for x in checks)}
    print(json.dumps(result,indent=2))
    root=Path(__file__).resolve().parents[1]
    if (root/'.ai/evidence').is_dir():
        (root/'.ai/evidence/piano-public-20260909.json').write_text(json.dumps(result,indent=2)+'\n')
    return 0 if result['passed'] else 2
if __name__=='__main__': raise SystemExit(main())
