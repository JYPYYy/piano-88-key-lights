"""The sync reply must stay inside what the firmware accepts, and the three lease
constants (server, browser page, firmware) must really be equal.

0924 review: CONTROL_LEASE_S went 3 -> 10 and the sync reply echoed it to the device
as lease_ms=10000. quality_link_apply() rejects lease_ms > 3000 as an invalid reply
and revokes the lease at once, so every sync of a live session would have turned the
lights off and interrupted the check. The limits below are read from the firmware
source itself, so changing one side without the other turns this red.

0928, t_93279049: the「cross-end contract guard」block below is a repo self-check -- it pins the
literal values written in the firmware source, not runtime proof: no firmware build, no device,
no claim about what the device actually sends.
"""
import re
from pathlib import Path

from test_quality_api import Clock, snapshot, DEVICE
from app.quality_api import Command
from app.quality_service import (CONTROL_LEASE_S, DELIVERY_WINDOW_S, DEVICE_DEADLINE_MAX_MS,
                                 LINK_GRACE_S, LOCAL_END_MARGIN_S, LOCAL_RUN_S, QualityService)

ROOT = Path(__file__).resolve().parents[2]
LINK_C = (ROOT / 'firmware/main/quality_link.c').read_text(encoding='utf-8')
LEASE_H = (ROOT / 'firmware/experimental/quality_network_lease.h').read_text(encoding='utf-8')
PAGE = (ROOT / 'server/quality.mjs').read_text(encoding='utf-8')
CHECK_H = (ROOT / 'firmware/experimental/quality_check.h').read_text(encoding='utf-8')
CHECK_C = (ROOT / 'firmware/experimental/quality_check.c').read_text(encoding='utf-8')


def firmware_limit(field):
    # e.g. lease = cJSON_GetObjectItem(root, "lease_ms"); ... valuedouble <= 3000
    match = re.search(r'"%s"\);[^;]*?if \(!cJSON_IsNumber\(\w+\) \|\| !\(\w+->valuedouble >= 0 && '
                      r'\w+->valuedouble <= (\d+)\)' % field, LINK_C)
    assert match, f'firmware check for {field} not found; update this test with the parser'
    return int(match.group(1))


FIRMWARE_LEASE_MAX_MS = firmware_limit('lease_ms')


def test_three_lease_constants_are_really_equal():
    grace_us = re.search(r'#define QUALITY_NETWORK_GRACE_US (\d+)ULL', LEASE_H)
    page_s = re.search(r'export const CONTROL_LEASE_S = (\d+(?:\.\d+)?);', PAGE)
    assert grace_us and page_s
    assert CONTROL_LEASE_S == LINK_GRACE_S == DELIVERY_WINDOW_S
    assert int(grace_us.group(1)) == int(LINK_GRACE_S * 1_000_000)
    assert float(page_s.group(1)) == CONTROL_LEASE_S
    assert firmware_limit('deadline_ms') == DEVICE_DEADLINE_MAX_MS


def setup(tmp_path):
    clock = Clock()
    service = QualityService(tmp_path / 'contract.db', clock)
    service.bind('alice', DEVICE)
    body = snapshot(supports_local_test=True, supports_brightness=True, supports_locate=True,
                    input_connected=True)
    replies = []

    def sync(**changes):
        body.update(changes)
        body['snapshot_sequence'] += 1
        reply = service.sync(DEVICE, dict(body))
        replies.append(reply)
        return reply

    def command(action, **changes):
        state = service.state(DEVICE)
        payload = dict(action=action, request_id=f'r{state["sequence"] + 1}',
                       boot_id='boot1', session_id=state['session_id'], **changes)
        return service.command('alice', DEVICE, 'browser', Command.model_validate(payload).model_dump())

    sync()
    return clock, command, sync, replies


def assert_device_accepts(replies):
    for reply in replies:
        assert 0 <= reply['lease_ms'] <= FIRMWARE_LEASE_MAX_MS, reply
        if reply['command'] is not None:
            assert 0 <= reply['command']['deadline_ms'] <= DEVICE_DEADLINE_MAX_MS


