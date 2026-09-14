"""Pure, bounded SMF bytes import and immutable MIDI preview normalization.

No files, URLs, processes, application authentication or database access.
"""
import hashlib
import json
import struct
from collections import Counter, defaultdict, deque
from fractions import Fraction
from itertools import islice
from typing import Iterable
from pydantic import BaseModel


def _canonical_chunks(value):
    """Walk one field/item at a time; never recursively model_dump a preview.

    All scalar strings in this contract are bounded IDs/enums. Container key
    lists are small schema fields, not an input-sized recursive dictionary copy.
    """
    if isinstance(value, BaseModel):
        names = sorted(type(value).model_fields)
        yield "{"
        first = True
        for name in names:
            if isinstance(value, Timeline) and name == "duration_us":
                continue
            if not first:
                yield ","
            first = False
            yield json.dumps(name, ensure_ascii=True)
            yield ":"
            yield from _canonical_chunks(getattr(value, name))
        yield "}"
    elif isinstance(value, dict):
        yield "{"
        for index, name in enumerate(sorted(value)):
            if index:
                yield ","
            yield json.dumps(name, ensure_ascii=True)
            yield ":"
            yield from _canonical_chunks(value[name])
        yield "}"
    elif isinstance(value, (tuple, list)):
        yield "["
        for index, item in enumerate(value):
            if index:
                yield ","
            yield from _canonical_chunks(item)
        yield "]"
    else:
        yield json.dumps(value, ensure_ascii=True, allow_nan=False, separators=(",", ":"))


def _canonical_digest(payload, max_bytes):
    """Reject as soon as the next token exceeds budget; no full JSON buffer.

    This bounds serialized output traversal, not the total process memory peak.
    """
    digest, size = hashlib.sha256(), 0
    for chunk in _canonical_chunks(payload):
        encoded = chunk.encode("ascii")
        size += len(encoded)
        if size > max_bytes:
            raise MidiImportError("canonical_size_limit")
        digest.update(encoded)
    return digest.hexdigest()

from .music_schema import (DecodedEvent, KeyPoint, Limits, MeterPoint,
                           MidiImportError, Note, PedalEvent, Preview,
                           TempoPoint, Timeline, WarningCount)


def _integer(value, lo, hi, code="invalid_event"):
    if type(value) is not int or not lo <= value <= hi:
        raise MidiImportError(code)
    return value


def preflight_smf(data: bytes, limits: Limits = Limits()) -> tuple[int, int, int]:
    """Cheap header/chunk checks BEFORE any third-party decoding/allocation.

    Does NOT validate event encoding, VLQ, running status or EOT. Passing this
    function is not sufficient to feed an unbounded decoder safely.
    """
    if not isinstance(data, bytes):
        raise MidiImportError("invalid_input_type")
    if len(data) > limits.max_bytes:
        raise MidiImportError("input_too_large")
    if len(data) < 14 or data[:4] != b"MThd":
        raise MidiImportError("invalid_smf_header")
    length, kind, tracks, division = struct.unpack_from(">IHHH", data, 4)
    if length != 6:
        raise MidiImportError("unsupported_header_length")
    if kind not in (0, 1):
        raise MidiImportError("unsupported_smf_type")
    if division & 0x8000:
        raise MidiImportError("unsupported_smpte")
    _integer(division, 1, 32767, "invalid_ppq")
    _integer(tracks, 1, limits.max_tracks, "track_limit")
    if kind == 0 and tracks != 1:
        raise MidiImportError("invalid_track_count")
    offset = 14
    for _ in range(tracks):
        if offset + 8 > len(data) or data[offset:offset + 4] != b"MTrk":
            raise MidiImportError("invalid_track_chunk")
        size = struct.unpack_from(">I", data, offset + 4)[0]
        offset += 8 + size
        if offset > len(data):
            raise MidiImportError("truncated_track")
    if offset != len(data):
        raise MidiImportError("trailing_data")
    return kind, tracks, division


