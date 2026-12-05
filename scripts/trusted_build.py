"""Run only inside authorized IDF environment/resource-limited unit.
Fresh isolated build; public DER only. Record digest must be approved out-of-band.
"""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from build_binding import config_values, digest


def run(source, output, der_path, approved_key, mode):
    source, output = Path(source).resolve(), Path(output).resolve()
    der = Path(der_path).read_bytes()
    key = serialization.load_der_public_key(der)
    if not isinstance(key, rsa.RSAPublicKey) or key.key_size != 3072 or digest(der) != approved_key:
        raise ValueError('approved RSA3072 DER required')
    for name in ('CFLAGS','CXXFLAGS','CPPFLAGS','LDFLAGS','EXTRA_CFLAGS','EXTRA_CXXFLAGS','SDKCONFIG','SDKCONFIG_DEFAULTS'):
        if os.environ.get(name): raise ValueError('unapproved environment override: '+name)
    output.mkdir(exist_ok=False)
    fw = output/'firmware'
    fw.mkdir()
    snapshot = {}
    for path in sorted(source.rglob('*')):
        rel = path.relative_to(source)
        if any(p.startswith(('build','.')) or p == 'keys' for p in rel.parts): continue
        if path.is_file() and (path.suffix in ('.c','.h','.txt','.csv') or path.name.startswith(('Kconfig.', 'sdkconfig.defaults'))):
            data = path.read_bytes()
            snapshot[rel.as_posix()] = digest(data)
            target = fw/rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
    source_hash = digest(json.dumps(snapshot,sort_keys=True).encode())
    public = base64.b64encode(der).decode()
    generated = 'CONFIG_PIANO_MANIFEST_PUBLIC_KEY_DER_B64="'+public+'"\nCONFIG_SECURE_SIGNED_APPS_NO_SECURE_BOOT=y\nCONFIG_SECURE_SIGNED_APPS_RSA_SCHEME=y\nCONFIG_SECURE_SIGNED_ON_UPDATE_NO_SECURE_BOOT=y\nCONFIG_SECURE_BOOT_BUILD_SIGNED_BINARIES=n\nCONFIG_SECURE_BOOT=n\nCONFIG_SECURE_FLASH_ENC_ENABLED=n\n'
    (fw/'trusted.defaults').write_text(generated)
    build = output/'build'
    command = ['idf.py','-B',str(build),'-D','SDKCONFIG='+str(output/'sdkconfig'),'-D','SDKCONFIG_DEFAULTS=sdkconfig.defaults;sdkconfig.defaults.release;trusted.defaults','build']
    with (output/'build.log').open('w') as log:
        subprocess.run(command,cwd=fw,stdout=log,stderr=subprocess.STDOUT,check=True)
    cfg = (output/'sdkconfig').read_bytes()
    values = config_values(cfg.decode())
    expected = config_values(generated)
    for name, value in expected.items():
        if value == 'n':
            if values.get(name,'n') != 'n': raise ValueError('unsafe effective config '+name)
        elif values.get(name) != value: raise ValueError('effective key/config differs '+name)
    fixed = {'CONFIG_IDF_TARGET':'"esp32s3"','CONFIG_ESPTOOLPY_FLASHSIZE_4MB':'y','CONFIG_BOOTLOADER_APP_ROLLBACK_ENABLE':'y'}
    for name,value in fixed.items():
        if values.get(name) != value: raise ValueError('P0 effective config mismatch '+name)
    for name in ('CONFIG_SECURE_BOOT','CONFIG_SECURE_FLASH_ENC_ENABLED','CONFIG_SECURE_BOOT_BUILD_SIGNED_BINARIES'):
        if values.get(name,'n') != 'n': raise ValueError('unsupported P0 mode')
    header = (build/'config/sdkconfig.h').read_text()
    if '#define CONFIG_PIANO_MANIFEST_PUBLIC_KEY_DER_B64 "'+public+'"' not in header.splitlines():
        raise ValueError('generated header key mismatch')
    commands = (build/'compile_commands.json').read_bytes()
    for row in json.loads(commands):
        command_text = row.get('command', ' '.join(row.get('arguments', [])))
        if any(x in command_text for x in ('-DCONFIG_PIANO_', '-UCONFIG_PIANO_', '-DCONFIG_SECURE_', '-UCONFIG_SECURE_', '-include ', '-imacros ')):
            raise ValueError('compiler config override')
    import esptool
    idf = subprocess.check_output(['git','describe','--tags','--exact-match'],cwd=os.environ['IDF_PATH'],text=True).strip()
    if idf != 'v5.5.4' or esptool.__version__ != '4.12.0': raise ValueError('fixed toolchain mismatch')
    (build/'sdkconfig').write_bytes(cfg)
    unsigned = (build/'piano-net-min.bin').read_bytes()
    (build/'unsigned-app.bin').write_bytes(unsigned)
    names = ['sdkconfig','flasher_args.json','bootloader/bootloader.bin','partition_table/partition-table.bin','ota_data_initial.bin']
    record = dict(schema='PIANO_TRUSTED_BUILD_V1',mode=mode,source_sha256=source_hash,source_files=snapshot,
        key_purposes={'manifest_pkcs1v15':digest(der),'running_app_v2_pss':digest(der)},
        idf=idf,esptool=esptool.__version__,command=command,compile_commands_sha256=digest(commands),
        collector_sha256=digest(Path(__file__).read_bytes()),
        compiler_version=subprocess.check_output(['xtensa-esp32s3-elf-gcc','--version'],text=True),
        config_header_sha256=digest(header.encode()),generated_defaults_sha256=digest(generated.encode()),
        elf_sha256=digest((build/'piano-net-min.elf').read_bytes()),
        unsigned={'length':len(unsigned),'sha256':digest(unsigned)},
        files={name:digest((build/name).read_bytes()) for name in names})
    raw = json.dumps(record,sort_keys=True,indent=2).encode()
    (build/'build-record.json').write_bytes(raw)
    print('BUILD_RECORD_SHA256='+digest(raw),flush=True)
    print('MODE='+mode,flush=True)


if __name__ == '__main__':
    p=argparse.ArgumentParser()
    p.add_argument('source');p.add_argument('output');p.add_argument('public_der');p.add_argument('approved_key_sha256')
    p.add_argument('--mode',choices=['NON_RELEASE','RELEASE_INPUT'],default='NON_RELEASE')
    a=p.parse_args()
    run(a.source,a.output,a.public_der,a.approved_key_sha256,a.mode)