def test_remote_session_sync_lease_stays_within_firmware_limit(tmp_path):
    clock, command, sync, replies = setup(tmp_path)
    start = command('start')
    assert sync()['lease_ms'] > 0
    sync(active=True, session_id=start['session_id'], ack_id=start['id'], ack_status='executed')
    for _ in range(6):
        clock.advance(0.5)
        assert command('renew')['status'] == 'renewed'
        assert sync(active=True)['lease_ms'] > 0
    command('mode', mode='locate', color=[12, 12, 12], targets=[60])
    sync(active=True)
    assert_device_accepts(replies)


def test_local_session_sync_lease_stays_within_firmware_limit(tmp_path):
    clock, command, sync, replies = setup(tmp_path)
    start = command('start', local_test=True)
    assert sync()['lease_ms'] > 0
    sync(active=True, local_test=True, session_id=start['session_id'],
         ack_id=start['id'], ack_status='executed')
    for _ in range(4):
        clock.advance(0.5)
        assert sync(active=True, local_test=True)['lease_ms'] > 0
    assert_device_accepts(replies)


def test_server_local_session_cap_covers_the_firmware_local_run():
    # 0924: the server releases a local session with no receipt at
    # queued_at + DELIVERY_WINDOW_S + LOCAL_RUN_S + LOCAL_END_MARGIN_S. That is only safe
    # if the firmware really stops by then, so read its limit and shape from the source.
    run_us = re.search(r'#define QUALITY_LOCAL_TEST_US (\d+)ULL', CHECK_H)
    assert run_us, 'QUALITY_LOCAL_TEST_US not found; update this test with the firmware'
    assert int(run_us.group(1)) == int(LOCAL_RUN_S * 1_000_000)
    # stop_at is set once, at start, from the start time; nothing extends it.
    assert re.findall(r'check->stop_at = [^;]*;', CHECK_C) == [
        'check->stop_at = local_test ? now + QUALITY_LOCAL_TEST_US : 0;']
    # A command's deadline counts from when the device sent the sync (request_at),
    # which is never later than the server's clock at that sync: the device cannot
    # start after queued_at + DELIVERY_WINDOW_S.
    assert re.search(r'deadline = request_at \+ \(uint64_t\)item->valuedouble \* 1000ULL;', LINK_C)
    assert re.search(r'esp_timer_get_time\(\) >= parsed\.deadline_us\) valid = false;', LINK_C)
    assert 0 < LOCAL_END_MARGIN_S <= 10


# ---------------------------------------------------------------------------------------
# Cross-end contract guard (t_93279049: appended, nothing above this line was touched).
# Repo self-check: it pins the literal values written in the firmware source. It is NOT
# runtime proof -- no firmware build, no device, no claim about what the device actually
# sends; it only says the server's hand-copied constants and the firmware source currently
# spell the same numbers, so changing one side alone turns it red.
#   PROTOCOL  <- the "protocol" field of the firmware snapshot JSON (the server answers
#                firmware_incompatible when it disagrees, and the page stops working)
#   MAX_LEVEL <- PIANO_LIGHT_MAX_LEVEL in the light frame header
#   KEYS      <- PIANO_GEOMETRY_KEYS in the key geometry header
#   PEDALS    <- every pedals[N] / live_pedals[N] / s_live_pedals[N] declaration in firmware
# ---------------------------------------------------------------------------------------
from app.quality_service import KEYS, MAX_LEVEL, PEDALS, PROTOCOL

CONTRACT_FIRMWARE = ROOT / 'firmware'
REPORT_C = (CONTRACT_FIRMWARE / 'experimental/quality_report.c').read_text(encoding='utf-8')
LIGHT_FRAME_H = (CONTRACT_FIRMWARE / 'experimental/piano_light_frame.h').read_text(encoding='utf-8')
KEY_GEOMETRY_H = (CONTRACT_FIRMWARE / 'experimental/piano_key_geometry.h').read_text(encoding='utf-8')
FIRMWARE_SOURCES = tuple(sorted(CONTRACT_FIRMWARE.rglob('*.c')) + sorted(CONTRACT_FIRMWARE.rglob('*.h')))

