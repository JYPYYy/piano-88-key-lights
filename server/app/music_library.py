"""Independent music storage; never opens the device/admin database."""
import hashlib
import json
import sqlite3
from contextlib import closing
from uuid import uuid4

from .midi_import import _canonical_digest, import_midi
from .music_schema import (KeyPoint, Limits, MeterPoint, Note, PedalEvent,
                           TempoPoint, Timeline, WarningCount, Preview)


class LibraryError(ValueError):
    def __init__(self, code, status=409):
        self.code, self.status = code, status
        super().__init__(code)


class MusicLibrary:
    def __init__(self, path, limits=Limits()):
        self.path, self.limits = str(path), limits
        with closing(self.connect()) as conn, conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS music_drafts (
                    id TEXT PRIMARY KEY, subject TEXT NOT NULL,
                    asset BLOB NOT NULL, preview TEXT NOT NULL,
                    draft_hash TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS music_revisions (
                    id TEXT PRIMARY KEY, draft_id TEXT NOT NULL UNIQUE
                        REFERENCES music_drafts(id), subject TEXT NOT NULL,
                    payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS music_confirmations (
                    subject TEXT NOT NULL, request_id TEXT NOT NULL,
                    draft_id TEXT NOT NULL, draft_hash TEXT NOT NULL,
                    revision_id TEXT NOT NULL REFERENCES music_revisions(id),
                    PRIMARY KEY(subject, request_id));
                CREATE TABLE IF NOT EXISTS screenshot_drafts (
                    id TEXT PRIMARY KEY, subject TEXT NOT NULL,
                    asset BLOB NOT NULL, filename TEXT NOT NULL,
                    media_type TEXT NOT NULL, asset_hash TEXT NOT NULL,
                    status TEXT NOT NULL, recognition_status TEXT NOT NULL,
                    annotation TEXT);
            """)
            conn.execute('''CREATE TABLE IF NOT EXISTS music_titles (
                draft_id TEXT PRIMARY KEY REFERENCES music_drafts(id), title TEXT NOT NULL)''')
            columns = {row[1] for row in conn.execute('PRAGMA table_info(screenshot_drafts)')}
            if 'annotation' not in columns:
                conn.execute('ALTER TABLE screenshot_drafts ADD COLUMN annotation TEXT')

    def connect(self):
        conn = sqlite3.connect(self.path, timeout=5)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA foreign_keys=ON')
        return conn

    @staticmethod
    def display_title(filename):
        name = str(filename or '').replace('\\', '/').rsplit('/', 1)[-1]
        name = ''.join(c for c in name if c.isprintable()).strip()
        if name.lower().endswith(('.midi', '.mid')):
            name = name.rsplit('.', 1)[0].strip()
        return name[:200] or '未命名曲谱'

    def title_for(self, draft_id):
        with closing(self.connect()) as conn:
            row = conn.execute('SELECT title FROM music_titles WHERE draft_id=?', (draft_id,)).fetchone()
        return row['title'] if row else '未命名曲谱'

    # 改名只动显示名这一张表：draft_hash、已确认的 revision、指派用的 score_id
    # 都不参与，改完不会让设备手里那一首失效。
    def rename(self, subject, draft_id, title):
        name = ''.join(c for c in str(title) if c.isprintable()).strip()[:200]
        if not name:
            raise LibraryError('title_required', 422)
        with closing(self.connect()) as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            # 不属于这个账号的草稿，回答与"不存在"一样，不泄露它存在。
            owner = conn.execute('SELECT subject FROM music_drafts WHERE id=?',
                                 (draft_id,)).fetchone()
            if owner is None or owner['subject'] != subject:
                raise LibraryError('draft_not_found', 404)
            conn.execute('INSERT INTO music_titles VALUES (?, ?) '
                         'ON CONFLICT(draft_id) DO UPDATE SET title=excluded.title',
                         (draft_id, name))
        return {'draft_id': draft_id, 'title': name}

    def import_draft(self, subject, raw, filename=None):
        preview = import_midi(raw, self.limits).model_dump(mode='json')
        serialized = json.dumps(preview, sort_keys=True, separators=(',', ':'))
        draft_hash = hashlib.sha256(serialized.encode()).hexdigest()
        draft_id = uuid4().hex
        with closing(self.connect()) as conn, conn:
            conn.execute('INSERT INTO music_drafts VALUES (?, ?, ?, ?, ?)',
                         (draft_id, subject, raw, serialized, draft_hash))
            conn.execute('INSERT INTO music_titles VALUES (?, ?)',
                         (draft_id, self.display_title(filename)))
        return {'draft_id': draft_id, 'draft_hash': draft_hash,
                'title': self.display_title(filename),
                'status': 'review_required', 'preview': preview}

    def confirm(self, subject, draft_id, expected_hash, request_id):
        with closing(self.connect()) as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            draft = conn.execute('SELECT * FROM music_drafts WHERE id=? AND subject=?',
                                 (draft_id, subject)).fetchone()
            if draft is None:
                raise LibraryError('draft_not_found', 404)
            if draft['draft_hash'] != expected_hash:
                raise LibraryError('draft_hash_conflict')
            previous = conn.execute(
                'SELECT * FROM music_confirmations WHERE subject=? AND request_id=?',
                (subject, request_id)).fetchone()
            if previous and (previous['draft_id'] != draft_id or previous['draft_hash'] != expected_hash):
                raise LibraryError('request_id_conflict')
            revision = conn.execute('SELECT payload FROM music_revisions WHERE draft_id=?',
                                    (draft_id,)).fetchone()
            if revision:
                payload = json.loads(revision['payload'])
            else:
                preview = json.loads(draft['preview'])
                payload = {'revision_id': uuid4().hex, 'score_id': draft_id,
                           'draft_id': draft_id, 'draft_hash': expected_hash,
                           'status': 'approved', 'preview': preview,
                           'canonical_hash': preview['canonical_hash'],
                           'original_asset_hash': preview['original_asset_hash']}
                conn.execute('INSERT INTO music_revisions VALUES (?, ?, ?, ?)',
                             (payload['revision_id'], draft_id, subject, json.dumps(payload)))
            if previous is None:
                conn.execute('INSERT INTO music_confirmations VALUES (?, ?, ?, ?, ?)',
                             (subject, request_id, draft_id, expected_hash, payload['revision_id']))
            title = conn.execute('SELECT title FROM music_titles WHERE draft_id=?', (draft_id,)).fetchone()
            return {**payload, 'title': title['title'] if title else '未命名曲谱'}

    def list_scores(self, subject, before=None, limit=30):
        with closing(self.connect()) as conn:
            rows = conn.execute('''
                SELECT d.rowid AS position, d.id, d.draft_hash,
                       r.id AS revision_id, t.title
                FROM music_drafts d LEFT JOIN music_revisions r ON r.draft_id=d.id
                LEFT JOIN music_titles t ON t.draft_id=d.id
                WHERE d.subject=? AND (? IS NULL OR d.rowid < ?)
                ORDER BY d.rowid DESC LIMIT ?
            ''', (subject, before, before, limit + 1)).fetchall()
        items = [{'draft_id': row['id'], 'draft_hash': row['draft_hash'],
                  'revision_id': row['revision_id'],
                  'title': row['title'] or '未命名曲谱',
                  'status': 'approved' if row['revision_id'] else 'review_required'}
                 for row in rows[:limit]]
        return {'items': items, 'next_cursor': rows[limit-1]['position'] if len(rows) > limit else None}

    def read_draft(self, subject, draft_id):
        with closing(self.connect()) as conn:
            row = conn.execute('SELECT preview, draft_hash FROM music_drafts WHERE id=? AND subject=?',
                               (draft_id, subject)).fetchone()
        if row is None:
            raise LibraryError('draft_not_found', 404)
        return {'draft_id': draft_id, 'draft_hash': row['draft_hash'],
                'title': self.title_for(draft_id),
                'status': 'review_required', 'preview': json.loads(row['preview'])}

    def read_revision(self, subject, revision_id):
        with closing(self.connect()) as conn:
            row = conn.execute('SELECT payload FROM music_revisions WHERE id=? AND subject=?',
                               (revision_id, subject)).fetchone()
        if row is None:
            raise LibraryError('revision_not_found', 404)
        payload = json.loads(row['payload'])
        return {**payload, 'title': self.title_for(payload['draft_id'])}

    def delete_score(self, subject, draft_id):
        with closing(self.connect()) as conn, conn:
            conn.execute('BEGIN IMMEDIATE')
            owner = conn.execute('SELECT subject FROM music_drafts WHERE id=?',
                                 (draft_id,)).fetchone()
            if owner is None or owner['subject'] != subject:
                raise LibraryError('draft_not_found', 404)
            conn.execute('DELETE FROM music_confirmations WHERE subject=? AND draft_id=?',
                         (subject, draft_id))
            conn.execute('DELETE FROM music_revisions WHERE subject=? AND draft_id=?',
                         (subject, draft_id))
            conn.execute('DELETE FROM music_titles WHERE draft_id=?', (draft_id,))
            conn.execute('DELETE FROM screenshot_drafts WHERE id=? AND subject=?',
                         (draft_id, subject))
            conn.execute('DELETE FROM music_drafts WHERE id=? AND subject=?',
                         (draft_id, subject))
        return {'deleted': True, 'draft_id': draft_id}

    def import_screenshot_draft(self, subject, raw, filename, media_type):
        if not raw:
            raise LibraryError('screenshot_empty', 422)
        if media_type not in ('image/png', 'image/jpeg', 'image/webp'):
            raise LibraryError('unsupported_screenshot_type', 415)
        if len(raw) > 8 * 1024 * 1024:
            raise LibraryError('screenshot_too_large', 413)
        draft_id = uuid4().hex
        asset_hash = hashlib.sha256(raw).hexdigest()
        safe_name = (filename or 'score-image')[:255]
        with closing(self.connect()) as conn, conn:
            conn.execute('INSERT INTO screenshot_drafts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
                         (draft_id, subject, raw, safe_name, media_type, asset_hash,
                          'review_required', 'pending_recognition', None))
        return self.read_screenshot_draft(subject, draft_id)

    def read_screenshot_draft(self, subject, draft_id):
        with closing(self.connect()) as conn:
            row = conn.execute('''SELECT s.id, s.filename, s.media_type, s.asset_hash,
                                         s.status, s.recognition_status, s.annotation,
                                         r.id AS revision_id
                                  FROM screenshot_drafts s
                                  LEFT JOIN music_revisions r
                                    ON r.draft_id=s.id AND r.subject=s.subject
                                  WHERE s.id=? AND s.subject=?''',
                               (draft_id, subject)).fetchone()
        if row is None:
            raise LibraryError('screenshot_draft_not_found', 404)
        annotation = json.loads(row['annotation']) if row['annotation'] else None
        approved = row['revision_id'] is not None
        return {'draft_id': row['id'], 'filename': row['filename'],
                'media_type': row['media_type'], 'asset_hash': row['asset_hash'],
                'status': 'approved' if approved else row['status'],
                'recognition_status': 'approved' if approved else row['recognition_status'],
                'annotation': annotation, 'preview': None,
                'revision_id': row['revision_id'],
                'note': ('已确认并生成版本；当前截图记录为只读。'
                         if approved else
                         '人工标注已保存，但仍需校对确认；当前不能直接进入练习。'
                         if annotation else '识谱结果尚未生成；图片草稿不能直接进入练习。')}

    def annotate_screenshot_draft(self, subject, draft_id, body):
        with closing(self.connect()) as conn, conn:
            row = conn.execute('''SELECT d.id, r.id AS revision_id
                                  FROM screenshot_drafts d
                                  LEFT JOIN music_revisions r ON r.draft_id=d.id
                                  WHERE d.id=? AND d.subject=?''',
                               (draft_id, subject)).fetchone()
            if row is None:
                raise LibraryError('screenshot_draft_not_found', 404)
            if row['revision_id'] is not None:
                raise LibraryError('screenshot_preview_locked', 409)
            annotation = {'schema': 'screenshot-annotation-v1',
                          'ppq': body['ppq'], 'bpm': body['bpm'],
                          'notes': body['notes']}
            serialized = json.dumps(annotation, sort_keys=True, separators=(',', ':'))
            conn.execute('UPDATE screenshot_drafts SET recognition_status=?, annotation=? WHERE id=? AND subject=?',
                         ('manual_annotation_pending_review', serialized, draft_id, subject))
        return self.read_screenshot_draft(subject, draft_id)

    def screenshot_annotation_preview(self, subject, draft_id):
        draft = self.read_screenshot_draft(subject, draft_id)
        annotation = draft['annotation']
        if annotation is None:
            raise LibraryError('screenshot_annotation_required', 409)
        notes = []
        total_ticks = 0
        for index, item in enumerate(annotation['notes'], start=1):
            start_tick = item['start_tick']
            duration_tick = item['duration_tick']
            total_ticks = max(total_ticks, start_tick + duration_tick)
            notes.append(Note(note_id=f"shot-{draft_id[:8]}-n{index:04d}",
                              start_tick=start_tick, duration_tick=duration_tick,
                              pitch=item['pitch'], velocity=item['velocity'],
                              release_velocity=0, track_id=0, channel=0))
        microseconds = round(60_000_000 / annotation['bpm'])
        duration_us = round(total_ticks * microseconds / annotation['ppq'])
        payload = dict(
            schema_version='midi-preview-v1',
            pairing_policy='track-channel-pitch-fifo-source-order-v1',
            status='review_required',
            timeline=Timeline(
                ppq=annotation['ppq'], total_ticks=total_ticks, duration_us=duration_us,
                tempo_map=(TempoPoint(tick=0, microseconds_per_quarter=microseconds,
                                      source='default'),),
                meter_map=(MeterPoint(tick=0, numerator=4, denominator=4,
                                      source='default'),),
                key_signature_map=(KeyPoint(tick=0, sharps_flats=0, minor=False),)),
            tracks=(0,), notes=tuple(notes), pedal_events=(),
            warnings=(WarningCount(code='manual_annotation_source', count=1),
                      WarningCount(code='hand_metadata_not_in_preview', count=1)))
        preview = Preview(original_asset_hash=draft['asset_hash'],
                          canonical_hash=_canonical_digest(payload, self.limits.max_canonical_bytes),
                          **payload)
        serialized = json.dumps(preview.model_dump(mode='json'), sort_keys=True,
                                separators=(',', ':'))
        draft_hash = hashlib.sha256(serialized.encode()).hexdigest()
        with closing(self.connect()) as conn, conn:
            existing = conn.execute('''SELECT d.draft_hash, r.id AS revision_id
                                       FROM music_drafts d
                                       LEFT JOIN music_revisions r ON r.draft_id=d.id
                                       WHERE d.id=? AND d.subject=?''',
                                    (draft_id, subject)).fetchone()
            if existing is None:
                raw, _, _ = self.read_screenshot_asset(subject, draft_id)
                conn.execute('INSERT INTO music_drafts VALUES (?, ?, ?, ?, ?)',
                             (draft_id, subject, raw, serialized, draft_hash))
            elif existing['revision_id'] is not None:
                raise LibraryError('screenshot_preview_locked')
            elif existing['draft_hash'] != draft_hash:
                conn.execute('UPDATE music_drafts SET preview=?, draft_hash=? WHERE id=? AND subject=?',
                             (serialized, draft_hash, draft_id, subject))
        return {'draft_id': draft_id,
                'draft_hash': draft_hash,
                'status': 'review_required',
                'preview': preview.model_dump(mode='json'),
                'source': 'screenshot_manual_annotation',
                'revision_id': None,
                'note': '人工标注已转换为待校对曲谱预览，仍需确认后才能进入练习。'}

    def read_screenshot_asset(self, subject, draft_id):
        with closing(self.connect()) as conn:
            row = conn.execute('''SELECT asset, media_type, asset_hash
                                  FROM screenshot_drafts WHERE id=? AND subject=?''',
                               (draft_id, subject)).fetchone()
        if row is None:
            raise LibraryError('screenshot_draft_not_found', 404)
        return bytes(row['asset']), row['media_type'], row['asset_hash']

    def list_screenshot_drafts(self, subject, before=None, limit=30):
        with closing(self.connect()) as conn:
            rows = conn.execute('''
                SELECT s.rowid AS position, s.id, s.filename, s.media_type, s.asset_hash,
                       s.status, s.recognition_status, r.id AS revision_id
                FROM screenshot_drafts s
                LEFT JOIN music_revisions r ON r.draft_id=s.id AND r.subject=s.subject
                WHERE s.subject=? AND (? IS NULL OR s.rowid < ?)
                ORDER BY s.rowid DESC LIMIT ?
            ''', (subject, before, before, limit + 1)).fetchall()
        items = [{
            'draft_id': row['id'], 'filename': row['filename'],
            'media_type': row['media_type'], 'asset_hash': row['asset_hash'],
            'status': 'approved' if row['revision_id'] else row['status'],
            'recognition_status': 'approved' if row['revision_id'] else row['recognition_status'],
            'revision_id': row['revision_id'], 'source': 'screenshot'
        } for row in rows[:limit]]
        return {'items': items,
                'next_cursor': rows[limit - 1]['position'] if len(rows) > limit else None}
