"""Bounded SMF event scanner, not a synthesizer or general MIDI file editor.

The caller preflights the container before entering _decode_tracks. Track payloads
are never copied; ignored meta/SysEx payloads are skipped by checked offsets.
Every source event (including EOT/ignored messages) consumes the global budget.
Running status is track-local and cancelled by meta and SysEx events. System
common/realtime statuses are not SMF events and are rejected. EOT is mandatory
and final. Known fixed-size meta events must have their specified lengths.
"""
import struct
from typing import Iterator

from .music_schema import DecodedEvent, Limits, MidiImportError


class _Reader:
    def __init__(self, data: bytes, start: int, end: int, track: int):
        self.data, self.pos, self.end = data, start, end
        self.track, self.sequence = track, 0

    def fail(self, code):
        raise MidiImportError(code, track=self.track, event=self.sequence)

    def byte(self):
        if self.pos >= self.end:
            self.fail("truncated_event")
        value = self.data[self.pos]
        self.pos += 1
        return value

    def vlq(self):
        value = 0
        for _ in range(4):
            byte = self.byte()
            value = (value << 7) | (byte & 127)
            if byte < 128:
                return value
        self.fail("invalid_vlq")

    def payload(self, size):
        if size > self.end - self.pos:
            self.fail("truncated_payload")
        start = self.pos
        self.pos += size
        return start

    def channel_data(self):
        value = self.byte()
        if value >= 128:
            self.fail("invalid_data_byte")
        return value


# Extra bytes on these known messages are rejected rather than silently ignored.
_META_LENGTHS = {0x00: 2, 0x20: 1, 0x21: 1, 0x2f: 0, 0x51: 3,
                 0x54: 5, 0x58: 4, 0x59: 2}


def _decode_tracks(data: bytes, track_count: int, limits: Limits) -> Iterator[DecodedEvent]:
    """Private streaming seam; only use after preflight_smf on the same bytes.

    No event list, text decoding, arbitrary-size integer, or payload allocation.
    Note budget is checked before yielding each positive-velocity NoteOn; the
    normalizer independently enforces it too. Duration needs the complete global
    tempo map and is checked there, not incorrectly against a track-local tempo.
    """
    offset = 14
    count = note_count = 0
    for track in range(track_count):
        size = struct.unpack_from(">I", data, offset + 4)[0]
        start = offset + 8
        offset = start + size
        r = _Reader(data, start, offset, track)
        tick = running = 0
        ended = False
        while r.pos < r.end:
            if count >= limits.max_events:
                r.fail("event_limit")
            count += 1
            tick += r.vlq()
            if tick > limits.max_tick:
                r.fail("tick_limit")
            status = r.byte()
            if status < 128:
                if not running:
                    r.fail("invalid_running_status")
                r.pos -= 1
                status = running
            fields = {}
            channel = 0
            if 0x80 <= status <= 0xef:
                running = status
                family, channel = status >> 4, status & 15
                first = r.channel_data()
                second = r.channel_data() if family not in (0xc, 0xd) else 0
                if family in (0x8, 0x9):
                    kind = "note_on" if family == 0x9 else "note_off"
                    fields = dict(pitch=first, velocity=second)
                    if family == 0x9 and second:
                        note_count += 1
                        if note_count > limits.max_notes:
                            r.fail("note_limit")
                elif family == 0xb:
                    kind, fields = "cc", dict(pitch=first, value=second)
                else:
                    kind = {0xa: "poly_pressure", 0xc: "program_change",
                            0xd: "channel_pressure", 0xe: "pitch_bend"}[family]
            elif status in (0xf0, 0xf7):
                running = 0
                r.payload(r.vlq())
                kind = "sysex"
            elif status == 0xff:
                running = 0
                meta = r.byte()
                if meta >= 128:
                    r.fail("invalid_meta_type")
                length = r.vlq()
                if meta in _META_LENGTHS and length != _META_LENGTHS[meta]:
                    r.fail("invalid_meta_length")
                pos = r.payload(length)
                kind = "text" if 1 <= meta <= 9 else "unknown_meta"
                if meta == 0x2f:
                    kind, ended = "end_of_track", True
                    if r.pos != r.end:
                        r.fail("data_after_end_of_track")
                elif meta == 0x51:
                    value = (data[pos] << 16) | (data[pos + 1] << 8) | data[pos + 2]
                    if not value:
                        r.fail("invalid_tempo")
                    kind, fields = "tempo", dict(value=value)
                elif meta == 0x58:
                    numerator, exponent = data[pos], data[pos + 1]
                    if not numerator:
                        r.fail("invalid_meter")
                    if exponent > 7:
                        r.fail("unsupported_meter")
                    kind, fields = "meter", dict(numerator=numerator, denominator=1 << exponent)
                elif meta == 0x59:
                    key = data[pos] if data[pos] < 128 else data[pos] - 256
                    minor = data[pos + 1]
                    if not -7 <= key <= 7 or minor not in (0, 1):
                        r.fail("invalid_key_signature")
                    kind, fields = "key_signature", dict(key=key, minor=bool(minor))
                elif meta == 0x20 and data[pos] > 15:
                    r.fail("invalid_channel_prefix")
            else:
                r.fail("invalid_status")
            yield DecodedEvent(track, r.sequence, tick, kind, channel=channel, **fields)
            r.sequence += 1
        if not ended:
            r.fail("missing_end_of_track")