def import_midi(data: bytes, limits: Limits = Limits()) -> Preview:
    """Import actual SMF bytes; return a complete review-required preview or fail.

    The bounded scanner streams directly into the existing normalizer. No MIDI
    library builds a full event/payload graph before budgets can be enforced.
    This is a local business interface, not an authenticated upload endpoint.
    """
    from .midi_decode import _decode_tracks

    _, tracks, ppq = preflight_smf(data, limits)
    return normalize_events(_decode_tracks(data, tracks, limits), ppq=ppq,
                            track_count=tracks,
                            original_asset_hash=hashlib.sha256(data).hexdigest(),
                            limits=limits)


def _time_fraction(tick: int, ppq: int, tempos: list[TempoPoint]) -> Fraction:
    units, previous, tempo = 0, 0, 500000
    for point in tempos:
        if point.tick > tick:
            break
        units += (point.tick - previous) * tempo
        previous, tempo = point.tick, point.microseconds_per_quarter
    return Fraction(units + (tick - previous) * tempo, ppq)


def tick_to_us(tick: int, ppq: int, tempos: list[TempoPoint]) -> int:
    """Integral microseconds, floor ONCE after exact piecewise integration.

    Accepts a canonical tempo map produced by normalize_events.
    """
    _integer(tick, 0, 2_147_483_647, "invalid_tick")
    _integer(ppq, 1, 32767, "invalid_ppq")
    return int(_time_fraction(tick, ppq, tempos))


