"""USER RUNS ONLY: initialize a new local RSA3072 signing key; never sign/flash.
The existing offline signer accepts unencrypted PKCS8 only. Windows ACLs protect
this key at rest; processes running as this user can still read it.
"""
import hashlib
import os
from pathlib import Path
import stat
import subprocess
import sys

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa


ACL_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$p = $ExecutionContext.SessionState.Path.CurrentFileSystemLocation.Path
$sid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User
$acl = New-Object System.Security.AccessControl.DirectorySecurity
$acl.SetOwner($sid)
$acl.SetAccessRuleProtection($true, $false)
$rule = New-Object System.Security.AccessControl.FileSystemAccessRule($sid, 'FullControl', 'ContainerInherit,ObjectInherit', 'None', 'Allow')
$acl.AddAccessRule($rule)
[System.IO.Directory]::SetAccessControl($p, $acl)
$actual = [System.IO.Directory]::GetAccessControl($p)
$rules = @($actual.GetAccessRules($true, $true, [System.Security.Principal.SecurityIdentifier]))
if (-not $actual.AreAccessRulesProtected -or $rules.Count -ne 1 -or $rules[0].IdentityReference.Value -ne $sid.Value -or $rules[0].IsInherited -or $rules[0].AccessControlType -ne 'Allow' -or $rules[0].FileSystemRights -ne 'FullControl') { throw 'ACL verification failed' }
"""


def run_acl_script(path, script):
    # Inherit the environment implicitly: never put its credentials in kwargs
    # where pytest argument rendering could disclose them on a failure.
    try:
        result = subprocess.run(
            ['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', script],
            cwd=str(path), capture_output=True, text=True,
        )
    except (OSError, subprocess.SubprocessError):
        raise RuntimeError('Windows ACL subprocess could not start') from None
    if result.returncode:
        # Do not include subprocess output or exception repr in diagnostics.
        raise RuntimeError('Windows ACL operation failed')


def protect_directory(path):
    run_acl_script(path, ACL_SCRIPT)


def check_no_reparse(path):
    for part in (path, *path.parents):
        if part.exists() and part.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError('Refusing redirected/reparse storage')


def initialize(directory, *, generator=None):
    """Exclusive new directory; cleanup only files created by this invocation."""
    directory = Path(directory)
    check_no_reparse(directory)
    directory.parent.mkdir(exist_ok=True)
    check_no_reparse(directory)
    directory.mkdir(exist_ok=False)
    created = []
    try:
        protect_directory(directory)  # No private bytes exist before ACL succeeds.
        key = (generator or (lambda: rsa.generate_private_key(public_exponent=65537, key_size=3072)))()
        der = key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        private = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
        for name, data in (('PRIVATE_KEY.pem', private), ('PUBLIC_KEY.der', der)):
            path = directory / name
            with path.open('xb') as stream:
                created.append(path)
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
        return directory / 'PUBLIC_KEY.der', hashlib.sha256(der).hexdigest()
    except BaseException:
        for path in reversed(created):
            path.unlink()
        directory.rmdir()
        raise


def main():
    if os.name != 'nt':
        raise RuntimeError('Windows only')
    local = Path(os.environ['LOCALAPPDATA'])
    if not local.is_absolute() or not local.is_dir():
        raise ValueError('Valid local LOCALAPPDATA required')
    directory = local / 'PianoLights' / 'signing'
    # Do not follow redirected paths or knowingly use a project/cloud-sync root.
    for root in (Path(__file__).resolve().parents[1], *(Path(os.environ[n]) for n in ('OneDrive', 'OneDriveConsumer', 'OneDriveCommercial') if os.environ.get(n))):
        if directory.resolve().is_relative_to(root.resolve()):
            raise ValueError('Refusing project or OneDrive storage')
    print('Creates a NEW RSA3072 key in local Windows storage with current-user-only ACL.')
    print('Private PEM is NOT password-encrypted (required by the existing offline signer).')
    print('Do not sync, upload, or share the private key. This does not sign or flash anything.')
    if input('Type CREATE to generate this new key locally: ').strip() != 'CREATE':
        print('Cancelled; no key generated.')
        return
    public, fingerprint = initialize(directory)
    print('READY')
    print('PUBLIC_KEY=' + str(public))
    print('PUBLIC_KEY_SHA256=' + fingerprint)


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        # Never echo input data or private key contents.
        print('STOP: initialization failed (' + type(exc).__name__ + '). No existing key was overwritten.', file=sys.stderr)
        sys.exit(1)
