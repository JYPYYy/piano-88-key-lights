"""Run the same firmware host regressions locally on arm-free, without ssh.

Equivalent entry to ``run_integration_host_remote.py``: identical command lines and
identical compiler flags (``-Werror`` + ``-fsanitize=address,undefined``), but the
payload is unpacked into a local temp directory and executed right here instead of
being piped to ``ssh arm-free``.

Every suite runs inside a fresh ``mktemp -d``-style directory and is deleted
afterwards, so the working tree is never written to. Nothing is deployed, no
device is touched, no network is used.

Usage:
    python3 scripts/run_integration_host_local.py --suite core
    python3 scripts/run_integration_host_local.py --suite all
Exit code is 0 only when every requested suite returns 0.
"""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]

# Scripts the command suites call from inside the disposable copy.
COPIED_SCRIPTS = (
    'test_quality_command_host.py',
    'test_piano_follow_integration.py',
    'test_practice_score_handoff.py',
    'test_piano_lights_host.py',
    'test_piano_calibration_host.py',
    # remote runner never had an --suite ota; the local entry runs this one in-place
    # so the OTA download + trial-verify regressions travel with the same payload.
    'test_ota_download_host.py',
)

# cJSON lives in the ESP-IDF checkout; the command suite compiles against the real one.
CJSON_DIR = '/home/opc/piano-build/esp-idf/components/json/cJSON'

# Same guard the remote wrapper wraps its ssh payload in: a suite chains several
# binaries with ';', so without `set -e` only the LAST command's status would count.
SHELL_PREFIX = 'set -eu; '


def suite_command(suite, work):
    """The exact shell command for one suite, run with cwd = the disposable root.

    Prefixed with ``set -eu`` to match the wrapper ``run_integration_host_remote.py``
    uses for its ssh payload: without it a failing build/first binary would be
    masked by the last command's exit code (each suite chains several binaries).
    """
    if suite == 'core':
        return ('cd firmware/experimental; '
                'gcc -std=c11 -Wall -Wextra -Werror -fsanitize=address,undefined '
                'quality_check.c practice_input_sequence.c piano_key_mapping.c quality_check_test.c -lm -o quality; ./quality; '
                'gcc -std=c11 -Wall -Wextra -Werror -fsanitize=address,undefined '
                'quality_check.c practice_input_sequence.c piano_key_mapping.c quality_locate_halo_test.c -lm -o locate; ./locate; '
                'gcc -std=c11 -Wall -Wextra -Werror -fsanitize=address,undefined '
                'piano_light_frame.c piano_key_mapping.c piano_light_frame_test.c -lm -o light; ./light; '
                'gcc -std=c11 -Wall -Wextra -Werror -fsanitize=address,undefined '
                'quality_follow.c practice_session.c practice_input_sequence.c quality_follow_test.c -lm -o follow; ./follow; '
                'gcc -std=c11 -Wall -Wextra -Werror -fsanitize=address,undefined '
                'quality_report.c quality_check.c practice_input_sequence.c piano_key_mapping.c quality_report_test.c -lm -o report; ./report')
    if suite == 'command':
        return ('python3 scripts/test_quality_command_host.py --root "%s" '
                '--cjson %s' % (work, CJSON_DIR))
    if suite == 'follow':
        return 'python3 scripts/test_piano_follow_integration.py'
    if suite == 'handoff':
        return 'python3 scripts/test_practice_score_handoff.py'
    if suite == 'lights':
        return 'python3 scripts/test_piano_lights_host.py'
    if suite == 'calibration':
        return 'python3 scripts/test_piano_calibration_host.py'
    if suite == 'lease':
        # A burst of sync timeouts must not eat the session; counter-check: without
        # the grace window (grace=0) this suite has to go red.
        return ('cd firmware/experimental; '
                'gcc -std=c11 -Wall -Wextra -Werror -fsanitize=address,undefined -I. '
                '../tests/quality_network_lease_host.c quality_check.c practice_input_sequence.c '
                'piano_key_mapping.c -lm -o lease; ./lease; '
                'gcc -std=c11 -Wall -Wextra -Werror -I. -DQUALITY_NETWORK_GRACE_US=0 '
                '../tests/quality_network_lease_host.c quality_check.c practice_input_sequence.c '
                'piano_key_mapping.c -lm -o lease_nograce; '
                'if (./lease_nograce) >/dev/null 2>&1; then echo "FAIL: burst test passes without grace"; exit 1; '
                'else echo "counter-check: without grace the burst test fails as expected"; fi')
    if suite == 'ota':
        # scripts/test_ota_download_host.py compiles the real ota_update.c download path
        # plus firmware/tests/ota_trial_host.c (trial verify) with host stubs.
        return 'python3 scripts/test_ota_download_host.py "%s"' % work
    raise SystemExit('unknown suite %s' % suite)


SUITES = ('core', 'command', 'follow', 'handoff', 'lights', 'calibration', 'lease', 'ota')


def populate(code_root, dest):
    """Copy exactly what run_integration_host_remote.py ships over ssh."""
    for directory in ('firmware/main', 'firmware/experimental', 'firmware/tests'):
        target = dest / directory
        target.mkdir(parents=True, exist_ok=True)
        for path in (code_root / directory).glob('*'):
            if path.is_file() and path.suffix in ('.c', '.h'):
                shutil.copy2(path, target / path.name)
    scripts = dest / 'scripts'
    scripts.mkdir(parents=True, exist_ok=True)
    for name in COPIED_SCRIPTS:
        path = code_root / 'scripts' / name
        if path.exists():
            shutil.copy2(path, scripts / name)


def run_suite(suite, code_root, path_env):
    with tempfile.TemporaryDirectory(prefix='piano-integration-%s-' % suite) as temp:
        work = Path(temp)
        populate(code_root, work)
        command = suite_command(suite, work)
        env = dict(os.environ)
        env['PATH'] = path_env
        result = subprocess.run(['bash', '-c', SHELL_PREFIX + command], cwd=str(work), env=env,
                                capture_output=True, timeout=900)
        return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--suite', choices=SUITES + ('all',), default='all')
    parser.add_argument('--root', default=str(ROOT))
    parser.add_argument('--python-bin-dir', default=None,
                        help='directory prepended to PATH (default: <root>/.venv/bin when present)')
    args = parser.parse_args()

    code_root = Path(args.root).resolve()
    venv_bin = Path(args.python_bin_dir) if args.python_bin_dir else code_root / '.venv' / 'bin'
    path_env = os.environ.get('PATH', '')
    if venv_bin.is_dir():
        path_env = '%s:%s' % (venv_bin, path_env)
    print('== root=%s' % code_root)
    print('== python3 first on PATH: %s' % shutil.which('python3', path=path_env))

    wanted = SUITES if args.suite == 'all' else (args.suite,)
    codes = {}
    for suite in wanted:
        print('=== suite %s: %s' % (suite, SHELL_PREFIX + suite_command(suite, '$d')))
        result = run_suite(suite, code_root, path_env)
        sys.stdout.write(result.stdout.decode('utf-8', 'replace'))
        sys.stderr.write(result.stderr.decode('utf-8', 'replace'))
        codes[suite] = result.returncode
        print('=== suite %s rc=%d' % (suite, result.returncode))

    print('=== SUMMARY ' + ' '.join('%s=%d' % (s, codes[s]) for s in wanted))
    raise SystemExit(0 if all(code == 0 for code in codes.values()) else 1)


if __name__ == '__main__':
    main()
