"""Device quality sessions. A queued command is never an execution receipt.

Every browser-visible field here is either device-reported or server-observed.
Nothing in this module can conclude that a lamp physically lit; that stays a
human observation recorded separately in the report.
"""
import json
import logging
import re
import secrets
import sqlite3
import threading
import time
from collections import OrderedDict
from contextlib import closing

PROTOCOL = 1
OFFLINE_AFTER_S = 3.0     # the device syncs about twice a second while a check runs
# Browser control lease; the page renews every 0.5 s, each renewal rolling this
# deadline forward from that request's arrival (last successful contact), same
# shape as the device's own lease below. Phone and piano are often on the same
# bad Wi-Fi, so a burst of browser<->server timeouts must survive as long as a
# burst of device<->server timeouts does: this must equal LINK_GRACE_S below and
# firmware QUALITY_NETWORK_GRACE_US (firmware/experimental/quality_network_lease.h).
# All three must stay equal; bumping one without the others reintroduces the gap.
CONTROL_LEASE_S = 10.0
# Firmware local test hard stop (QUALITY_LOCAL_TEST_US in firmware/experimental/
# quality_check.h): stop_at = actual start + this, never extended. The device only
# executes a start before its deadline_ms, counted from when it sent that sync
# (never later than the server saw it), so a delivered local start has certainly
# finished by queued_at + DELIVERY_WINDOW_S + LOCAL_RUN_S. The server treats the
# session as over LOCAL_END_MARGIN_S after that even if the device never reports
# again, so a lost ACK plus a vanished device cannot hold the controller forever.
# test_quality_device_contract.py reads the firmware value to keep the two equal.
LOCAL_RUN_S = 60.0
LOCAL_END_MARGIN_S = 5.0  # clock drift, tick granularity; small on purpose
# Device sync timeouts (status=-4, ~2.2 s each) come in bursts. The firmware keeps its
# lease for LINK_GRACE_S after the last successful sync (QUALITY_NETWORK_GRACE_US), so a
# queued command must survive the same burst: it is retransmitted until ACK for the whole
# grace. Past it the device has gone dark on its own; running that late is not allowed.
# Must equal CONTROL_LEASE_S above; see its comment.
LINK_GRACE_S = 10.0
DELIVERY_WINDOW_S = LINK_GRACE_S
DEVICE_DEADLINE_MAX_MS = 3000  # firmware rejects a larger per-command deadline_ms
# Firmware (quality_link_apply) treats a sync reply with lease_ms > 3000 as invalid and
# revokes its lease at once, i.e. goes dark and interrupts the session. CONTROL_LEASE_S is
# the browser-facing lease; the device gets at most this and relies on its own
# QUALITY_NETWORK_GRACE_US after the last successful sync to ride out a timeout burst.
DEVICE_LEASE_MAX_MS = 3000
REQUEST_MEMORY = 32       # replayed request ids kept per device, bounded
SIGHTING_MEMORY = 16      # unbound devices remembered so an operator can bind them
REPORT_LIMIT = 50
MODES = ('off', 'solid', 'echo', 'scan', 'key_scan', 'random', 'random_color', 'locate',
         'follow', 'breath')
LOCAL_MODES = ('off', 'echo', 'scan', 'key_scan', 'locate', 'breath')
ACTIONS = ('start', 'stop', 'renew', 'mode', 'brightness', 'calibrate',
           'calibration_preview', 'calibration_restore')
ACK_STATES = ('none', 'executed', 'rejected')
MAX_LEVEL = 12
KEYS = 88
PEDALS = 3
DEVICE_RE = re.compile(r'\A[0-9a-z][0-9a-z_-]{3,63}\Z')
TOKEN_RE = re.compile(r'\A[0-9a-zA-Z_-]{1,64}\Z')


class QualityError(ValueError):
    pass


def valid_device(device):
    return isinstance(device, str) and bool(DEVICE_RE.match(device))


def require_device(device):
    if not valid_device(device):
        raise QualityError('invalid_device_id')
    return device


