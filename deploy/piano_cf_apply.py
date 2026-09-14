"""ARM root-only scoped Cloudflare provisioning. No secret response logging."""
import json
import os
from pathlib import Path
import stat
import sys
import time
import urllib.request
import urllib.error

BASE = Path('/root/.config/piano-cloudflare')
HOST = 'piano.ddou427.me'
EXPRESSION = 'http.host eq "piano.ddou427.me"'

class Stop(Exception):
    pass

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise Stop('REDIRECT_REJECTED')

def private_read(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or stat.S_IMODE(info.st_mode) != 0o600:
        raise Stop('PRIVATE_FILE_PERMISSIONS')
    return path.read_text()

def save(name, data):
    path = BASE / name
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w') as out:
        json.dump(data, out); out.flush(); os.fsync(out.fileno())
    directory_fd = os.open(BASE, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try: os.fsync(directory_fd)
    finally: os.close(directory_fd)
    return path

def main():
    info = BASE.lstat()
    if os.geteuid() != 0 or info.st_uid != 0 or not stat.S_ISDIR(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o700:
        raise Stop('ROOT_ONLY')
    token = private_read(BASE / 'maintenance.env').strip().split('=', 1)[1]
    state = json.loads(private_read(BASE / 'target-state.json'))
    if state['hostname'] != HOST:
        raise Stop('HOST_MISMATCH')
    zone = state['zone_id']
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    checks = []
    def api(method, path, data=None, acceptable=(200,201)):
        body = None if data is None else json.dumps(data).encode()
        req = urllib.request.Request('https://api.cloudflare.com/client/v4/' + path, data=body,
            method=method, headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'})
        try: response = opener.open(req, timeout=25)
        except urllib.error.HTTPError as error: response = error
        with response:
            payload = json.loads(response.read(2*1024*1024))
            codes = [e.get('code') for e in payload.get('errors',[])]
            checks.append({'method':method,'endpoint_kind':('zone' if path == prefix else 'dns_record' if '/dns_records/' in path else path.split('/')[-1]), 'http_status':response.status,'codes':codes})
            if response.status not in acceptable or (response.status in (200,201,202) and payload.get('success') is not True):
                save('api-rejection-'+str(time.time_ns())+'.json',{'method':method,'path':path,'response':payload})
                print(json.dumps({'checks':checks,'blocked':'CF_API_REJECTED'}),flush=True)
                raise Stop('CF_API_REJECTED')
            return payload.get('result'), response.status, codes
    prefix = 'zones/' + zone
    zone_info,_,_ = api('GET',prefix)
    if zone_info.get('name') != 'ddou427.me': raise Stop('ZONE_MISMATCH')
    if sys.argv[1] == 'strict':
        entry = prefix + '/rulesets/phases/http_config_settings/entrypoint'
        rulesets,_,_ = api('GET',prefix+'/rulesets')
        config = [r for r in rulesets if r.get('phase') == 'http_config_settings']
        if config: raise Stop('EXISTING_RULESET_REQUIRES_REVIEW')
        old,status,codes = api('GET',entry,acceptable=(200,404))
        if status != 404 or codes != [10003]: raise Stop('ENTRYPOINT_NOT_CONFIRMED_ABSENT')
        backup = save('strict-before-'+str(time.time_ns())+'.json', {'rulesets':rulesets,'entrypoint':None,'zone_ssl_unchanged':True})
        # Second read prevents writing from stale absence; creation never replaces an existing collection.
        fresh,_,_ = api('GET',prefix+'/rulesets')
        if fresh != rulesets: raise Stop('CONCURRENT_RULESET_CHANGE')
        rule = {'ref':'piano_strict_only','description':'Piano device hostname Full strict only',
                'expression':EXPRESSION,'action':'set_config','action_parameters':{'ssl':'strict'},'enabled':True}
        if os.path.lexists(BASE / 'strict-created.json'):
            raise Stop('ROLLBACK_RECORD_EXISTS_RECONCILE_ONLY')
        # Reserve a durable intent before mutation. Any uncertain POST outcome requires
        # read-only reconciliation; this marker deliberately forbids automatic retry.
        save('strict-write-intent.json', {'before':str(backup),'hostname':HOST,'action':'create_strict'})
        created,_,_ = api('POST',prefix+'/rulesets',{'name':'Piano hostname strict','kind':'zone',
                          'phase':'http_config_settings','rules':[rule]})
        rollback = save('strict-created.json',{'ruleset_id':created['id'],
                        'rule_ids':[r['id'] for r in created.get('rules',[])], 'before':str(backup),
                        'rollback':'Delete only recorded project rule; delete created entrypoint only after verifying no unrelated rules/concurrent changes.'})
        actual,_,_ = api('GET',entry)
        rules = actual.get('rules',[])
        if (actual.get('id') != created['id'] or len(rules)!=1 or
                rules[0].get('id') != created['rules'][0]['id'] or rules[0].get('action') != 'set_config' or
                rules[0].get('expression')!=EXPRESSION or rules[0].get('action_parameters')!={'ssl':'strict'} or not rules[0].get('enabled')):
            raise Stop('STRICT_READBACK_FAILED')
        print(json.dumps({'checks':checks,'hostname':HOST,'strict_rule_verified':True,'rule_count':1,
                          'rollback_private_path':str(rollback),'zone_ssl_not_modified':True}))
    elif sys.argv[1] == 'bic-disable':
        owned=json.loads(private_read(BASE/'strict-created.json'))
        endpoint=prefix+'/rulesets/phases/http_config_settings/entrypoint'
        before,_,_=api('GET',endpoint)
        if before.get('id')!=owned['ruleset_id']: raise Stop('RULESET_ID_CHANGED')
        matches=[r for r in before.get('rules',[]) if r.get('id') in owned['rule_ids']]
        if len(matches)!=1: raise Stop('OWNED_RULE_NOT_UNIQUE')
        rule=matches[0]
        if rule.get('expression')!=EXPRESSION or rule.get('action')!='set_config' or rule.get('enabled') is not True or rule.get('action_parameters',{}).get('ssl')!='strict':
            raise Stop('OWNED_RULE_SCOPE_CHANGED')
        if len(before.get('rules',[]))!=1: raise Stop('ADDITIONAL_RULES_REQUIRE_REVIEW')
        if 'bic' in rule.get('action_parameters',{}): raise Stop('BIC_ALREADY_CONFIGURED_RECONCILE')
                # Failed first PATCH was rejected400; require current state equals its saved pre-state.
        if before!=json.loads(private_read(BASE/'bic-before-1319.json')): raise Stop('REJECTED_PATCH_STATE_CHANGED')
        save('bic-before-1326.json',before)
        again,_,_=api('GET',endpoint)
        if again!=before: raise Stop('CONCURRENT_RULE_CHANGE')
        parameters=dict(rule['action_parameters']);parameters['bic']=False
        save('bic-intent-1326.json',{'rule_id':rule['id'],'ruleset_id':before['id'],'prior_parameters':rule['action_parameters'],'new_parameters':parameters})
        definition={k:v for k,v in rule.items() if k not in ('id','version','last_updated')}
        definition['action_parameters']=parameters
        api('PATCH',prefix+'/rulesets/'+before['id']+'/rules/'+rule['id'],definition)
        after,_,_=api('GET',endpoint)
        actual=after.get('rules',[])
        if len(actual)!=1 or any(actual[0].get(k)!=rule.get(k) for k in ('id','expression','action','enabled')) or actual[0].get('action_parameters')!=parameters:
            raise Stop('BIC_READBACK_FAILED')
        save('bic-after-1319.json',after)
        print(json.dumps({'checks':checks,'hostname':HOST,'strict_retained':True,'bic':False,'only_owned_rule_patched':True}))
    elif sys.argv[1] in ('dns-rollback','dns-rollback-1319'):
        suffix='-1319' if sys.argv[1].endswith('-1319') else ''
        saved=json.loads(private_read(BASE/('dns-created'+suffix+'.json')))['record']
        current,_,_=api('GET',prefix+'/dns_records/'+saved['id'])
        if any(current.get(k)!=saved.get(k) for k in ('id','name','type','content','proxied')):
            raise Stop('DNS_CONCURRENT_CHANGE_NO_DELETE')
        save('dns-rollback-intent'+suffix+'.json',{'record_id':saved['id'],'reason':'Public device request blocked by existing edge browser integrity policy'})
        api('DELETE',prefix+'/dns_records/'+saved['id'])
        rows,_,_=api('GET',prefix+'/dns_records?name='+HOST)
        if rows: raise Stop('DNS_ROLLBACK_READBACK_NOT_EMPTY')
        print(json.dumps({'checks':checks,'own_dns_removed':True,'exact_dns_empty':True,
                          'strict_aop_and_origin_preparation_retained':True}))
    elif sys.argv[1] == 'edge-diagnose':
        routes,_,_=api('GET',prefix+'/workers/routes')
        import fnmatch
        matched=[{'pattern':r.get('pattern'),'script_present':bool(r.get('script'))} for r in routes
                 if any(fnmatch.fnmatchcase(u,r.get('pattern','')) for u in (HOST+'/api/v1/device/update/manifest','https://'+HOST+'/api/v1/device/update/manifest'))]
        settings={}
        for setting in ('browser_check','security_level'):
            value,_,_=api('GET',prefix+'/settings/'+setting)
            settings[setting]=value.get('value')
        print(json.dumps({'checks':checks,'matching_worker_routes':matched,'settings':settings}))
    elif sys.argv[1] in ('dns-readback','dns-readback-1319'):
        suffix='-1319' if sys.argv[1].endswith('-1319') else ''
        saved=json.loads(private_read(BASE/('dns-created'+suffix+'.json')))['record']
        rows,_,_=api('GET',prefix+'/dns_records?name='+HOST)
        ok=len(rows)==1 and all(rows[0].get(k)==saved.get(k) for k in ('id','name','type','content','proxied')) and rows[0].get('proxied') is True
        print(json.dumps({'checks':checks,'dns_identity_verified':ok,'proxied':True,'hostname':HOST}))
        if not ok: raise Stop('DNS_READBACK_FAILED')
    elif sys.argv[1] in ('dns-create','dns-restore-1319'):
        restore=sys.argv[1]=='dns-restore-1319'
        suffix='-1319' if restore else ''
        import subprocess, ipaddress, ssl
        from piano_nginx_apply import http, CONF, CONFIG
        if CONF.read_bytes()!=CONFIG.encode(): raise Stop('NGINX_CONFIG_CHANGED')
        if json.loads(private_read(BASE/'nginx-resume-result.json')).get('passed') is not True:
            raise Stop('ORIGIN_NOT_VERIFIED')
        if http(443,'/api/v1/device/update/manifest')!=401 or http(443,'/admin')!=404 or http(443,'/api/v1/device/update/manifest',False) not in (400,403,'TLS_REJECTED'):
            raise Stop('LIVE_ORIGIN_GATE_FAILED')
        uploaded=json.loads(private_read(BASE/'aop-upload-created.json'))
        aop,_,_=api('GET',prefix+'/origin_tls_client_auth/hostnames/'+HOST)
        if aop.get('enabled') is not True or aop.get('cert_id')!=uploaded['certificate_id'] or aop.get('status')!='active' or aop.get('cert_status')!='active':
            raise Stop('AOP_NOT_ACTIVE')
        strict,_,_=api('GET',prefix+'/rulesets/phases/http_config_settings/entrypoint')
        rows=strict.get('rules',[])
        if len(rows)!=1 or rows[0].get('expression')!=EXPRESSION or rows[0].get('action_parameters')!=({'ssl':'strict','bic':False} if restore else {'ssl':'strict'}) or not rows[0].get('enabled'):
            raise Stop('STRICT_NOT_VERIFIED')
        dns,_,_=api('GET',prefix+'/dns_records?name='+HOST)
        if dns: raise Stop('DNS_NOT_ABSENT')
        # Oracle IMDS public IPv4, unauthenticated link-local metadata, no CF credentials attached.
        metadata=urllib.request.Request('http://169.254.169.254/opc/v2/vnics/',headers={'Authorization':'Bearer Oracle'})
        with opener.open(metadata,timeout=5) as response: vnics=json.loads(response.read(65536))
        candidates=[v.get('publicIp') for v in vnics if v.get('publicIp')]
        if not candidates:
            # Same ARM egress address, official unauthenticated diagnostic endpoint.
            with opener.open('https://www.cloudflare.com/cdn-cgi/trace',timeout=10) as response:
                trace=response.read(8192).decode()
            candidates=[line[3:] for line in trace.splitlines() if line.startswith('ip=')]
        if len(candidates)!=1: raise Stop('ORIGIN_PUBLIC_IP_UNRESOLVED')
        address=ipaddress.ip_address(candidates[0])
        if address.version!=4 or not address.is_global: raise Stop('ORIGIN_PUBLIC_IP_INVALID')
        import socket
        context=ssl.create_default_context(cafile=str(BASE/'tls/origin.crt'))
        context.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
        with socket.create_connection((str(address),443),timeout=8) as raw:
            with context.wrap_socket(raw,server_hostname=HOST) as conn:
                conn.sendall(('GET /api/v1/device/update/manifest HTTP/1.1\r\nHost: '+HOST+'\r\nConnection: close\r\n\r\n').encode())
                denied=conn.recv(8192)
        if int(denied.split(b' ',2)[1]) not in (400,403): raise Stop('PUBLIC_ORIGIN_BYPASS_NOT_REJECTED')
        save('dns-before'+suffix+'.json',{'records':[],'origin_ipv4':str(address),'public_origin_exact_cert_no_client_rejected':True})
        fresh,_,_=api('GET',prefix+'/dns_records?name='+HOST)
        if fresh: raise Stop('CONCURRENT_DNS_CHANGE')
        save('dns-create-intent'+suffix+'.json',{'hostname':HOST,'origin_ipv4':str(address),'proxied':True})
        record,_,_=api('POST',prefix+'/dns_records',{'type':'A','name':HOST,'content':str(address),'ttl':1,'proxied':True,
                       'comment':'Piano device-only strict AOP origin'})
        save('dns-created'+suffix+'.json',{'record':record,'rollback':'DELETE only this recorded DNS record after identity check'})
        print(json.dumps({'checks':checks,'dns_created':True,'hostname':HOST,'proxied':record.get('proxied'),'ttl':record.get('ttl')}))
    elif sys.argv[1] == 'origin-create':
        import subprocess
        os.umask(0o077)
        materials = BASE/'tls'
        private_read(BASE/'aop-upload-created.json')
        if any(os.path.lexists(materials/x) for x in ('origin.key','origin.csr','origin.crt')):
            raise Stop('ORIGIN_MATERIAL_EXISTS_RECONCILE_ONLY')
        command = ['/usr/bin/openssl','req','-new','-newkey','rsa:3072','-nodes','-keyout','origin.key',
                   '-out','origin.csr','-subj','/CN='+HOST,'-addext','subjectAltName=DNS:'+HOST]
        result = subprocess.run(command,cwd=materials,capture_output=True,timeout=90)
        if result.returncode: raise Stop('ORIGIN_CSR_FAILED')
        private_read(materials/'origin.key')
        save('origin-create-intent.json',{'hostname':HOST,'days':90})
        certificate,_,_ = api('POST','certificates',{'csr':private_read(materials/'origin.csr'),
                            'hostnames':[HOST],'request_type':'origin-rsa','requested_validity':90})
        save('origin-created.json',certificate)
        if certificate.get('hostnames') != [HOST]: raise Stop('ORIGIN_HOST_MISMATCH')
        fd=os.open(materials/'origin.crt',os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'w') as out: out.write(certificate['certificate']);out.flush();os.fsync(out.fileno())
        result = subprocess.run(['/usr/bin/openssl','x509','-in','origin.crt','-noout','-checkhost',HOST],cwd=materials,capture_output=True)
        if result.returncode: raise Stop('ORIGIN_SAN_REJECTED')
        print(json.dumps({'checks':checks,'origin_created':True,'days':90,'server_private_key_never_uploaded':True}))
    elif sys.argv[1] == 'aop-bind':
        uploaded = json.loads(private_read(BASE/'aop-upload-created.json'))
        current,status,codes = api('GET',prefix+'/origin_tls_client_auth/hostnames/'+HOST,acceptable=(200,404))
        if status!=404 or codes!=[1553]: raise Stop('AOP_BINDING_NOT_ABSENT')
        save('aop-bind-intent.json',{'hostname':HOST,'certificate_id':uploaded['certificate_id'],'prior':None})
        result,_,_ = api('PUT',prefix+'/origin_tls_client_auth/hostnames',{'config':[{
            'hostname':HOST,'cert_id':uploaded['certificate_id'],'enabled':True}]},acceptable=(200,202))
        save('aop-binding-response.json',result)
        actual,_,_ = api('GET',prefix+'/origin_tls_client_auth/hostnames/'+HOST)
        save('aop-binding-readback.json',actual)
        if actual.get('cert_id')!=uploaded['certificate_id'] or actual.get('enabled') is not True:
            raise Stop('AOP_BINDING_READBACK_FAILED')
        print(json.dumps({'checks':checks,'aop_bound':True,'status':actual.get('status'),'cert_status':actual.get('cert_status')}))
    elif sys.argv[1] == 'gates':
        uploaded = json.loads(private_read(BASE/'aop-upload-created.json'))
        actual,_,_ = api('GET',prefix+'/origin_tls_client_auth/hostnames/'+HOST)
        strict,_,_ = api('GET',prefix+'/rulesets/phases/http_config_settings/entrypoint')
        rows = strict.get('rules',[])
        ok = (len(rows)==1 and rows[0].get('expression')==EXPRESSION and rows[0].get('enabled') is True
              and rows[0].get('action_parameters')=={'ssl':'strict'} and actual.get('enabled') is True
              and actual.get('cert_id')==uploaded['certificate_id'])
        print(json.dumps({'checks':checks,'association_and_strict_match':ok,
                          'aop_status':actual.get('status'),'cert_status':actual.get('cert_status')}))
        if not ok: raise Stop('ACTIVATION_GATE_FAILED')
    elif sys.argv[1] == 'aop-reconcile':
        import ssl
        certs,_,_ = api('GET',prefix+'/origin_tls_client_auth/hostnames/certificates')
        rows = certs if isinstance(certs,list) else certs.get('certs',[])
        expected = ssl.PEM_cert_to_DER_cert(private_read(BASE/'tls/aop-client.crt'))
        matches = [x for x in rows if x.get('certificate') and ssl.PEM_cert_to_DER_cert(x['certificate']) == expected]
        if len(matches)!=1: raise Stop('AOP_IDENTITY_RECONCILIATION_FAILED')
        save('aop-upload-created.json',{'certificate_id':matches[0]['id'],'hostname':HOST,
                                      'rollback':'DELETE only this hostname certificate after confirming no bindings'})
        print(json.dumps({'checks':checks,'aop_upload_reconciled':True,'exact_der_match':True,
                          'status':matches[0].get('status'),'no_repeated_post':True}))
    elif sys.argv[1] == 'aop-upload':
        import subprocess
        os.umask(0o077)
        actual,_,_ = api('GET',prefix+'/rulesets/phases/http_config_settings/entrypoint')
        rules = actual.get('rules',[])
        if len(rules)!=1 or rules[0].get('expression')!=EXPRESSION or rules[0].get('action_parameters')!={'ssl':'strict'} or not rules[0].get('enabled'):
            raise Stop('STRICT_GATE_FAILED')
        dns,_,_ = api('GET',prefix+'/dns_records?name='+HOST)
        if dns: raise Stop('DNS_CONFLICT')
        host,status,codes = api('GET',prefix+'/origin_tls_client_auth/hostnames/'+HOST,acceptable=(200,404))
        if status != 404 or codes != [1553]: raise Stop('AOP_HOST_NOT_ABSENT')
        certs,_,_ = api('GET',prefix+'/origin_tls_client_auth/hostnames/certificates')
        save('aop-before-'+str(time.time_ns())+'.json',{'certificates':certs,'hostname':None})
        materials = BASE / 'tls'
        materials.mkdir(mode=0o700)  # fresh only, never overwrite or regenerate existing keys
        def openssl(*args):
            result = subprocess.run(['/usr/bin/openssl',*args],cwd=materials,capture_output=True,timeout=90)
            if result.returncode: raise Stop('OPENSSL_FAILED_OUTPUT_SUPPRESSED')
        openssl('req','-x509','-newkey','rsa:3072','-nodes','-keyout','aop-ca.key','-out','aop-ca.crt',
                '-sha256','-days','365','-subj','/CN=Piano exclusive AOP CA',
                '-addext','basicConstraints=critical,CA:TRUE,pathlen:0',
                '-addext','keyUsage=critical,keyCertSign,cRLSign')
        openssl('req','-new','-newkey','rsa:3072','-nodes','-keyout','aop-client.key','-out','aop-client.csr',
                '-subj','/CN='+HOST)
        extension = materials/'client.ext'
        with extension.open('x') as out:
            out.write('basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=clientAuth\nsubjectAltName=DNS:'+HOST+'\n')
        openssl('x509','-req','-in','aop-client.csr','-CA','aop-ca.crt','-CAkey','aop-ca.key','-CAcreateserial',
                '-out','aop-client.crt','-days','90','-sha256','-extfile','client.ext')
        openssl('verify','-purpose','sslclient','-CAfile','aop-ca.crt','aop-client.crt')
        for path in materials.iterdir():
            info = path.lstat()
            if info.st_uid!=0 or stat.S_IMODE(info.st_mode)!=0o600: raise Stop('TLS_FILE_PERMISSIONS')
        # CA key never enters any request. Only project client leaf key is authorized for CF upload.
        save('aop-upload-intent.json',{'hostname':HOST,'local_tls':str(materials),'client_days':90})
        uploaded,_,_ = api('POST',prefix+'/origin_tls_client_auth/hostnames/certificates',
                          {'certificate':private_read(materials/'aop-client.crt'),
                           'private_key':private_read(materials/'aop-client.key')})
        save('aop-upload-created.json',{'certificate_id':uploaded['id'],'hostname':HOST,
                                      'rollback':'DELETE only this hostname certificate after confirming no bindings'})
        print(json.dumps({'checks':checks,'aop_uploaded':True,'ca_private_key_never_uploaded':True,
                          'tls_directory':str(materials),'client_validity_days':90,'ca_validity_days':365}))
    else:
        raise Stop('UNKNOWN_ACTION')

if __name__ == '__main__':
    try: main()
    except Stop as error:
        print(json.dumps({'blocked':str(error)})); sys.exit(2)
    except Exception as error:
        print(json.dumps({'error_type':type(error).__name__,'details':'suppressed'})); sys.exit(1)
