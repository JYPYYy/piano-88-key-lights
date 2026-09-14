"""Initialization tests use dummy bytes only, never generate an RSA private key."""
import importlib.util
from pathlib import Path
import subprocess

import pytest

SPEC = importlib.util.spec_from_file_location('init_key', Path(__file__).resolve().parents[2] / 'scripts/user_init_signing_key.py')
m = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(m)


class DummyKey:
    def public_key(self):
        return self

    def public_bytes(self, *args):
        return b'PUBLIC_TEST_DUMMY_NOT_A_KEY'

    def private_bytes(self, *args):
        return b'PRIVATE_TEST_DUMMY_NOT_A_KEY'


@pytest.mark.skipif(m.os.name != 'nt', reason='Windows ACLs')
def test_real_acl_and_exclusive_output(tmp_path):
    target = tmp_path / 'PianoLights' / 'signing'
    public, fingerprint = m.initialize(target, generator=DummyKey)
    assert public.read_bytes() == b'PUBLIC_TEST_DUMMY_NOT_A_KEY'
    assert fingerprint == m.hashlib.sha256(public.read_bytes()).hexdigest()
    script = r"""
$p = $ExecutionContext.SessionState.Path.CurrentFileSystemLocation.Path
$sid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$a = [System.IO.File]::GetAccessControl([System.IO.Path]::Combine($p, 'PRIVATE_KEY.pem'))
$r = @($a.GetAccessRules($true, $true, [System.Security.Principal.SecurityIdentifier]))
if ($r.Count -ne 1 -or $r[0].IdentityReference.Value -ne $sid -or $r[0].AccessControlType -ne 'Allow' -or $r[0].FileSystemRights -ne 'FullControl') { exit 1 }
"""
    m.run_acl_script(target, script)
    with pytest.raises(FileExistsError):
        m.initialize(target, generator=lambda: pytest.fail('must not generate'))
    assert (target / 'PRIVATE_KEY.pem').read_bytes() == b'PRIVATE_TEST_DUMMY_NOT_A_KEY'


@pytest.mark.skipif(m.os.name != 'nt', reason='Windows paths')
def test_acl_failure_precedes_generation(tmp_path, monkeypatch):
    def fail(path):
        raise RuntimeError('mock ACL failure')
    monkeypatch.setattr(m, 'protect_directory', fail)
    target = tmp_path / 'PianoLights' / 'signing'
    with pytest.raises(RuntimeError):
        m.initialize(target, generator=lambda: pytest.fail('must not generate'))
    assert not target.exists()


def test_subprocess_failure_does_not_echo_environment(tmp_path, monkeypatch):
    marker = 'SYNTHETIC_TEST_VALUE_NOT_A_CREDENTIAL'
    monkeypatch.setenv('PIANO_TEST_ENV_SENTINEL', marker)
    def fail(command, **kwargs):
        assert 'env' not in kwargs
        assert kwargs['cwd'] == str(tmp_path)
        return subprocess.CompletedProcess(command, 1, stdout=marker, stderr=marker)
    monkeypatch.setattr(subprocess, 'run', fail)
    with pytest.raises(RuntimeError) as error:
        m.run_acl_script(tmp_path, m.ACL_SCRIPT)
    assert str(error.value) == 'Windows ACL operation failed'
    assert marker not in repr(error.value)


def test_subprocess_exception_is_sanitized(tmp_path, monkeypatch):
    def fail(*args, **kwargs):
        raise OSError('SYNTHETIC_TEST_VALUE_NOT_A_CREDENTIAL')
    monkeypatch.setattr(subprocess, 'run', fail)
    with pytest.raises(RuntimeError) as error:
        m.run_acl_script(tmp_path, m.ACL_SCRIPT)
    assert str(error.value) == 'Windows ACL subprocess could not start'
    assert error.value.__suppress_context__


@pytest.mark.skipif(m.os.name != 'nt', reason='Windows ACLs')
def test_partial_write_cleanup(tmp_path, monkeypatch):
    def fail(fd):
        raise OSError('mock flush failure')
    monkeypatch.setattr(m.os, 'fsync', fail)
    target = tmp_path / 'PianoLights' / 'signing'
    with pytest.raises(OSError):
        m.initialize(target, generator=DummyKey)
    assert not target.exists()