class QualityService:
    def __init__(self, path, clock=time.monotonic):
        self.path = str(path)
        self.clock = clock
        self.lock = threading.RLock()
        self.live = {}
        self.sightings = OrderedDict()
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executescript(
                'CREATE TABLE IF NOT EXISTS quality_bindings'
                ' (device TEXT PRIMARY KEY, owner TEXT NOT NULL);'
                'CREATE TABLE IF NOT EXISTS quality_reports'
                ' (id TEXT PRIMARY KEY, owner TEXT NOT NULL, device TEXT NOT NULL,'
                '  created REAL NOT NULL, report TEXT NOT NULL);'
                'CREATE TABLE IF NOT EXISTS quality_command_sequences'
                ' (device TEXT PRIMARY KEY, sequence INTEGER NOT NULL);')
            self.owners = {row[0]: row[1] for row in db.execute('SELECT device, owner FROM quality_bindings')}

    @staticmethod
    def empty_led_record():
        return {
            'status': 'unverified',
            'basis': 'design_only_unverified',
            'direction': 'C8_to_A0_pending',
            'expected_endpoints': {
                'c8': {'midi': 108, 'leds': [0, 1], 'status': 'unverified'},
                'a0': {'midi': 21, 'leds': [174, 175], 'status': 'unverified'},
            },
            'keys': [
                {'midi': midi, 'leds': [None, None], 'status': 'unverified'}
                for midi in range(21, 109)
            ],
        }

    @staticmethod
    def input_record(snapshot):
        keys = (snapshot or {}).get('keys') or []
        return {
            'status': 'device_reported_unverified',
            'noteon_noteoff': [
                {'midi': 21 + index, 'note_on': key.get('presses', 0),
                 'note_off': key.get('releases', 0),
                 'messages': key.get('messages', 0),
                 'complete': bool(key.get('complete')),
                 'device_receipt': 'snapshot_observed'}
                for index, key in enumerate(keys[:KEYS])
            ],
        }

    # ---- bindings -------------------------------------------------------

    def bind(self, owner, device):
        require_device(device)
        with self.lock:
            existing = self.owners.get(device)
            if existing is not None and existing != owner:
                raise QualityError('device_bound_elsewhere')
            if existing is None:
                with closing(sqlite3.connect(self.path)) as db, db:
                    db.execute('INSERT INTO quality_bindings VALUES (?,?)', (device, owner))
                self.owners[device] = owner
            self.sightings.pop(device, None)
            return {'device_id': device, 'owner': owner}

    def unbind(self, owner, device):
        with self.lock:
            self.authorize(owner, device)
            with closing(sqlite3.connect(self.path)) as db, db:
                db.execute('DELETE FROM quality_bindings WHERE device=? AND owner=?', (device, owner))
            self.owners.pop(device, None)
            self.live.pop(device, None)
            return {'device_id': device, 'status': 'unbound'}

    def authorize(self, owner, device):
        if self.owners.get(device) != owner:
            raise QualityError('device_forbidden')

    def unbound(self):
        with self.lock:
            now = self.clock()
            return [{'device_id': device, 'age_s': max(0.0, now - seen)}
                    for device, seen in reversed(list(self.sightings.items()))]

    # ---- live state -----------------------------------------------------

    def state(self, device):
        current = self.live.get(device)
        if current is None:
            current = self.live[device] = {
                'device_id': device, 'boot_id': None, 'last_seen': None, 'snapshot': None,
                'sequence': 0, 'command': None, 'session_id': None, 'controller': None,
                'session_started': None, 'session_ended': None,
                'control_expires': 0.0, 'device_confirmed': False, 'interrupted': False,
                'local_test': False, 'local_execution': False, 'local_possible_until': None,
                'local_capped': False, 'requests': OrderedDict()}
        return current

    def end_session(self, state, interrupted):
        had_session = bool(state['session_id'])
        state['session_id'] = None
        state['controller'] = None
        if had_session or state['session_started'] is not None:
            state['session_ended'] = time.time()
        state['control_expires'] = 0.0
        state['local_test'] = False
        state['local_execution'] = False
        state['local_possible_until'] = None
        state['device_confirmed'] = False
        state['interrupted'] = interrupted
        state['requests'].clear()

    def expire(self, state, now):
        self.expire_local(state, now)
        # A delivered local start may already be running even if its ACK was lost.
        # Keep that uncertainty; only a device receipt confirms execution or stop
        # (or the firmware's own hard stop having certainly passed, see expire_local).
        start_in_flight = state['local_test'] and state['local_possible_until'] is not None
        if state['session_id'] and not state['local_execution'] and not start_in_flight and state['control_expires'] <= now:
            self.end_session(state, interrupted=True)

    def expire_local(self, state, now):
        # Past the firmware's hard stop plus margin the local run is over whether or
        # not the device ever reported it; release the controller so a new start works.
        # An online device still reporting active contradicts that, so keep waiting for
        # its receipt (the browser can always stop it) rather than start a second run.
        until = state['local_possible_until']
        if until is None or now < until + LOCAL_END_MARGIN_S:
            return
        if self.online(state, now) and (state['snapshot'] or {}).get('active'):
            return
        if state['session_id']:
            self.end_session(state, interrupted=True)  # no finish receipt ever arrived
        else:
            state['local_possible_until'] = None
        # The firmware's hard stop has certainly passed: the lights are off even if the
        # device never said so. Cleared by the next device report.
        state['local_capped'] = True
        command = state['command']
        if command is not None and command['status'] == 'queued' and command['action'] != 'stop':
            command['status'] = 'expired'

    def online(self, state, now):
        # What the page shows as online/offline; stays at OFFLINE_AFTER_S.
        return state['last_seen'] is not None and now - state['last_seen'] < OFFLINE_AFTER_S

    def reachable(self, state, now, in_session):
        # Whether a new command may be queued. During a session the device keeps its
        # lease for LINK_GRACE_S after its last successful sync and a queued command
        # stays deliverable for DELIVERY_WINDOW_S, so a sync-timeout burst longer than
        # OFFLINE_AFTER_S must not reject the page's commands. Anything not delivered in
        # the window expires; the device itself goes dark past the grace, never late.
        # Opening a new session (start) still needs a device seen within OFFLINE_AFTER_S.
        window = LINK_GRACE_S if in_session and state['session_id'] else OFFLINE_AFTER_S
        return state['last_seen'] is not None and now - state['last_seen'] < window

    def view(self, state, now, controller=None):
        command = state['command']
        return {
            'device_id': state['device_id'],
            'online': self.online(state, now),
            # Whether a light/mode/locate command would be accepted right now; same
            # reachable() rule as require_ready, so the page never offers what is refused.
            'accepts_commands': self.reachable(state, now, in_session=True),
            # Device silent past the local test's hard cap: the run is over and dark.
            'local_ended_by_cap': bool(state['local_capped'] and not self.online(state, now)),
            'age_s': None if state['last_seen'] is None else max(0.0, now - state['last_seen']),
            'boot_id': state['boot_id'],
            'snapshot': state['snapshot'],
            'session_id': state['session_id'],
            'controls_this_session': bool(controller is not None and state['session_id']
                                          and state['controller'] == controller),
            'device_confirmed': state['device_confirmed'],
            'local_test': state['local_test'],
            'execution_unknown': not state['local_capped'] and bool(
                (state['local_possible_until'] is not None and not state['session_id']) or
                (not self.online(state, now) and
                 (state['local_test'] or ((state['snapshot'] or {}).get('local_test') and
                                         (state['snapshot'] or {}).get('active'))))),
            'lease_ms': max(0, int((state['control_expires'] - now) * 1000)) if state['session_id'] else 0,
            'command': None if command is None else {key: value for key, value in command.items()
                                                     if key not in ('queued_at', 'delivered_at', 'controller')},
            'interrupted': state['interrupted'],
            'session_started': state['session_started'],
            'session_ended': state['session_ended'],
            'protocol': PROTOCOL,
            'server_time': time.time(),
        }

    def status(self, owner, device, controller=None):
        with self.lock:
            self.authorize(owner, device)
            state = self.state(device)
            now = self.clock()
            self.expire(state, now)
            return self.view(state, now, controller)

    def devices(self, owner, controller=None):
        with self.lock:
            names = sorted(device for device, bound in self.owners.items() if bound == owner)
            return [self.status(owner, name, controller) for name in names]

    # ---- browser commands ----------------------------------------------

    def command(self, owner, device, controller, body):
        with self.lock:
            self.authorize(owner, device)
            state = self.state(device)
            now = self.clock()
            self.expire(state, now)
            action = body['action']
            request_id = body.get('request_id')
            if action == 'renew':
                return self.renew(state, controller, now, body)
            if not isinstance(request_id, str) or not TOKEN_RE.match(request_id):
                raise QualityError('invalid_request_id')
            replay = state['requests'].get((controller, request_id))
            if replay is not None:
                return dict(replay)
            if action == 'stop':
                result = self.stop(state, controller, now)
            elif action == 'start':
                result = self.start(state, controller, now, body)
            elif action == 'brightness':
                self.require_ready(state, now, body)
                self.require_session(state, controller, now, body)
                if not (state['snapshot'] or {}).get('supports_brightness'):
                    raise QualityError('firmware_incompatible')
                result = self.queue(state, controller, now, 'brightness', 'off', [0, 0, 0])
                state['command']['brightness'] = body['brightness']
                result['brightness'] = body['brightness']
            elif action in ('calibration_preview', 'calibration_restore'):
                self.require_ready(state, now, body)
                self.require_session(state, controller, now, body)
                snapshot = state['snapshot'] or {}
                if not snapshot.get('supports_calibration_preview'):
                    raise QualityError('firmware_incompatible')
                if not state['local_test'] or not snapshot.get('active') or (
                        action == 'calibration_preview' and snapshot.get('mode') != 'locate'):
                    raise QualityError('local_locate_required')
                result = self.queue(state, controller, now, action, 'off', [0, 0, 0])
                if action == 'calibration_preview':
                    state['command']['calibration'] = body['calibration']
                    result['calibration'] = body['calibration']
            elif action == 'calibrate':
                self.require_ready(state, now, body)
                self.require_session(state, controller, now, body)
                if not (state['snapshot'] or {}).get('supports_calibration'):
                    raise QualityError('firmware_incompatible')
                result = self.queue(state, controller, now, 'calibrate', 'off', [0, 0, 0])
                state['command']['calibration'] = body['calibration']
                result['calibration'] = body['calibration']
            else:
                result = self.mode(state, controller, now, body)
            requests = state['requests']
            requests[(controller, request_id)] = dict(result)
            while len(requests) > REQUEST_MEMORY:
                requests.popitem(last=False)
            return result

    def require_ready(self, state, now, body, in_session=True):
        if not self.reachable(state, now, in_session):
            raise QualityError('device_offline')
        snapshot = state['snapshot'] or {}
        if snapshot.get('protocol') != PROTOCOL:
            raise QualityError('firmware_incompatible')
        if body.get('boot_id') != state['boot_id']:
            raise QualityError('stale_boot')

    def require_session(self, state, controller, now, body):
        if not state['session_id']:
            raise QualityError('no_session')
        if state['controller'] != controller:
            raise QualityError('controller_busy')
        if body.get('session_id') != state['session_id']:
            raise QualityError('stale_session')
        if not state['local_execution'] and state['control_expires'] <= now:
            raise QualityError('lease_expired')

    def start(self, state, controller, now, body):
        self.require_ready(state, now, body, in_session=False)
        if state['session_id'] or state['local_possible_until'] is not None:
            raise QualityError('controller_busy')
        local_test = body.get('local_test', False)
        if local_test and not (state['snapshot'] or {}).get('supports_local_test'):
            raise QualityError('firmware_incompatible')
        state['local_test'] = local_test
        state['local_execution'] = False
        state['session_id'] = secrets.token_hex(16)
        state['session_started'] = time.time()
        state['session_ended'] = None
        state['controller'] = controller
        state['control_expires'] = now + CONTROL_LEASE_S
        state['device_confirmed'] = False
        state['interrupted'] = False
        state['requests'].clear()
        result = self.queue(state, controller, now, 'start', 'off', [0, 0, 0])
        state['command']['local_test'] = local_test
        result['local_test'] = local_test
        return result

    def mode(self, state, controller, now, body):
        self.require_ready(state, now, body)
        self.require_session(state, controller, now, body)
        if state['local_test'] and body['mode'] not in LOCAL_MODES:
            raise QualityError('local_mode_forbidden')
        if body['mode'] == 'breath' and (not state['local_test'] or
                not (state['snapshot'] or {}).get('supports_breath')):
            raise QualityError('local_test_required')
        if not state['local_execution']:
            state['control_expires'] = now + CONTROL_LEASE_S
        if body['mode'] == 'locate' and not (state['snapshot'] or {}).get('supports_locate'):
            raise QualityError('firmware_incompatible')
        if body['mode'] == 'follow' and not (state['snapshot'] or {}).get('supports_follow'):
            raise QualityError('firmware_incompatible')
        follow_start_us = body.get('follow_start_us')
        if (body['mode'] == 'follow' and follow_start_us is not None and follow_start_us > 0 and
                not (state['snapshot'] or {}).get('supports_follow_seek')):
            raise QualityError('firmware_incompatible')
        result = self.queue(state, controller, now, 'mode', body['mode'], list(body['color']))
        if body['mode'] == 'locate':
            state['command']['targets'] = list(body['targets'])
            result['targets'] = list(body['targets'])
        if body['mode'] == 'follow' and follow_start_us is not None and follow_start_us > 0:
            state['command']['follow_start_us'] = follow_start_us
            result['follow_start_us'] = follow_start_us
        return result

    def renew(self, state, controller, now, body):
        # Renewal is bound to the live control session, never to a queued command
        # and never to the device having answered yet.
        self.require_session(state, controller, now, body)
        state['control_expires'] = now + CONTROL_LEASE_S
        return {'status': 'renewed', 'session_id': state['session_id'],
                'lease_ms': int(CONTROL_LEASE_S * 1000),
                'device_confirmed': state['device_confirmed']}

    def stop(self, state, controller, now):
        # Stop is always accepted: an offline or wedged device must still be asked
        # to go dark, and the browser lease is dropped either way.
        session = state['session_id']
        # Device ownership was authorized by command(); a new login may stop,
        # but require_session still prevents it from taking over other controls.
        possible_until = state['local_possible_until']
        result = self.queue(state, controller, now, 'stop', 'off', [0, 0, 0], session_id=session)
        self.end_session(state, interrupted=False)
        # Releasing the controller is not evidence that the device stopped.
        state['local_possible_until'] = possible_until
        result['session_id'] = session
        result['online'] = self.online(state, now)
        return result

    def queue(self, state, controller, now, action, mode, color, session_id=None):
        # Durable high-water mark survives restart; adopt legacy firmware ACK floor.
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT sequence FROM quality_command_sequences WHERE device=?',
                             (state['device_id'],)).fetchone()
            sequence = max(row[0] if row else 0, state['sequence'],
                           (state['snapshot'] or {}).get('ack_id', 0)) + 1
            if sequence > 2 ** 53 - 1:
                raise QualityError('command_sequence_exhausted')
            db.execute('INSERT INTO quality_command_sequences VALUES (?,?) '
                       'ON CONFLICT(device) DO UPDATE SET sequence=excluded.sequence',
                       (state['device_id'], sequence))
        state['sequence'] = sequence
        state['command'] = {
            'id': state['sequence'], 'action': action, 'mode': mode, 'color': color,
            'session_id': state['session_id'] if session_id is None else session_id,
            'boot_id': state['boot_id'], 'controller': controller,
            'queued_at': now, 'delivered_at': None, 'status': 'queued'}
        return {'id': state['sequence'], 'action': action, 'mode': mode, 'color': color,
                'status': 'queued', 'session_id': state['command']['session_id'],
                'lease_ms': int(CONTROL_LEASE_S * 1000) if state['local_execution'] else
                            max(0, int((state['control_expires'] - now) * 1000))}

    # ---- device bridge --------------------------------------------------

    def sync(self, device, snapshot):
        with self.lock:
            owner = self.owners.get(device)
            now = self.clock()
            if owner is None:
                self.sightings[device] = now
                self.sightings.move_to_end(device)
                while len(self.sightings) > SIGHTING_MEMORY:
                    self.sightings.popitem(last=False)
                raise QualityError('device_unbound')
            state = self.state(device)
            boot = snapshot['boot_id']
            if state['boot_id'] != boot:
                had_session = bool(state['session_id'])
                state['boot_id'] = boot
                pending = state['command']
                if pending is not None and pending['action'] == 'stop' and pending['status'] == 'queued':
                    pending['boot_id'] = boot
                    pending['delivered_at'] = None
                    pending.pop('delivered_sequence', None)
                else:
                    state['command'] = None
                self.end_session(state, interrupted=had_session)
            elif state['snapshot'] and snapshot['snapshot_sequence'] <= state['snapshot']['snapshot_sequence']:
                raise QualityError('stale_snapshot')
            state['snapshot'] = snapshot
            state['last_seen'] = now
            state['local_capped'] = False
            command = state['command']
            if (command is not None and command['status'] == 'queued' and
                    command['delivered_at'] is not None and command['boot_id'] == boot and
                    snapshot['snapshot_sequence'] > command.get('delivered_sequence', -1) and
                    snapshot['ack_id'] == command['id'] and snapshot['ack_status'] != 'none' and
                    (snapshot['session_id'] == command['session_id'] or
                     command['action'] == 'stop' or snapshot['ack_status'] == 'rejected')):
                command['status'] = snapshot['ack_status']
                if command['action'] == 'stop' and snapshot['ack_status'] == 'executed':
                    state['local_possible_until'] = None
                if command['action'] == 'start' and snapshot['ack_status'] == 'rejected':
                    state['local_possible_until'] = None
                if (state['local_test'] and snapshot['ack_status'] == 'rejected' and
                        not snapshot.get('local_remaining_ms') and snapshot['mode'] == 'off'):
                    state['local_execution'] = False
            if state['session_id'] and snapshot['session_id'] == state['session_id'] and snapshot['active']:
                state['device_confirmed'] = True
                if state['local_test'] and snapshot.get('local_test'):
                    state['local_execution'] = True
            if (state['session_id'] and snapshot['session_id'] == state['session_id'] and
                    snapshot.get('interrupted') and
                    (state['device_confirmed'] or
                     (command is not None and snapshot['ack_id'] == command['id'] and
                      snapshot['ack_status'] != 'none'))):
                self.end_session(state, interrupted=True)
                if command is not None and command['status'] == 'queued':
                    command['status'] = 'expired'
            if (state['session_id'] and state['local_execution'] and
                    snapshot['session_id'] == state['session_id'] and not snapshot['active'] and
                    command is not None and snapshot['ack_id'] >= command['id']):
                self.end_session(state, interrupted=bool(snapshot.get('interrupted')))
            # Only a newly accepted idle snapshot after the last possible local
            # execution window releases a lost start; missing ACK is not a veto.
            if (state['local_possible_until'] is not None and
                    now >= state['local_possible_until'] and not snapshot['active'] and
                    not snapshot.get('local_remaining_ms') and snapshot['mode'] == 'off'):
                if state['session_id']:
                    self.end_session(state, interrupted=bool(snapshot.get('interrupted')))
                else:
                    state['local_possible_until'] = None
                if command is not None and command['status'] == 'queued' and command['action'] != 'stop':
                    command['status'] = 'expired'
            self.expire(state, now)
            lease_ms = max(0, int((state['control_expires'] - now) * 1000)) if state['session_id'] else 0
            if state['session_id'] and state['local_execution']:
                lease_ms = int(CONTROL_LEASE_S * 1000)
            lease_ms = min(DEVICE_LEASE_MAX_MS, lease_ms)
            if snapshot['active'] or (snapshot.get('interrupted') and state['session_id']):
                logging.getLogger('piano.quality').warning(
                    'quality timing device=%s seq=%s active=%s interrupted=%s device_lease=%s server_lease=%s ack=%s',
                    device, snapshot['snapshot_sequence'], snapshot['active'], snapshot.get('interrupted'),
                    snapshot.get('lease_ms'), lease_ms, snapshot['ack_id'])
            deliver = None
            if command is not None and command['status'] == 'queued':
                fresh = now - command['queued_at'] < DELIVERY_WINDOW_S
                owned = command['action'] == 'stop' or (
                    state['session_id'] == command['session_id'] and lease_ms > 0)
                if (fresh or command['action'] == 'stop') and owned:
                    deliver = {'id': command['id'], 'action': command['action'],
                               'mode': command['mode'], 'color': command['color'],
                               'session_id': command['session_id'] or ''}
                    deliver['deadline_ms'] = max(0, min(DEVICE_DEADLINE_MAX_MS, int((command['queued_at'] + DELIVERY_WINDOW_S - now) * 1000)))
                    if command['action'] == 'start':
                        deliver['local_test'] = command.get('local_test', False)
                        if deliver['local_test'] and state['local_possible_until'] is None:
                            state['local_possible_until'] = command['queued_at'] + DELIVERY_WINDOW_S + LOCAL_RUN_S
                    if command['action'] == 'brightness':
                        deliver['brightness'] = command['brightness']
                    if command['mode'] == 'locate':
                        deliver['targets'] = command['targets']
                    if command['mode'] == 'follow' and command.get('follow_start_us'):
                        deliver['follow_start_us'] = command['follow_start_us']
                    if command['action'] in ('calibrate', 'calibration_preview'):
                        deliver['calibration'] = command['calibration']
                    command['delivered_at'] = now
                    command['delivered_sequence'] = snapshot['snapshot_sequence']
                else:
                    command['status'] = 'expired'
            return {'protocol': PROTOCOL, 'boot_id': boot,
                    'session_id': state['session_id'] or '',
                    'lease_ms': lease_ms, 'command': deliver}

    # ---- reports --------------------------------------------------------

    def coverage(self, snapshot):
        keys = (snapshot or {}).get('keys') or []
        pedals = (snapshot or {}).get('pedals') or []
        return {
            'keys_total': KEYS,
            'keys_complete': sum(1 for key in keys if key.get('complete')),
            'keys_missing': [21 + index for index, key in enumerate(keys) if not key.get('complete')],
            'pedals_total': PEDALS,
            'pedals_complete': sum(1 for pedal in pedals if pedal.get('complete')),
            'max_held': (snapshot or {}).get('max_held'),
            'input_epoch': (snapshot or {}).get('input_epoch'),
            'input_sequence': (snapshot or {}).get('input_sequence'),
        }

    def save_report(self, owner, device, visual, controller=None, *, observations=None,
                    observed_boot=None, observed_started=None):
        with self.lock:
            report = self.status(owner, device, controller)
            if observations and (observed_boot != report['boot_id'] or
                                 observed_started != report['session_started']):
                raise QualityError('stale_observation')
            report['visual_checks'] = dict(visual)
            report['coverage'] = self.coverage(report['snapshot'])
            report['input_record'] = self.input_record(report['snapshot'])
            report['led_record'] = self.empty_led_record()
            for item in observations or []:
                entry = report['led_record']['keys'][item['midi'] - 21]
                entry.update(status=item['status'], note=item['note'],
                             evidence='human_observation',
                             expected_leds=[(108 - item['midi']) * 2, (108 - item['midi']) * 2 + 1])
            report['led_record']['observations'] = list(observations or [])
            report['physical_verified'] = False
            report['evidence_boundary'] = {
                'device_receipt': 'device_reported_only',
                'human_observation': 'required_separately',
                'led_mapping': 'unverified_until_physical_calibration',
            }
            report['note'] = ('Input coverage and command status are device/server observations; '
                              'lamp appearance and LED mapping require separate human observation. '
                              'Unverified items are not a pass.')
            report_id = secrets.token_hex(16)
            created = time.time()
            with closing(sqlite3.connect(self.path)) as db, db:
                db.execute('INSERT INTO quality_reports VALUES (?,?,?,?,?)',
                           (report_id, owner, device, created, json.dumps(report)))
            return {'id': report_id, 'device_id': device, 'created': created, 'report': report}

    def reports(self, owner):
        with self.lock, closing(sqlite3.connect(self.path)) as db:
            return [{'id': row[0], 'device_id': row[1], 'created': row[2], 'report': json.loads(row[3])}
                    for row in db.execute(
                        'SELECT id,device,created,report FROM quality_reports WHERE owner=? '
                        'ORDER BY created DESC LIMIT ?', (owner, REPORT_LIMIT))]
