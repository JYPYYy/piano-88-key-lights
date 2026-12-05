"""Run selected host regressions in disposable ARM storage, never deploy or touch devices."""
import argparse
import io
from pathlib import Path
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--host', default='arm-free')
    parser.add_argument('--suite', choices=['core', 'command', 'follow', 'handoff', 'lights', 'calibration', 'lease', 'cloud', 'wifi'], default='core')
    args = parser.parse_args()
    ssh = next((str(p) for p in (Path('C:/Windows/Sysnative/OpenSSH/ssh.exe'),
                                Path('C:/Windows/System32/OpenSSH/ssh.exe')) if p.exists()), 'ssh')
    payload = io.BytesIO()
    with tarfile.open(fileobj=payload, mode='w:gz') as archive:
        for directory in ('firmware/main', 'firmware/experimental', 'firmware/tests'):
            for path in (ROOT / directory).glob('*'):
                if path.is_file() and path.suffix in ('.c', '.h'):
                    archive.add(path, arcname=path.relative_to(ROOT))
        for name in ('test_quality_command_host.py', 'test_piano_follow_integration.py',
                     'test_practice_score_handoff.py', 'test_piano_lights_host.py',
                     'test_piano_calibration_host.py', 'test_cloud_client_host.py',
                     'test_wifi_slots_host.py'):
            path = ROOT / 'scripts' / name
            if path.exists():
                archive.add(path, arcname=path.relative_to(ROOT))
    base = ('set -eu; d=$(mktemp -d /tmp/piano-integration.XXXXXX); '
            'trap \'rm -rf -- "$d"\' EXIT; tar -xzf - -C "$d"; cd "$d"; ')
    if args.suite == 'core':
        command = ('cd firmware/experimental; '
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
    elif args.suite == 'command':
        command = ('python3 scripts/test_quality_command_host.py --root "$d" '
                   '--cjson /home/opc/piano-build/esp-idf/components/json/cJSON')
    elif args.suite == 'follow':
        command = 'python3 scripts/test_piano_follow_integration.py'
    elif args.suite == 'lease':
        # 一串同步超时不能吃掉会话；并反证：去掉宽限（=0）这套必须红。
        command = ('cd firmware/experimental; '
                   'gcc -std=c11 -Wall -Wextra -Werror -fsanitize=address,undefined -I. '
                   '../tests/quality_network_lease_host.c quality_check.c practice_input_sequence.c '
                   'piano_key_mapping.c -lm -o lease; ./lease; '
                   'gcc -std=c11 -Wall -Wextra -Werror -I. -DQUALITY_NETWORK_GRACE_US=0 '
                   '../tests/quality_network_lease_host.c quality_check.c practice_input_sequence.c '
                   'piano_key_mapping.c -lm -o lease_nograce; '
                   'if (./lease_nograce) >/dev/null 2>&1; then echo "FAIL: burst test passes without grace"; exit 1; '
                   'else echo "counter-check: without grace the burst test fails as expected"; fi')
    elif args.suite == 'lights':
        command = 'python3 scripts/test_piano_lights_host.py'
    elif args.suite == 'calibration':
        command = 'python3 scripts/test_piano_calibration_host.py'
    elif args.suite == 'cloud':
        command = ('python3 scripts/test_cloud_client_host.py --root "$d" '
                   '--cjson /home/opc/piano-build/esp-idf/components/json/cJSON')
    elif args.suite == 'wifi':
        command = 'python3 scripts/test_wifi_slots_host.py "$d"'
    else:
        command = 'python3 scripts/test_practice_score_handoff.py'
    result = subprocess.run([ssh, '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10',
                             args.host, base + command], input=payload.getvalue(),
                            capture_output=True, timeout=180)
    print(result.stdout.decode('utf-8', 'replace'))
    print(result.stderr.decode('utf-8', 'replace'))
    raise SystemExit(result.returncode)


if __name__ == '__main__':
    main()