def normalize_events(events: Iterable[DecodedEvent], *, ppq: int,
                     track_count: int, original_asset_hash: str,
                     limits: Limits = Limits()) -> Preview:
    """Normalize a bounded decoded stream, preserving source order for pairing.

    Same-tick on/off is NOT reordered: a newly pressed/released zero-length note
    is rejected instead of consuming a different future note. FIFO keys include
    track, channel and pitch. Inter-track traversal order has no effect on output.
    """
    _integer(ppq, 1, 32767, "invalid_ppq")
    _integer(track_count, 1, limits.max_tracks, "track_limit")
    if (not isinstance(original_asset_hash, str) or len(original_asset_hash) != 64
            or any(c not in "0123456789abcdef" for c in original_asset_hash)):
        raise MidiImportError("invalid_asset_hash")
    active = defaultdict(deque)
    positions = {}
    warnings = Counter()
    notes, pedals = [], []
    tempos, meters, keys = {}, {}, {}
    total_tick = note_count = 0

    def point(target, tick, value, code):
        if tick in target and target[tick] != value:
            raise MidiImportError(code)
        target[tick] = value

    for count, e in enumerate(islice(events, limits.max_events + 1), 1):
        if count > limits.max_events:
            raise MidiImportError("event_limit")
        if not isinstance(e, DecodedEvent):
            raise MidiImportError("invalid_event")
        _integer(e.track, 0, track_count - 1)
        _integer(e.sequence, 0, limits.max_events - 1)
        _integer(e.tick, 0, limits.max_tick, "tick_limit")
        if e.track in positions:
            seq, tick = positions[e.track]
            if e.sequence <= seq or e.tick < tick:
                raise MidiImportError("invalid_source_order", track=e.track, event=e.sequence)
        positions[e.track] = (e.sequence, e.tick)
        total_tick = max(total_tick, e.tick)
        if e.kind in ("note_on", "note_off", "cc"):
            _integer(e.channel, 0, 15)
        if e.kind in ("note_on", "note_off"):
            _integer(e.pitch, 0, 127)
            _integer(e.velocity, 0, 127)
            key = (e.track, e.channel, e.pitch)
            queue = active[key]
            if e.kind == "note_on" and e.velocity > 0:
                note_count += 1
                if note_count > limits.max_notes:
                    raise MidiImportError("note_limit")
                if queue:
                    warnings["overlapping_same_pitch_fifo"] += 1
                if not 21 <= e.pitch <= 108:
                    warnings["outside_piano_range"] += 1
                queue.append(e)
            else:
                if not queue:
                    raise MidiImportError("orphan_note_off", track=e.track, event=e.sequence)
                start = queue.popleft()
                if e.tick <= start.tick:
                    raise MidiImportError("nonpositive_note_duration", track=e.track, event=e.sequence)
                notes.append(Note(note_id=f"t{start.track}:e{start.sequence}",
                                  start_tick=start.tick, duration_tick=e.tick - start.tick,
                                  pitch=e.pitch, velocity=start.velocity,
                                  release_velocity=e.velocity, track_id=e.track, channel=e.channel))
        elif e.kind == "tempo":
            _integer(e.value, 1, 0xffffff, "invalid_tempo")
            point(tempos, e.tick, e.value, "conflicting_tempo")
        elif e.kind == "meter":
            _integer(e.numerator, 1, 255, "invalid_meter")
            _integer(e.denominator, 1, 128, "unsupported_meter")
            if e.denominator & (e.denominator - 1):
                raise MidiImportError("invalid_meter")
            point(meters, e.tick, (e.numerator, e.denominator), "conflicting_meter")
        elif e.kind == "key_signature":
            _integer(e.key, -7, 7, "invalid_key_signature")
            if type(e.minor) is not bool:
                raise MidiImportError("invalid_key_signature")
            point(keys, e.tick, (e.key, e.minor), "conflicting_key_signature")
        elif e.kind == "cc":
            _integer(e.pitch, 0, 127)  # Controller number; value is its raw data.
            _integer(e.value, 0, 127)
            if e.pitch == 64:
                pedals.append(PedalEvent(tick=e.tick, track_id=e.track,
                                        sequence=e.sequence, channel=e.channel, value=e.value))
            else:
                warnings["cc123_ignored" if e.pitch == 123 else "controller_ignored"] += 1
        elif e.kind in ("sysex", "program_change", "pitch_bend", "text", "unknown_meta",
                        "poly_pressure", "channel_pressure"):
            warnings[e.kind + "_ignored"] += 1
        elif e.kind != "end_of_track":
            raise MidiImportError("unsupported_decoded_event")

    if any(active.values()):
        raise MidiImportError("dangling_note_on")
    if not notes:
        raise MidiImportError("no_notes")
    tempo_map = [TempoPoint(tick=t, microseconds_per_quarter=v, source="file")
                 for t, v in sorted(tempos.items())]
    if 0 not in tempos:
        tempo_map.insert(0, TempoPoint(tick=0, microseconds_per_quarter=500000, source="default"))
    meter_map = [MeterPoint(tick=t, numerator=v[0], denominator=v[1], source="file")
                 for t, v in sorted(meters.items())]
    if 0 not in meters:
        meter_map.insert(0, MeterPoint(tick=0, numerator=4, denominator=4, source="default"))
    # Final semantic check: earlier tracks may not contain the complete tempo map.
    duration = _time_fraction(total_tick, ppq, tempo_map)
    if duration > limits.max_duration_us:
        raise MidiImportError("duration_limit")
    payload = dict(
        schema_version="midi-preview-v1",
        pairing_policy="track-channel-pitch-fifo-source-order-v1",
        status="review_required",
        timeline=Timeline(ppq=ppq, total_ticks=total_tick, duration_us=int(duration),
                          tempo_map=tuple(tempo_map), meter_map=tuple(meter_map),
                          key_signature_map=tuple(KeyPoint(tick=t, sharps_flats=v[0], minor=v[1])
                                                  for t, v in sorted(keys.items()))),
        tracks=tuple(range(track_count)),
        notes=tuple(sorted(notes, key=lambda n: (n.start_tick, n.track_id, n.channel, n.pitch, n.note_id))),
        pedal_events=tuple(sorted(pedals, key=lambda p: (p.tick, p.track_id, p.sequence))),
        warnings=tuple(WarningCount(code=k, count=v) for k, v in sorted(warnings.items())))
    canonical_hash = _canonical_digest(payload, limits.max_canonical_bytes)
    return Preview(original_asset_hash=original_asset_hash,
                   canonical_hash=canonical_hash, **payload)