PROTOCOL_RE = r'\\"protocol\\":(\d+)'
MAX_LEVEL_RE = r'#define\s+PIANO_LIGHT_MAX_LEVEL\s+(\d+)'
KEYS_RE = r'#define\s+PIANO_GEOMETRY_KEYS\s+(\d+)'
PEDALS_DECL_RE = re.compile(r'\b(?:quality_control_t|int16_t)\s+((?:s_)?(?:live_)?pedals)\[(\d+)\]')

# The files that declare the pedal count today. Pinning them (plus the hit floor below) is
# what stops a scan that only finds one declaration from passing as green.
PEDALS_DECL_FILES = (
    'firmware/experimental/quality_check.h',
    'firmware/experimental/quality_report.h',
    'firmware/main/piano_input.c',
    'firmware/main/quality_link.c',
    'firmware/main/quality_link.h',
)
PEDALS_DECL_MIN = 5


def firmware_int(pattern, text, what):
    match = re.search(pattern, text)
    assert match, f'{what} not found; update this test with the firmware'
    return int(match.group(1))


def firmware_pedals_declarations():
    """(file, declaration, size) for every pedal array declaration in the firmware source."""
    found = []
    for path in FIRMWARE_SOURCES:
        for match in PEDALS_DECL_RE.finditer(path.read_text(encoding='utf-8')):
            found.append((path.relative_to(ROOT).as_posix(), match.group(1), int(match.group(2))))
    return found


def firmware_device_literals():
    """The firmware side of the four hand-copied constants, as one-element lists."""
    declarations = firmware_pedals_declarations()
    assert len(declarations) >= PEDALS_DECL_MIN, (
        f'only {len(declarations)} pedal declaration(s) found: {declarations}'
        ' -- the scan is broken or the firmware moved them; update this test with the firmware')
    absent = [name for name in PEDALS_DECL_FILES
              if name not in {path for path, _, _ in declarations}]
    assert absent == [], (
        f'the firmware no longer declares its pedals in {absent};'
        ' update this test with the firmware')
    return {
        'PROTOCOL': [firmware_int(PROTOCOL_RE, REPORT_C, 'the snapshot "protocol" field')],
        'MAX_LEVEL': [firmware_int(MAX_LEVEL_RE, LIGHT_FRAME_H, 'PIANO_LIGHT_MAX_LEVEL')],
        'KEYS': [firmware_int(KEYS_RE, KEY_GEOMETRY_H, 'PIANO_GEOMETRY_KEYS')],
        'PEDALS': [size for _, _, size in declarations],
    }


def test_device_contract_matches_firmware_source_literals():
    """The four hand-copied server constants must equal what the firmware source spells."""
    server = {'PROTOCOL': PROTOCOL, 'MAX_LEVEL': MAX_LEVEL, 'KEYS': KEYS, 'PEDALS': PEDALS}
    firmware = firmware_device_literals()
    # Both sides must really carry all four -- comparing one and stopping is a false green.
    assert sorted(server) == sorted(firmware) == ['KEYS', 'MAX_LEVEL', 'PEDALS', 'PROTOCOL']
    mismatched = {name: (server[name], firmware[name])
                  for name in server
                  if firmware[name] != [server[name]] * len(firmware[name])}
    assert mismatched == {}, (
        '(server value, firmware source value) disagree: %r -- the firmware changed spelling?'
        ' update this test with the firmware. Changing either side is a product decision:'
        ' stop and ask before doing it.' % (mismatched,))


