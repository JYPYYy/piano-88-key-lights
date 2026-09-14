"""Isolated, in-memory simulator API; never mounted by the production app."""
import hashlib
import json
import threading
import time
import uuid

from fastapi import Request
from pydantic import BaseModel, ConfigDict, Field

from .music_library import LibraryError
from .music_library_api import create_app
from .midi_import import tick_to_us
from .music_schema import TempoPoint


class LoadRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    revision_id: str = Field(min_length=1, max_length=128)
    a_us: int = Field(ge=0)
    b_us: int = Field(gt=0)


class DigestRequest(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    segment_hash: str = Field(pattern=r'^[0-9a-f]{64}$')


def digest(segment):
    return hashlib.sha256(json.dumps(segment, sort_keys=True, separators=(',', ':'),
                                     ensure_ascii=True).encode()).hexdigest()


def create_simulation_app(path, *, subject_resolver=None, clock=time.monotonic):
    app = create_app(path, subject_resolver=subject_resolver)
    sessions = {}
    lock = threading.Lock()

    def expire():
        now = clock()
        for session_id in list(sessions):
            if now >= sessions[session_id]['expires_at']:
                del sessions[session_id]

    def owned(subject, session_id):
        expire()
        record = sessions.get(session_id)
        if not record or record['subject'] != subject:
            raise LibraryError('practice_session_not_found', 404)
        return record

    def public(record):
        return {key: value for key, value in record.items() if key not in ('subject', 'expires_at')}

    @app.post('/music/v1/simulation/sessions')
    def load(body: LoadRequest, request: Request):
        revision = app.state.library.read_revision(request.state.subject, body.revision_id)
        if revision['status'] != 'approved':
            raise LibraryError('approved_revision_required', 409)
        preview = revision['preview']
        if not body.a_us < body.b_us <= preview['timeline']['duration_us'] or body.b_us - body.a_us > 30_000_000:
            raise LibraryError('invalid_simulation_range', 422)
        tempos = [TempoPoint.model_validate(point) for point in preview['timeline']['tempo_map']]
        notes = []
        for note in preview['notes']:
            start = tick_to_us(note['start_tick'], preview['timeline']['ppq'], tempos)
            end = tick_to_us(note['start_tick'] + note['duration_tick'], preview['timeline']['ppq'], tempos)
            if start < body.a_us < end or body.a_us <= start < body.b_us < end:
                raise LibraryError('range_crosses_sustained_note', 422)
            if body.a_us <= start < body.b_us:
                if not 21 <= note['pitch'] <= 108:
                    raise LibraryError('outside_keyboard', 422)
                notes.append({'pitch': note['pitch'], 'start_us': start, 'end_us': end})
        if not notes or len(notes) > 256:
            raise LibraryError('simulation_note_capacity', 422)
        pedal_initial = {}
        pedal_events = []
        for event in sorted(preview.get('pedal_events', []),
                            key=lambda item: (item['tick'], item['track_id'], item['sequence'])):
            event_us = tick_to_us(event['tick'], preview['timeline']['ppq'], tempos)
            if event_us < body.a_us:
                pedal_initial[event['channel']] = event['value']
            elif event_us < body.b_us:
                pedal_events.append({**event, 'time_us': event_us})
        segment = {'schema': 'piano-sim-segment-v1', 'revision_id': body.revision_id,
                   'canonical_hash': preview['canonical_hash'], 'a_us': body.a_us,
                   'b_us': body.b_us, 'notes': notes,
                   'pedal_initial': [{'channel': channel, 'value': value}
                                     for channel, value in sorted(pedal_initial.items())],
                   'pedal_events': pedal_events}
        with lock:
            expire()
            if len(sessions) >= 128:
                raise LibraryError('simulation_capacity', 503)
            session_id = uuid.uuid4().hex
            record = {'subject': request.state.subject, 'session_id': session_id,
                      'expires_at': clock() + 1800, 'lifetime_seconds': 1800,
                      'device_id': 'sim-' + session_id, 'simulated': True,
                      'label': '模拟设备 · 非真琴验收', 'state': 'received',
                      'segment': segment, 'segment_hash': digest(segment)}
            sessions[session_id] = record
            return public(record)

    @app.get('/music/v1/simulation/sessions/{session_id}')
    def status(session_id: str, request: Request):
        with lock:
            return public(owned(request.state.subject, session_id))

    @app.post('/music/v1/simulation/sessions/{session_id}/ack-loaded')
    def acknowledge(session_id: str, body: DigestRequest, request: Request):
        with lock:
            record = owned(request.state.subject, session_id)
            if body.segment_hash != record['segment_hash'] or digest(record['segment']) != body.segment_hash:
                raise LibraryError('segment_hash_mismatch', 409)
            if record['state'] not in ('received', 'loaded'):
                raise LibraryError('invalid_simulation_state', 409)
            record['state'] = 'loaded'
            return public(record)

    @app.post('/music/v1/simulation/sessions/{session_id}/start')
    def start(session_id: str, body: DigestRequest, request: Request):
        with lock:
            record = owned(request.state.subject, session_id)
            if record['state'] != 'loaded':
                raise LibraryError('matching_loaded_segment_required', 409)
            if body.segment_hash != record['segment_hash']:
                raise LibraryError('segment_hash_mismatch', 409)
            # This is a simulator handshake, not a device lease or physical release proof.
            record['state'] = 'simulating'
            return public(record)

    return app
