"""In-memory fixture only; execute with approved signing Python (no pytest needed)."""
import sys,json,hashlib
import importlib.util
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'scripts'))
from user_offline_sign import sign_frozen_image
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives import serialization

# sign_frozen_image calls the real espsecure API. Where esptool is not installed
# (e.g. a plain server/CI Python) there is nothing to check here, so skip and say
# why; where it is installed the test runs unchanged and stays strict.
MISSING = [name for name in ('esptool','espsecure') if importlib.util.find_spec(name) is None]


def test_app_only():
    if MISSING:
        import pytest
        pytest.skip('需要 esptool（签名用的真实 espsecure 接口），当前 Python 未安装：'+', '.join(MISSING))
    key=rsa.generate_private_key(public_exponent=65537,key_size=3072)
    der=key.public_key().public_bytes(serialization.Encoding.DER,serialization.PublicFormat.SubjectPublicKeyInfo)
    fingerprint=hashlib.sha256(der).hexdigest()
    unsigned=b'ISOLATED_TEST_ONLY'*100
    record={'unsigned':{'length':len(unsigned),'sha256':hashlib.sha256(unsigned).hexdigest()},'key_purposes':{'manifest_pkcs1v15':fingerprint,'running_app_v2_pss':fingerprint}}
    signed,envelope,public=sign_frozen_image(unsigned,record,key,None,app_only=True)
    assert envelope is None and public==der and signed.startswith(unsigned)
    for data,rec,values,mode in ((unsigned,record,None,False),(unsigned,record,{},True),(unsigned+b'x',record,None,True),(unsigned,{**record,'key_purposes':{}},None,True)):
        try: sign_frozen_image(data,rec,key,values,app_only=mode)
        except ValueError: pass
        else: raise AssertionError('invalid mode/key/hash accepted')
    print('5 app-only core cases passed; actual espsecure API; memory key only')


if __name__=='__main__': test_app_only()