# ---------------------------------------------------------------------------------------
# Protocol-literal sweep (t_61670721: appended, nothing above this line was touched).
# The block above pins the "protocol" literal of the snapshot producer alone; this sweep
# pins EVERY "protocol":<number> spelling in firmware/**/*.{c,h}, so the firmware's own host
# test (which asserts the same number) cannot drift away from the server unnoticed.
# Repo self-check only: it reads source text. It is NOT runtime protocol-version proof -- no
# firmware build, no device, no claim about what the device really sends on the wire. If the
# protocol number ever has to change, both ends (and both firmware spellings) must change
# together; changing either side is a product behaviour change, so stop and ask first --
# this test deliberately does not do it for you.
# Probe of the real spellings (2026-09-28, 92 firmware *.c/*.h files):
#   '\"protocol\":1'  x2 -> firmware/experimental/quality_report.c:116 (producer) and
#                            firmware/experimental/quality_report_test.c:38 (host-test assert)
#   bare '"protocol":1', '\\"protocol\\":1' (double-escaped) and spaced ' : ' variants: 0 today;
#   the pattern below accepts them anyway so a switch in C escaping does not silently
#   shrink the hit set.
#   firmware/main/quality_link.c:291 spells "protocol" as a cJSON lookup key with no number
#   (cJSON_GetObjectItem(root, "protocol")) -- deliberately not a hit: it carries no value.
# ---------------------------------------------------------------------------------------
PROTOCOL_LITERAL_RE = re.compile(r'\\{0,2}"protocol\\{0,2}"\s*:\s*(\d+)')

# Today's two spellings, by file. Pinning them (plus the hit floor) is what stops a scan that
# silently finds only one of them from passing as green.
PROTOCOL_LITERAL_FILES = (
    'firmware/experimental/quality_report.c',
    'firmware/experimental/quality_report_test.c',
)
PROTOCOL_LITERAL_MIN = 2


def firmware_protocol_literals():
    """(file, line, value) for every '"protocol":<number>' literal in the firmware source."""
    found = []
    for path in FIRMWARE_SOURCES:
        text = path.read_text(encoding='utf-8')
        for match in PROTOCOL_LITERAL_RE.finditer(text):
            found.append((path.relative_to(ROOT).as_posix(),
                          text.count('\n', 0, match.start()) + 1,
                          int(match.group(1))))
    return found


def test_every_firmware_protocol_literal_matches_the_server():
    """Every firmware '"protocol":<n>' literal -- producer and host test -- must equal PROTOCOL.

    Scope: repo self-check over the firmware source text. The firmware's own host test counts
    as a spelling that has to be kept in sync, because it is what would go stale when the
    number really changes. Not runtime proof: nothing here builds or runs the firmware.
    """
    literals = firmware_protocol_literals()
    shown = ', '.join(f'{name}:{line}={value}' for name, line, value in literals) or 'none'
    assert len(literals) >= PROTOCOL_LITERAL_MIN, (
        f'only {len(literals)} "protocol":<number> literal(s) found in the firmware source'
        f' [{shown}] (expected at least {PROTOCOL_LITERAL_MIN}) -- the scan is broken or the'
        ' firmware moved/moved them; update this test with the firmware')
    sources = {name for name, _, _ in literals}
    absent = [name for name in PROTOCOL_LITERAL_FILES if name not in sources]
    assert absent == [], (
        f'the firmware no longer spells the protocol number in {absent};'
        f' the literals found are [{shown}] -- update this test with the firmware')
    # Compare every hit, not just the first: one file keeping 1 while another drifts to 2 is
    # exactly the drift this sweep exists to catch.
    mismatched = [(name, line, value) for name, line, value in literals if value != PROTOCOL]
    assert mismatched == [], (
        '(file, line, protocol literal) that disagree with the server PROTOCOL=%d: [%s] --'
        ' both ends must spell the same number. Changing the protocol number is a product'
        ' decision: update the server, both firmware spellings and this test together, or'
        ' stop and ask before doing it.' % (PROTOCOL, ', '.join(
            f'{name}:{line}={value}' for name, line, value in mismatched)))
