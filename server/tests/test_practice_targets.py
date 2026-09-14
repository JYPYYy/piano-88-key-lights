"""practice_targets.target_pages 的回归。

这段代码此前没有任何调用方（只有陈旧的 .pyc），等于从未被执行过。
在往上搭下发管道之前先确认它本身正确：分组、分页、线格式、以及各条拒绝路径。
"""
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import practice_targets
from app.music_library import LibraryError

PPQ = 480
US_PER_QUARTER = 500000          # 120 BPM：一拍 0.5 秒


def revision(notes, duration_ticks=None, status='approved'):
    ticks = duration_ticks if duration_ticks is not None else (
        max((n['start_tick'] + n['duration_tick']) for n in notes) if notes else 0)
    return {
        'status': status,
        'preview': {
            'canonical_hash': 'h' * 64,
            'timeline': {
                'ppq': PPQ,
                'total_ticks': ticks,
                'duration_us': ticks * US_PER_QUARTER // PPQ,
                'tempo_map': [{'tick': 0, 'microseconds_per_quarter': US_PER_QUARTER,
                               'source': 'default'}],
            },
            'notes': notes,
        },
    }


def note(start_tick, pitch, duration_tick=240):
    return {'start_tick': start_tick, 'duration_tick': duration_tick, 'pitch': pitch}


def whole(rev):
    return 0, rev['preview']['timeline']['duration_us']


class TargetPagesTests(unittest.TestCase):
    def test_simultaneous_notes_become_one_group(self):
        rev = revision([note(0, 60), note(0, 64), note(0, 67), note(480, 62)])
        a, b = whole(rev)
        result = practice_targets.target_pages(rev, a, b)
        self.assertEqual(result['group_count'], 2)
        groups = result['pages'][0]['groups']
        self.assertEqual(groups[0][1], [60, 64, 67])
        self.assertEqual(groups[1][1], [62])
        # 组内音高排序且去重，起始时间严格递增
        self.assertLess(groups[0][0], groups[1][0])

    def test_wire_record_is_25_bytes_little_endian(self):
        rev = revision([note(0, 60), note(0, 64)])
        a, b = whole(rev)
        page = practice_targets.target_pages(rev, a, b)['pages'][0]
        start, pitches = page['groups'][0]
        packed = struct.pack('<QB16s', start, len(pitches), bytes(pitches))
        self.assertEqual(len(packed), 25, '设备按 25 字节定长记录解，不能变')
        self.assertEqual(struct.unpack('<QB16s', packed)[0], start)

    def test_pages_split_at_256_groups(self):
        notes = [note(i * 240, 60 + (i % 24)) for i in range(practice_targets.PAGE_GROUPS + 5)]
        rev = revision(notes)
        a, b = whole(rev)
        result = practice_targets.target_pages(rev, a, b)
        self.assertEqual(result['group_count'], practice_targets.PAGE_GROUPS + 5)
        self.assertEqual(len(result['pages']), 2)
        self.assertEqual(result['pages'][0]['offset'], 0)
        self.assertEqual(len(result['pages'][0]['groups']), practice_targets.PAGE_GROUPS)
        self.assertEqual(result['pages'][1]['offset'], practice_targets.PAGE_GROUPS)
        self.assertEqual(len(result['pages'][1]['groups']), 5)

    def test_each_page_carries_its_own_digest(self):
        notes = [note(i * 240, 60 + (i % 24)) for i in range(practice_targets.PAGE_GROUPS + 5)]
        rev = revision(notes)
        a, b = whole(rev)
        pages = practice_targets.target_pages(rev, a, b)['pages']
        self.assertNotEqual(pages[0]['sha256'], pages[1]['sha256'])
        for page in pages:
            self.assertEqual(len(page['sha256']), 64)

    def test_unapproved_revision_is_refused(self):
        rev = revision([note(0, 60)], status='draft')
        with self.assertRaises(LibraryError):
            practice_targets.target_pages(rev, 0, 1000000)

    def test_invalid_range_is_refused(self):
        rev = revision([note(0, 60)])
        a, b = whole(rev)
        for bad_a, bad_b in ((0, 0), (b, a), (-1, b), (0, b + 1)):
            with self.assertRaises(LibraryError):
                practice_targets.target_pages(rev, bad_a, bad_b)

    def test_range_cutting_a_sustained_note_is_refused(self):
        # 一个音跨过区间边界：截断会让设备等一个它没看到开头的音。
        rev = revision([note(0, 60, duration_tick=960)], duration_ticks=1920)
        with self.assertRaises(LibraryError):
            practice_targets.target_pages(rev, 240000, 1920000)

    def test_note_outside_the_88_keys_is_refused(self):
        rev = revision([note(0, 20)])
        a, b = whole(rev)
        with self.assertRaises(LibraryError):
            practice_targets.target_pages(rev, a, b)

    def test_chord_wider_than_the_record_is_refused(self):
        notes = [note(0, 40 + i) for i in range(practice_targets.GROUP_KEYS + 1)]
        rev = revision(notes)
        a, b = whole(rev)
        with self.assertRaises(LibraryError):
            practice_targets.target_pages(rev, a, b)

    def test_empty_selection_is_refused_rather_than_returning_nothing(self):
        rev = revision([note(960, 60)], duration_ticks=1920)
        with self.assertRaises(LibraryError):
            practice_targets.target_pages(rev, 0, 480000)


if __name__ == '__main__':
    unittest.main()
