"""Practice score delivery: an approved revision cut into pages a device fetches.

The device never chooses what to play. The owner of the binding assigns a
revision and a range on the quality page; the device backend fills in the
device id from its own token, so one piano cannot fetch another's assignment.

Pages leave as bytes rather than JSON. The device has to verify a digest and
decode fixed-width records either way, and a full page is 6400 bytes of records
against several times that as JSON on a link that is already the bottleneck.
"""
import hashlib
import hmac
import sqlite3
import struct
import threading
import time
from contextlib import closing

from fastapi import Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from .music_library import LibraryError
from .practice_targets import target_pages
from .quality_service import QualityError, valid_device

LOOPBACK_HOSTS = ('127.0.0.1', '::1')
# The device keeps the whole assignment in one PSRAM buffer, 32 bytes a group.
# Refuse a longer range here, where the owner can still shorten it, rather than
# let the device take the first 3000 groups and quietly stop following.
DEVICE_MAX_GROUPS = 3000
ASSIGNMENT_TTL_S = 43200
PAGE_MAGIC = b'PTG1'
# magic, offset, count, total, page_count, score id, digest of the records
PAGE_HEADER = struct.Struct('<4sHHHH32s32s')


class Assignment(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    revision_id: str = Field(min_length=1, max_length=128)
    a_us: int = Field(ge=0)
    b_us: int = Field(gt=0)


def score_identity(canonical_hash, a_us, b_us):
    """One id covering song and range: the same song cut differently is a
    different score, and the device has to notice the swap."""
    return hashlib.sha256('{}:{}:{}'.format(canonical_hash, a_us, b_us).encode()).digest()


def build(revision, a_us, b_us):
    cut = target_pages(revision, a_us, b_us)
    if cut['group_count'] > DEVICE_MAX_GROUPS:
        raise LibraryError('practice_span_too_long', 422)
    score_id = score_identity(cut['canonical_hash'], a_us, b_us)
    pages = [PAGE_HEADER.pack(PAGE_MAGIC, page['offset'], len(page['groups']),
                              cut['group_count'], len(cut['pages']), score_id,
                              bytes.fromhex(page['sha256'])) + page['wire']
             for page in cut['pages']]
    return {'a_us': a_us, 'b_us': b_us, 'canonical_hash': cut['canonical_hash'],
            'score_id': score_id.hex(), 'group_count': cut['group_count'], 'pages': pages}


def summary(record):
    return {'revision_id': record['revision_id'], 'title': record['title'],
            'score_id': record['score_id'], 'canonical_hash': record['canonical_hash'],
            'a_us': record['a_us'], 'b_us': record['b_us'],
            'group_count': record['group_count'], 'page_count': len(record['pages']),
            'max_groups': DEVICE_MAX_GROUPS}


class AssignmentStore:
    """One assignment per device. Memory is a cache; the table is the truth.

    Only the inputs are stored -- which revision, which range, who chose it.
    The cut pages are seventy-odd kilobytes a piano and cost one library read to
    rebuild, so they stay in memory and the ttl evicts them. An assignment
    itself survives a restart, because a service restart is our problem and the
    owner should not have to re-pick a song because of it.
    """

    def __init__(self, path=None, library=None, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.Lock()
        self.items = {}
        self.missing = set()
        self.path = None if path is None else str(path)
        self.library = library
        if self.path is not None:
            with closing(sqlite3.connect(self.path)) as db, db:
                db.execute('CREATE TABLE IF NOT EXISTS practice_assignments'
                           ' (device TEXT PRIMARY KEY, subject TEXT NOT NULL,'
                           '  revision_id TEXT NOT NULL, a_us INTEGER NOT NULL,'
                           '  b_us INTEGER NOT NULL)')

    def remember(self, device, subject, revision_id, a_us, b_us):
        if self.path is None:
            return
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute('INSERT OR REPLACE INTO practice_assignments'
                       ' (device, subject, revision_id, a_us, b_us) VALUES (?,?,?,?,?)',
                       (device, subject, revision_id, int(a_us), int(b_us)))

    def forget(self, device):
        """忘掉这台琴的指派，返回本来有没有。"""
        if self.path is None:
            return False
        with closing(sqlite3.connect(self.path)) as db, db:
            return db.execute('DELETE FROM practice_assignments WHERE device = ?',
                              (device,)).rowcount > 0

    def rebuild(self, device):
        """Cut the pages again from what was remembered. None if nothing was.

        A revision that has since been deleted, or a range the library now
        refuses, drops the record rather than leaving a piano pointed at a song
        that cannot be delivered.
        """
        if self.path is None or self.library is None:
            return None
        with closing(sqlite3.connect(self.path)) as db:
            row = db.execute('SELECT subject, revision_id, a_us, b_us FROM'
                             ' practice_assignments WHERE device = ?', (device,)).fetchone()
        if row is None:
            with self.lock:
                self.missing.add(device)
            return None
        subject, revision_id, a_us, b_us = row
        try:
            revision = self.library.read_revision(subject, revision_id)
            record = build(revision, a_us, b_us)
        except LibraryError:
            self.forget(device)
            with self.lock:
                self.missing.add(device)
            return None
        record['revision_id'] = revision_id
        record['title'] = revision.get('title', '')
        return self.put(device, record, remember=False)

    def _expire(self):
        now = self.clock()
        for device in [key for key, item in self.items.items() if now >= item['expires_at']]:
            del self.items[device]

    def put(self, device, record, remember=True, subject=None):
        if remember:
            # 要存一份指派，就必须说清是谁的。悄悄存一个没有主人的记录，
            # 重启后既读不回来也查不出是谁指派的。
            assert subject, 'an assignment must name its owner'
            self.remember(device, subject, record['revision_id'], record['a_us'], record['b_us'])
        with self.lock:
            self._expire()
            self.missing.discard(device)
            record['expires_at'] = self.clock() + ASSIGNMENT_TTL_S
            self.items[device] = record
            return record

    def get(self, device, touch=False):
        with self.lock:
            self._expire()
            record = self.items.get(device)
            if record is not None:
                if touch:
                    # A device still pulling pages is still practising.
                    record['expires_at'] = self.clock() + ASSIGNMENT_TTL_S
                return record
            if device in self.missing:
                return None
        # Not cached: cut the pages again from what was remembered. Done outside
        # the lock because it reads the library.
        return self.rebuild(device)

    def drop(self, device):
        # 缓存淘汰之后内存里可能什么都没有，但指派仍然存在。只看内存会谎报
        # "本来就没有指派"，而人明明选过。
        remembered = self.forget(device)
        with self.lock:
            self._expire()
            self.missing.add(device)
            cached = self.items.pop(device, None) is not None
        return remembered or cached


def install_practice(app, bridge_key=None, path=None):
    store = AssignmentStore(path=path, library=getattr(app.state, 'library', None))
    app.state.practice = store
    app.state.practice_bridge_key = bridge_key

    def owned(request, device):
        if not valid_device(device):
            raise QualityError('invalid_device_id')
        # Reuses the quality binding: whoever owns the piano owns what it plays.
        app.state.quality.authorize(request.state.music_subject, device)

    @app.put('/music/v1/practice/{device}/assignment')
    async def assign(device: str, body: Assignment, request: Request):
        owned(request, device)
        revision = app.state.library.read_revision(request.state.music_subject, body.revision_id)
        record = build(revision, body.a_us, body.b_us)
        record['revision_id'] = body.revision_id
        record['title'] = revision.get('title', '')
        result = summary(store.put(device, record, subject=request.state.music_subject))
        notify = getattr(app.state, 'notify_quality_device', None)
        if notify is not None:
            notify(device)
        return result

    @app.get('/music/v1/practice/{device}/assignment')
    async def read_assignment(device: str, request: Request):
        owned(request, device)
        record = store.get(device)
        if record is None:
            raise LibraryError('practice_assignment_not_found', 404)
        return summary(record)

    @app.delete('/music/v1/practice/{device}/assignment')
    async def clear_assignment(device: str, request: Request):
        owned(request, device)
        result = {'cleared': store.drop(device)}
        notify = getattr(app.state, 'notify_quality_device', None)
        if notify is not None:
            notify(device)
        return result

    def bridged(request):
        supplied = request.headers.get('x-quality-bridge', '')
        host = request.client.host if request.client else None
        return bool(bridge_key) and host in LOOPBACK_HOSTS and hmac.compare_digest(supplied, bridge_key)

    @app.get('/internal/practice/{device}/summary')
    async def bridge_summary(device: str, request: Request):
        # The device backend attaches this to a heartbeat so the device learns a
        # new score exists without paging the whole thing to find out.
        if not bridged(request):
            return JSONResponse({'code': 'bridge_forbidden'}, status_code=403)
        if not valid_device(device):
            return JSONResponse({'code': 'invalid_device_id'}, status_code=422)
        record = store.get(device)
        if record is None:
            return JSONResponse({'code': 'practice_assignment_not_found'}, status_code=404)
        return summary(record)

    @app.get('/internal/practice/{device}/targets')
    async def targets(device: str, request: Request, page: int = 0):
        if not bridged(request):
            return JSONResponse({'code': 'bridge_forbidden'}, status_code=403)
        if not valid_device(device):
            return JSONResponse({'code': 'invalid_device_id'}, status_code=422)
        record = store.get(device, touch=True)
        if record is None:
            return JSONResponse({'code': 'practice_assignment_not_found'}, status_code=404)
        if not 0 <= page < len(record['pages']):
            return JSONResponse({'code': 'practice_page_out_of_range'}, status_code=404)
        return Response(record['pages'][page], media_type='application/octet-stream')

    return store
