"""Credential-free diagnostic subprocess body shared with exact fixture tests."""
CLIENT = '''import sys,json
stage='import'
try:
    sys.path.insert(0, '/opt/piano-diagnostics')
    import diagnostics_runtime as d
    stage='overview'
    v=d.call('overview')
    stage='logs'
    l=d.call('logs')
    stage='output_schema'
    print(json.dumps({'last_seen':v['last_seen'],'max_log_id':l['max_log_id']}))
except Exception as exc:
    allowed={'PermissionError','FileNotFoundError','ConnectionRefusedError','TimeoutError','ValueError','KeyError','ModuleNotFoundError','JSONDecodeError','ConnectionResetError','BrokenPipeError'}
    kind=type(exc).__name__
    result={'client_failed':True,'stage':stage,'category':kind if kind in allowed else 'INTERNAL'}
    if isinstance(exc,OSError) and type(exc.errno) is int:result['errno']=exc.errno
    print(json.dumps(result))
    sys.exit(1)
'''
