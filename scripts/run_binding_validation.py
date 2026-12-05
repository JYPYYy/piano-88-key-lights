"""Remote NON_RELEASE orchestration, public fixture input only."""
import base64
import hashlib
from pathlib import Path
from trusted_build import run
from test_binding_memory import main
home=Path.home()/'piano-build'
main()
der=base64.b64decode((home/'PUBLIC_TEST_ONLY.b64').read_text().strip(),validate=True)
public=home/'BOUND_PUBLIC_TEST_ONLY.der'
if public.exists():
    assert public.read_bytes()==der
else:
    public.write_bytes(der)
run(home/'NON_RELEASE_validation_only_20260908/firmware',home/'NON_RELEASE_BOUND_FINAL_20260908',public,hashlib.sha256(der).hexdigest(),'NON_RELEASE')
