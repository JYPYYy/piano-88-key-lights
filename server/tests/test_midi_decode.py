"""Hand-authored SMF bytes; no production encoder or library round-trip oracle."""
import hashlib
import json
import struct
import sys
from dataclasses import replace
from pathlib import Path

import pytest
from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.midi_import import import_midi, preflight_smf
from app.midi_decode import _decode_tracks
from app.music_schema import Limits, MidiImportError


def container(*tracks, kind=None, ppq=480):
    # Only wrap literal payloads; intentionally no MIDI event encoder.
    return (b'MThd' + struct.pack('>IHHH', 6, int(len(tracks) > 1) if kind is None else kind,
                                 len(tracks), ppq)
            + b''.join(b'MTrk' + struct.pack('>I', len(t)) + t for t in tracks))


EOT = bytes.fromhex('00 ff 2f 00')
SHORT = bytes.fromhex('00 90 3c 5a 83 60 80 3c 00') + EOT
# A conductor track supplies all tempo changes, separate from notes and pedal.
CONDUCTOR = bytes.fromhex('00 ff 51 03 07 a1 20 00 ff 58 04 03 03 18 08 '
                          '00 ff 59 02 fe 01 83 60 ff 51 03 0f 42 40 '
                          '87 40 ff 2f 00')
PERFORMANCE = bytes.fromhex('00 91 3c 64 81 70 b1 40 7f '
                           '85 50 91 3c 00 83 60 b1 40 00') + EOT


def rejects(payload, code, **kwargs):
    with pytest.raises(MidiImportError) as caught:
        import_midi(container(payload), **kwargs)
    assert caught.value.code == code
    return caught.value


