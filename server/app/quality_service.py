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
CONTROL_LEASE_S = 3.0     # matches the firmware lease; the browser renews well inside it
DELIVERY_WINDOW_S = 3.0   # a command the device never picked up expires instead of running late
REQUEST_MEMORY = 32       # replayed request ids kept per device, bounded
SIGHTING_MEMORY = 16      # unbound devices remembered so an operator can bind them
REPORT_LIMIT = 50
MODES = ('off', 'solid', 'echo', 'scan', 'key_scan', 'random', 'random_color', 'locate',
         'follow')
ACTIONS = ('start', 'stop', 'renew', 'mode')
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
                'requests': OrderedDict()}
        return current

    def end_session(self, state, interrupted):
        had_session = bool(state['session_id'])
        state['session_id'] = None
        state['controller'] = None
        if had_session or state['session_started'] is not None:
            state['session_ended'] = time.time()
        state['control_expires'] = 0.0
        state['device_confirmed'] = False
        state['interrupted'] = interrupted
        state['requests'].clear()

    def expire(self, state, now):
        if state['session_id'] and state['control_expires'] <= now:
            self.end_session(state, interrupted=True)

    def online(self, state, now):
        return state['last_seen'] is not None and now - state['last_seen'] < OFFLINE_AFTER_S

    def view(self, state, now, controller=None):
        command = state['command']
        return {
            'device_id': state['device_id'],
            'online': self.online(state, now),
            'age_s': None if state['last_seen'] is None else max(0.0, now - state['last_seen']),
            'boot_id': state['boot_id'],
            'snapshot': state['snapshot'],
            'session_id': state['session_id'],
            'controls_this_session': bool(controller is not None and state['session_id']
                                          and state['controller'] == controller),
            'device_confirmed': state['device_confirmed'],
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

    def require_ready(self, state, now, body):
        if not self.online(state, now):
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
        if state['control_expires'] <= now:
            raise QualityError('lease_expired')

    def start(self, state, controller, now, body):
        self.require_ready(state, now, body)
        if state['session_id'] and state['controller'] != controller:
            raise QualityError('controller_busy')
        state['session_id'] = secrets.token_hex(16)
        state['session_started'] = time.time()
        state['session_ended'] = None
        state['controller'] = controller
        state['control_expires'] = now + CONTROL_LEASE_S
        state['device_confirmed'] = False
        state['interrupted'] = False
        state['requests'].clear()
        return self.queue(state, controller, now, 'start', 'off', [0, 0, 0])

    def mode(self, state, controller, now, body):
        self.require_ready(state, now, body)
        self.require_session(state, controller, now, body)
        state['control_expires'] = now + CONTROL_LEASE_S
        if body['mode'] == 'locate' and not (state['snapshot'] or {}).get('supports_locate'):
            raise QualityError('firmware_incompatible')
        if body['mode'] == 'follow' and not (state['snapshot'] or {}).get('supports_follow'):
            raise QualityError('firmware_incompatible')
        result = self.queue(state, controller, now, 'mode', body['mode'], list(body['color']))
        if body['mode'] == 'locate':
            state['command']['targets'] = list(body['targets'])
            result['targets'] = list(body['targets'])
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
        if session and state['controller'] not in (None, controller):
            raise QualityError('controller_busy')
        result = self.queue(state, controller, now, 'stop', 'off', [0, 0, 0], session_id=session)
        self.end_session(state, interrupted=False)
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
                'lease_ms': max(0, int((state['control_expires'] - now) * 1000))}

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
                state['command'] = None
                self.end_session(state, interrupted=had_session)
            elif state['snapshot'] and snapshot['snapshot_sequence'] <= state['snapshot']['snapshot_sequence']:
                raise QualityError('stale_snapshot')
            state['snapshot'] = snapshot
            state['last_seen'] = now
            command = state['command']
            if (command is not None and command['status'] == 'queued' and
                    command['delivered_at'] is not None and command['boot_id'] == boot and
                    snapshot['snapshot_sequence'] > command.get('delivered_sequence', -1) and
                    snapshot['ack_id'] == command['id'] and snapshot['ack_status'] != 'none' and
                    (snapshot['session_id'] == command['session_id'] or
                     command['action'] == 'stop' or snapshot['ack_status'] == 'rejected')):
                command['status'] = snapshot['ack_status']
            if state['session_id'] and snapshot['session_id'] == state['session_id'] and snapshot['active']:
                state['device_confirmed'] = True
            if (state['session_id'] and snapshot['session_id'] == state['session_id'] and
                    snapshot.get('interrupted') and
                    (state['device_confirmed'] or
                     (command is not None and snapshot['ack_id'] == command['id'] and
                      snapshot['ack_status'] != 'none'))):
                self.end_session(state, interrupted=True)
                if command is not None and command['status'] == 'queued':
                    command['status'] = 'expired'
            self.expire(state, now)
            lease_ms = max(0, int((state['control_expires'] - now) * 1000)) if state['session_id'] else 0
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
                if fresh and owned:
                    deliver = {'id': command['id'], 'action': command['action'],
                               'mode': command['mode'], 'color': command['color'],
                               'session_id': command['session_id'] or ''}
                    if command['mode'] == 'locate':
                        deliver['targets'] = command['targets']
                    if command['action'] == 'calibrate':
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
