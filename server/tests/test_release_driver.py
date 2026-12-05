"""The release driver's guards, exercised one at a time.

Nine releases were cut by hand-editing near-identical scripts; the digest was copied
from one into the next and a source-tree name was once typed wrong. The driver exists
to make those mistakes impossible, so its guards are worth testing directly -- a guard
that never fires is indistinguishable from one that is not there.

The sequence guard in particular cannot be exercised through a real release tree
(a re-run of an already-published version is deliberately allowed through), so it is
driven here against a temporary ledger.
"""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

DRIVER = Path(__file__).resolve().parents[2] / '.tmp' / 'release.py'
pytestmark = pytest.mark.skipif(not DRIVER.exists(), reason='release driver not present')


def load():
    spec = importlib.util.spec_from_file_location('release_driver', DRIVER)
    module = importlib.util.module_from_spec(spec)
    sys.modules['release_driver'] = module
    spec.loader.exec_module(module)
    return module


def tree(tmp_path, version='0.1.40'):
    root = tmp_path / '.tmp' / 'quality-050-release' / 'firmware'
    root.mkdir(parents=True)
    (root / 'version.txt').write_text(version + '\n')
    return root


def config(**overrides):
    body = {'tree': '050', 'version': '0.1.40', 'sequence': 31,
            'previous_version': '0.1.39', 'changed': ['main/x.c'], 'notes': 'ascii only'}
    body.update(overrides)
    return body


def make(module, tmp_path, ledger=None, **overrides):
    path = tmp_path / 'config.json'
    path.write_text(json.dumps(config(**overrides)), encoding='utf-8')
    module.ROOT = tmp_path
    module.LEDGER = tmp_path / 'ledger.json'
    if ledger is not None:
        module.LEDGER.write_text(json.dumps(ledger))
    return module.Release(path)


@pytest.fixture
def driver(tmp_path):
    module = load()
    tree(tmp_path)
    return module


def test_a_clean_release_is_accepted(driver, tmp_path):
    release = make(driver, tmp_path, ledger=[{'version': '0.1.39', 'sequence': 30, 'tree': '049',
                                              'image_sha256': 'a' * 64}])
    assert release.version == '0.1.40' and release.sequence == 31


def test_a_version_the_tree_does_not_carry_is_refused(driver, tmp_path):
    with pytest.raises(AssertionError, match='version.txt'):
        make(driver, tmp_path, version='0.1.41')


def test_a_sequence_already_used_is_refused(driver, tmp_path):
    ledger = [{'version': '0.1.39', 'sequence': 31, 'tree': '049', 'image_sha256': 'a' * 64}]
    with pytest.raises(AssertionError, match='already used'):
        make(driver, tmp_path, ledger=ledger)


def test_a_skipped_sequence_is_refused(driver, tmp_path):
    ledger = [{'version': '0.1.39', 'sequence': 29, 'tree': '049', 'image_sha256': 'a' * 64}]
    with pytest.raises(AssertionError, match='should be 30'):
        make(driver, tmp_path, ledger=ledger)


def test_rerunning_a_published_version_keeps_its_sequence(driver, tmp_path):
    """防重放靠序号，重跑同一版不该被当成跳号而拦住。"""
    ledger = [{'version': '0.1.40', 'sequence': 31, 'tree': '050', 'image_sha256': 'a' * 64}]
    assert make(driver, tmp_path, ledger=ledger).sequence == 31


def test_notes_must_be_ascii_because_they_travel_over_stdin(driver, tmp_path):
    with pytest.raises(UnicodeEncodeError):
        make(driver, tmp_path, notes='跟弹进度')


def test_a_release_that_changes_nothing_is_refused(driver, tmp_path):
    with pytest.raises(AssertionError, match='changes nothing'):
        make(driver, tmp_path, changed=[])


def test_a_tree_that_was_never_built_is_refused(driver, tmp_path):
    with pytest.raises(AssertionError, match='not built yet'):
        make(driver, tmp_path, tree='999')


def test_the_signing_switches_are_not_quietly_relaxed(driver):
    """这些开关是镜像安全的底线，收拢脚本时最容易被顺手简化掉。"""
    assert 'PIANO_QUALITY_CHECK' in driver.REQUIRED_CONFIG
    assert 'ESP_CONSOLE_SECONDARY_NONE' in driver.REQUIRED_CONFIG
    for forbidden in ('ESP_TLS_INSECURE', 'ESP_TLS_SKIP_SERVER_CERT_VERIFY',
                      'PIANO_WUYA_BENCH', 'ESP_CONSOLE_USB_SERIAL_JTAG'):
        assert forbidden in driver.FORBIDDEN_CONFIG


def test_the_driver_never_asks_anyone_to_type_a_digest():
    source = DRIVER.read_text(encoding='utf-8')
    assert "verification['image_sha256']" in source, '摘要必须从签名产物读回来'
    # 一个写死的 64 位十六进制常量就意味着又在手抄摘要了。
    import re
    literals = [m for m in re.findall(r"'([0-9a-f]{64})'", source)]
    assert literals == ['58f79fdaec72c9bede9da4406af1d1f5350903edfbe6da0b097a9010dee84b26'], literals
