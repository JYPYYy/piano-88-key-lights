"""Record this bounded offline candidate; hashes are evidence, not release approval."""
import hashlib
import json
from pathlib import Path
root = Path(__file__).resolve().parents[1]
files = ['firmware/main/log_ring.c','firmware/main/wifi_sta.c','firmware/main/cloud_client.c',
         'firmware/tests/log_ring_host.c','scripts/test_log_ring_host.py','scripts/compile_offline_diagnostics.py',
         'server/app/diagnostics.py','server/app/routes_admin.py','server/app/routes_device.py',
         'server/tests/test_diagnostics.py','docs/Claude前端下一轮提示词-20260908.md']
sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
objects = json.loads((root/'.ai/evidence/offline-diagnostics-20260908-objects.json').read_text())
for row in objects:
    assert row['source_sha256'] == sha(root/'firmware/main'/row['file'])
result = dict(level='OBJECT_COMPILED_NOT_LINKED_NOT_RELEASE', idf='v5.5.4',
              sha256={f:sha(root/f) for f in files}, object_source_hashes_verified=True,
              tests=dict(pytest='104 passed; exit 0; 2 pre-existing deprecation warnings',
                         host='real log_ring.c GCC ASan+UBSan; exit 0; RTOS/log sink stubs'),
              no_signing=True, no_deployment=True, no_serial_access=True)
(root/'.ai/evidence/offline-diagnostics-20260908-summary.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
print('PASS: three object source hashes match current local files; bounded evidence recorded')
