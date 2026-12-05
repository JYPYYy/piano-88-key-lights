"""Deterministic device target pages from an owned, approved revision."""
import hashlib
import struct

from .midi_import import tick_to_us
from .music_schema import TempoPoint
from .music_library import LibraryError

PAGE_GROUPS = 256
GROUP_KEYS = 16
MAX_GROUPS = 32768


def target_pages(revision, a_us, b_us):
    if revision['status'] != 'approved':
        raise LibraryError('approved_revision_required', 409)
    preview = revision['preview']
    timeline = preview['timeline']
    if (type(a_us) is not int or type(b_us) is not int or
            not 0 <= a_us < b_us <= timeline['duration_us']):
        raise LibraryError('invalid_practice_range', 422)
    tempos = [TempoPoint.model_validate(point) for point in timeline['tempo_map']]
    grouped = {}
    for note in preview['notes']:
        start = tick_to_us(note['start_tick'], timeline['ppq'], tempos)
        end = tick_to_us(note['start_tick'] + note['duration_tick'], timeline['ppq'], tempos)
        if start < a_us < end or a_us <= start < b_us < end:
            raise LibraryError('range_crosses_sustained_note', 422)
        if a_us <= start < b_us:
            pitch = note['pitch']
            if not 21 <= pitch <= 108:
                raise LibraryError('outside_keyboard', 422)
            grouped.setdefault(start, set()).add(pitch)
    if not grouped or len(grouped) > MAX_GROUPS:
        raise LibraryError('practice_group_capacity', 422)
    if any(len(pitches) > GROUP_KEYS for pitches in grouped.values()):
        raise LibraryError('practice_chord_capacity', 422)
    groups = [[start, sorted(pitches)] for start, pitches in sorted(grouped.items())]
    pages = []
    for offset in range(0, len(groups), PAGE_GROUPS):
        page = groups[offset:offset + PAGE_GROUPS]
        # Fixed-width little-endian records also permit bounded verification on ESP32.
        wire = b''.join(struct.pack('<QB16s', start, len(pitches), bytes(pitches))
                        for start, pitches in page)
        # The packed bytes travel to the device as-is, so this module stays the
        # only place that knows the record layout.
        pages.append({'offset': offset, 'groups': page, 'wire': wire,
                      'sha256': hashlib.sha256(wire).hexdigest()})
    return {'canonical_hash': preview['canonical_hash'], 'a_us': a_us, 'b_us': b_us,
            'group_count': len(groups), 'pages': pages}