def test_literal_multitrack_tempo_pedal_velocity_zero_golden():
    raw = container(CONDUCTOR, PERFORMANCE)
    p = import_midi(raw)
    expected = {
        'schema_version': 'midi-preview-v1',
        'pairing_policy': 'track-channel-pitch-fifo-source-order-v1',
        'status': 'review_required',
        'timeline': {'ppq': 480, 'total_ticks': 1440,
                     'tempo_map': [{'tick': 0, 'microseconds_per_quarter': 500000, 'source': 'file'},
                                   {'tick': 480, 'microseconds_per_quarter': 1000000, 'source': 'file'}],
                     'meter_map': [{'tick': 0, 'numerator': 3, 'denominator': 8, 'source': 'file'}],
                     'key_signature_map': [{'tick': 0, 'sharps_flats': -2, 'minor': True}]},
        'tracks': [0, 1],
        'notes': [{'note_id': 't1:e0', 'start_tick': 0, 'duration_tick': 960,
                   'pitch': 60, 'velocity': 100, 'release_velocity': 0,
                   'track_id': 1, 'channel': 1, 'hand': 'unknown'}],
        'pedal_events': [{'tick': 240, 'track_id': 1, 'sequence': 1, 'channel': 1, 'value': 127},
                         {'tick': 1440, 'track_id': 1, 'sequence': 3, 'channel': 1, 'value': 0}],
        'warnings': []}
    assert p.canonical_payload() == expected
    assert p.timeline.duration_us == 2500000
    assert p.original_asset_hash == hashlib.sha256(raw).hexdigest()
    assert p.canonical_hash == hashlib.sha256(json.dumps(
        expected, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    assert p == import_midi(raw)
    with pytest.raises(ValidationError):
        p.notes[0].pitch = 61
    assert isinstance(p.notes, tuple) and isinstance(p.timeline.tempo_map, tuple)


def test_running_status_fifo_and_source_sequences():
    raw = container(bytes.fromhex('00 c2 01 00 02 00 92 3c 50 0a 3c 60 '
                                  '0a 3c 00 0a 82 3c 07') + EOT)
    p = import_midi(raw)
    assert [(n.note_id, n.start_tick, n.duration_tick, n.release_velocity) for n in p.notes] == [
        ('t0:e2', 0, 20, 0), ('t0:e3', 10, 20, 7)]
    assert all(n.channel == 2 and n.hand == 'unknown' for n in p.notes)
    assert {w.code: w.count for w in p.warnings} == {
        'program_change_ignored': 2, 'overlapping_same_pitch_fifo': 1}


def test_all_channel_families_and_opaque_payloads():
    prefix = bytes.fromhex('00 a0 3c 12 00 d0 20 00 e0 00 40 00 c0 05 '
                           '00 ff 01 02 ff 80 00 ff 7f 01 ff '
                           '00 f0 03 01 02 f7 00 f7 02 ff 90 '
                           '00 b0 01 55 00 b0 7b 00')
    p = import_midi(container(prefix + SHORT))
    assert p.notes[0].note_id == 't0:e10'
    assert {w.code: w.count for w in p.warnings} == {
        'poly_pressure_ignored': 1, 'channel_pressure_ignored': 1,
        'pitch_bend_ignored': 1, 'program_change_ignored': 1,
        'text_ignored': 1, 'unknown_meta_ignored': 1, 'sysex_ignored': 2,
        'controller_ignored': 1, 'cc123_ignored': 1}


@pytest.mark.parametrize('hex_data,code', [
    ('', 'missing_end_of_track'), ('00', 'truncated_event'),
    ('81', 'truncated_event'), ('81 80 80 80 00', 'invalid_vlq'),
    ('00 90 3c', 'truncated_event'), ('00 90 3c ff', 'invalid_data_byte'),
    ('00 3c 40', 'invalid_running_status'), ('00 f1 00', 'invalid_status'),
    ('00 f8', 'invalid_status'), ('00 f4', 'invalid_status'),
    ('00 ff 80 00', 'invalid_meta_type'),
    ('00 ff 01 81 80 80 80 00', 'invalid_vlq'),
    ('00 ff 01 7f 00', 'truncated_payload'), ('00 f0 7f 00', 'truncated_payload'),
    ('00 ff 51 02 01 01', 'invalid_meta_length'),
    ('00 ff 51 03 00 00 00', 'invalid_tempo'),
    ('00 ff 58 04 00 02 18 08', 'invalid_meter'),
    ('00 ff 58 04 04 ff 18 08', 'unsupported_meter'),
    ('00 ff 59 02 08 00', 'invalid_key_signature'),
    ('00 ff 59 02 00 02', 'invalid_key_signature'),
    ('00 ff 20 01 10', 'invalid_channel_prefix'),
    ('00 ff 2f 01 00', 'invalid_meta_length'),
    ('00 ff 2f 00 00', 'data_after_end_of_track'),
    ('00 90 3c 40 01 80 3c 00', 'missing_end_of_track'),
    ('00 90 3c 40 00 ff 01 00 01 3c 00', 'invalid_running_status'),
    ('00 90 3c 40 00 f0 00 01 3c 00', 'invalid_running_status'),
])
def test_malformed_event_diagnostics(hex_data, code):
    e = rejects(bytes.fromhex(hex_data), code)
    assert e.track == 0 and isinstance(e.event, int)


def test_running_status_never_crosses_tracks():
    with pytest.raises(MidiImportError, match='invalid_running_status'):
        import_midi(container(SHORT, bytes.fromhex('00 3c 40') + EOT))


def test_limits_before_next_event_or_note_allocation(monkeypatch):
    import app.midi_decode as decoder
    created = []
    original = decoder.DecodedEvent
    def observed(*args, **kwargs):
        created.append(args)
        return original(*args, **kwargs)
    monkeypatch.setattr(decoder, 'DecodedEvent', observed)
    # Malformed next event must not even be read once budget has run out.
    rejects(bytes.fromhex('00 ff 01 00 ff'), 'event_limit',
            limits=replace(Limits(), max_events=1))
    assert len(created) == 1
    created.clear()
    rejects(bytes.fromhex('00 90 3c 40 00 90 40 40'), 'note_limit',
            limits=replace(Limits(), max_notes=1))
    assert len(created) == 1
    created.clear()
    rejects(bytes.fromhex('81 00 90 3c 40'), 'tick_limit',
            limits=replace(Limits(), max_tick=127))
    assert not created


def test_exact_limits_and_complete_later_track_tempo():
    raw = container(SHORT)
    p = import_midi(raw)
    canonical_size = len(json.dumps(p.canonical_payload(), sort_keys=True,
                                   separators=(',', ':')).encode())
    limits = replace(Limits(), max_bytes=len(raw), max_tracks=1, max_events=3,
                     max_notes=1, max_tick=480, max_duration_us=500000,
                     max_canonical_bytes=canonical_size)
    assert import_midi(raw, limits) == p
    for field, value, code in [('max_bytes', len(raw)-1, 'input_too_large'),
                               ('max_events', 2, 'event_limit'), ('max_tick', 479, 'tick_limit'),
                               ('max_duration_us', 499999, 'duration_limit'),
                               ('max_canonical_bytes', canonical_size-1, 'canonical_size_limit')]:
        with pytest.raises(MidiImportError, match=code):
            import_midi(raw, replace(limits, **{field: value}))
    faster = bytes.fromhex('00 ff 51 03 01 86 a0') + EOT
    p = import_midi(container(SHORT, faster), replace(Limits(), max_duration_us=100000))
    assert p.timeline.duration_us == 100000


def test_global_event_budget_counts_empty_meta_and_eot():
    raw = container(EOT, SHORT)
    with pytest.raises(MidiImportError) as caught:
        import_midi(raw, replace(Limits(), max_events=3))
    assert (caught.value.code, caught.value.track, caught.value.event) == ('event_limit', 1, 2)
    rejects(bytes.fromhex('00 ff 01 00') * 1000 + SHORT, 'event_limit',
            limits=replace(Limits(), max_events=10))


def test_opaque_payload_is_not_copied_or_decoded():
    # 16384-byte text; skip arbitrary binary safely, count as one source event.
    raw = container(bytes.fromhex('00 ff 01 81 80 00') + b'\xff' * 16384 + SHORT)
    _, tracks, _ = preflight_smf(raw)
    stream = _decode_tracks(raw, tracks, Limits())
    event = next(stream)
    assert event.kind == 'text' and not hasattr(event, 'data')
    assert import_midi(raw).notes[0].note_id == 't0:e1'


def test_container_rejections_and_nonbytes():
    for data, code in [(bytearray(container(SHORT)), 'invalid_input_type'),
                       (container(SHORT, kind=2), 'unsupported_smf_type'),
                       (container(SHORT, ppq=0xe728), 'unsupported_smpte'),
                       (container(SHORT, SHORT, kind=0), 'invalid_track_count'),
                       (container(SHORT)[:-1], 'truncated_track'),
                       (container(SHORT) + b'x', 'trailing_data')]:
        with pytest.raises(MidiImportError, match=code):
            import_midi(data)


@pytest.mark.parametrize('payload,code', [
    (bytes.fromhex('81'), 'truncated_event'),
    (bytes.fromhex('00 90 3c'), 'truncated_event'),
    (bytes.fromhex('00 ff 01 03 41'), 'truncated_payload'),
    (bytes.fromhex('00 f0 03 41'), 'truncated_payload'),
])
def test_event_cannot_read_into_next_track(payload, code):
    with pytest.raises(MidiImportError) as caught:
        import_midi(container(payload, SHORT))
    assert (caught.value.code, caught.value.track, caught.value.event) == (code, 0, 0)


def test_accumulated_ticks_global_notes_and_maximum_vlq():
    rejects(bytes.fromhex('40 ff 01 00 40 ff 01 00') + SHORT, 'tick_limit',
            limits=replace(Limits(), max_tick=127))
    with pytest.raises(MidiImportError) as caught:
        import_midi(container(SHORT, SHORT), replace(Limits(), max_notes=1))
    assert (caught.value.code, caught.value.track, caught.value.event) == ('note_limit', 1, 0)
    # Largest legal VLQ = 0x0fffffff. Fastest tempo keeps duration in budget.
    raw = container(bytes.fromhex('00 ff 51 03 00 00 01 00 90 3c 40 '
                                  'ff ff ff 7f 80 3c 00') + EOT)
    p = import_midi(raw)
    assert p.timeline.total_ticks == p.notes[0].duration_tick == 0x0fffffff
    assert p.timeline.duration_us == 0x0fffffff // 480


def test_payload_skip_never_slices_input():
    class SliceGuard(bytes):
        def __getitem__(self, key):
            if isinstance(key, slice):
                raise AssertionError('scanner must not copy any input payload')
            return super().__getitem__(key)
    # Container preflight intentionally slices tiny chunk IDs; isolate scanner.
    raw = SliceGuard(container(bytes.fromhex('00 ff 01 81 80 00') + b'x' * 16384 + SHORT))
    events = list(_decode_tracks(raw, 1, Limits()))
    assert len(events) == 4 and events[0].kind == 'text'


def test_same_tick_conflicting_maps_and_source_order_rejected():
    a = bytes.fromhex('00 ff 51 03 07 a1 20') + SHORT
    b = bytes.fromhex('00 ff 51 03 0f 42 40') + EOT
    with pytest.raises(MidiImportError, match='conflicting_tempo'):
        import_midi(container(a, b))
    rejects(bytes.fromhex('00 90 3c 40 00 80 3c 00') + EOT, 'nonpositive_note_duration')
