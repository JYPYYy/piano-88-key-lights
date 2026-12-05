"""Compile a NON_RELEASE integration candidate on the existing ARM builder.

Frozen 0.1.32 is the base. Only the explicit integration allowlist is replaced.
Never sign, register, install, change release sequence, or access private keys.
"""
import argparse
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tarfile
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / '.tmp/quality-043-release'
INTEGRATION = (
    'main/piano_input.c', 'main/CMakeLists.txt', 'main/quality_link.c', 'main/quality_link.h',
    'main/piano_calibration.c', 'main/piano_calibration.h',
    'main/practice_score.c', 'main/practice_score.h',
    'main/piano_lights.c', 'main/piano_lights.h',
    'experimental/quality_network_lease.h',
    'experimental/quality_follow.c', 'experimental/quality_follow_test.c',
    'experimental/piano_key_geometry.h', 'experimental/piano_key_mapping.c',
    'experimental/piano_key_mapping.h', 'experimental/piano_live_events.h',
    'experimental/piano_light_frame.c', 'experimental/piano_light_frame_test.c',
    'experimental/quality_check.c', 'experimental/quality_check.h',
    'experimental/quality_check_test.c', 'experimental/quality_locate_halo_test.c',
    'experimental/quality_report.c', 'experimental/quality_report.h', 'experimental/quality_report_test.c',
)
KEY_SHA = '58f79fdaec72c9bede9da4406af1d1f5350903edfbe6da0b097a9010dee84b26'


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--compile', action='store_true', help='Explicitly run the non-release build')
    args = parser.parse_args()
    ledger = json.loads((ROOT / '.tmp/quality-043-signing/build-record.json').read_text())
    files = {}
    for name, expected in ledger['source_files'].items():
        data = (BASE / 'firmware' / name).read_bytes()
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError('Frozen release changed: ' + name)
        files['firmware/' + name] = data
    for name in INTEGRATION:
        files['firmware/' + name] = (ROOT / 'firmware' / name).read_bytes()
    files['firmware/version.txt'] = b'0.1.32+local-quality\n'
    for name in ('trusted_build.py', 'build_binding.py', 'PUBLIC_KEY.der'):
        files[name] = (BASE / name).read_bytes()
    if hashlib.sha256(files['PUBLIC_KEY.der']).hexdigest() != KEY_SHA:
        raise ValueError('Public key mismatch')
    # Public source only. The frozen network, OTA and release hardware config stay untouched.
    print(json.dumps({'mode': 'NON_RELEASE', 'base': '0.1.32', 'overlays': INTEGRATION,
                      'preserved': ['cloud_client.c', 'wifi_sta.c', 'ota_update.c',
                                    'sdkconfig.defaults', 'sdkconfig.defaults.release'],
                      'source_sha256': {k: hashlib.sha256(v).hexdigest() for k, v in files.items()
                                        if k.startswith('firmware/')}}, indent=2))
    if not args.compile:
        return
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    remote = '/home/opc/piano-build/zcode-dev-20260909/.tmp/integration-' + stamp
    payload = io.BytesIO()
    with tarfile.open(fileobj=payload, mode='w:gz') as archive:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    ssh = next((str(p) for p in (Path('C:/Windows/Sysnative/OpenSSH/ssh.exe'),
                                Path('C:/Windows/System32/OpenSSH/ssh.exe')) if p.exists()), 'ssh')
    command = (f'set -e; mkdir {remote}; tar -xzf - -C {remote}; '
               'source /home/opc/piano-build/esp-idf/export.sh >/dev/null 2>&1; '
               f'python {remote}/trusted_build.py {remote}/firmware {remote}/output '
               f'{remote}/PUBLIC_KEY.der {KEY_SHA} --mode NON_RELEASE')
    print('REMOTE_CANDIDATE=' + remote, flush=True)
    result = subprocess.run([ssh, '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10',
                             'arm-free', command], input=payload.getvalue(), timeout=1200)
    print('BUILD_LOG=' + remote + '/output/build.log', flush=True)
    raise SystemExit(result.returncode)


if __name__ == '__main__':
    main()
