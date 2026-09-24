"""The sync reply must stay inside what the firmware accepts, and the three lease
constants (server, browser page, firmware) must really be equal.

0924 review: CONTROL_LEASE_S went 3 -> 10 and the sync reply echoed it to the device
as lease_ms=10000. quality_link_apply() rejects lease_ms > 3000 as an invalid reply
and revokes the lease at once, so every sync of a live session would have turned the
lights off and interrupted the check. The limits below are read from the firmware
source itself, so changing one side without the other turns this red.
"""
import re
from pathlib import Path

from test_quality_api import Clock, snapshot, DEVICE
from app.quality_api import Command
from app.quality_service import (CONTROL_LEASE_S, DELIVERY_WINDOW_S, DEVICE_DEADLINE_MAX_MS,
                                 LINK_GRACE_S, QualityService)

ROOT = Path(__file__).resolve().parents[2]
LINK_C = (ROOT / 'firmware/main/quality_link.c').read_text(encoding='utf-8')
LEASE_H = (ROOT / 'firmware/experimental/quality_network_lease.h').read_text(encoding='utf-8')
PAGE = (ROOT / 'server/quality.mjs').read_text(encoding='utf-8')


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
