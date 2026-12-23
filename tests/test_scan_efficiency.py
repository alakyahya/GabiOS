"""An idle service does no work: only what changed is read, and of that only what is new."""
import gzip
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import core, sources
from backend.core import Store
from backend.sources import conversation, turn


def said(kind, text, at, **extra):
    content = text if kind == 'user' else [{'type': 'text', 'text': text}]
    return json.dumps({'type': kind, 'sessionId': 's1', 'cwd': 'C:\\İş', 'timestamp': f'2026-12-01T10:{at:02}:00Z', 'message': {'content': content}, **extra}, ensure_ascii=False) + '\n'


class ScanEfficiencyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.store = Store(self.base / 'data', self.base / 'vault')
        sources._growing.clear()

    def tearDown(self):
        self.store.close()
        sources._growing.clear()
        self.temp.cleanup()

    def test_an_unreadable_file_is_retried_only_after_it_changes(self):
        path = self.base / 'transcript.jsonl'
        path.write_text('x')
        with patch.object(core, 'discover', return_value=([str(path)], [], [])), \
             patch.object(core, 'read_source', side_effect=UnicodeDecodeError('utf-8', b'x', 0, 1, 'bad')) as read, \
             patch.object(core.LOG, 'exception'):
            self.store.scan()
            self.store.scan()
            self.assertEqual(read.call_count, 1)
            path.write_text('longer')
            self.store.scan([str(path)])
            self.assertEqual(read.call_count, 2)
            # A locked file is a passing condition, so it is tried again without a change.
            read.side_effect = PermissionError('locked')
            path.write_text('even longer')
            self.store.scan([str(path)])
            self.store.scan([str(path)])
            self.assertEqual(read.call_count, 4)
        # Once the file is gone it stops being reported as an error.
        path.unlink()
        with patch.object(core, 'discover', return_value=([], [], [])):
            self.store.scan()
        self.assertEqual(self.store.db.execute('select count(*) from source_files').fetchone()[0], 0)

    def test_work_folders_come_from_the_catalog_and_transcript_pieces_are_ignored(self):
        history, work = self.base / '.gemini', self.base / 'Work'
        logs = history / 'brain' / 'logs'
        (logs / 'chunks').mkdir(parents=True)
        (logs / 'transcript.jsonl').write_text('{}')
        (logs / 'chunks' / 'transcript-0.jsonl').write_text('{}')
        known = [str(work / name) for name in ('session-1.jsonl', 'node_modules\\session-2.jsonl', 'other.jsonl')]
        with patch.object(sources, 'ROOTS', [str(history), str(work)]):
            found, roots, errors = sources.discover(lambda root: (70, known))
            self.assertEqual([Path(p).name for p in found], ['transcript.jsonl', 'session-1.jsonl'])
            self.assertEqual(([r['files_considered'] for r in roots], errors), ([1, 70], []))
            self.assertEqual(sources.source(str(logs / 'transcript.jsonl')), str(logs / 'transcript.jsonl'))
            self.assertEqual(sources.source(str(history / 'antigravity' / 'conversations' / 'a.db-wal')), str(history / 'antigravity' / 'conversations' / 'a.db'))
            for other in (logs / 'chunks' / 'transcript-0.jsonl', self.base / 'session-3.jsonl', logs / 'notes.txt', history / 'oauth-session.json'):
                self.assertIsNone(sources.source(str(other)))

    def test_only_the_new_lines_of_a_long_transcript_are_read(self):
        path = self.base / '.claude' / 'projects' / 'x' / 's1.jsonl'
        path.parent.mkdir(parents=True)
        lines = [said('user', 'Uzun soru ' + 'ç' * 600_000, 0), said('assistant', 'İlk cevap', 1), said('assistant', 'devamı', 2)]
        path.write_text(''.join(lines), encoding='utf-8')
        read = lambda: sources.read_source(str(path))[0]
        self.assertEqual([t['text'][:9] for t in read()['turns']], ['Uzun soru', 'İlk cevap'])
        more = [said('assistant', 'bitti', 3), json.dumps({'type': 'queue-operation', 'operation': 'enqueue', 'content': 'sırada', 'timestamp': '2026-12-01T10:04:00Z'}) + '\n', said('user', 'Peki', 5)]
        with patch.object(sources.json, 'loads', wraps=json.loads) as parsed:
            with path.open('a', encoding='utf-8') as f:
                f.write(more[0] + more[1] + more[2][:40])  # the last line is still being written
            grown = read()
            self.assertEqual(([t['text'] for t in grown['turns'][1:]], grown['complete']), (['İlk cevap\n\ndevamı\n\nbitti', 'sırada'], False))
            with path.open('a', encoding='utf-8') as f:
                f.write(more[2][40:] + said('user', 'sırada', 6))
            grown = read()
            self.assertLessEqual(parsed.call_count, 5)
        self.assertEqual(([t['text'] for t in grown['turns'][1:]], grown['complete']), (['İlk cevap\n\ndevamı\n\nbitti', 'Peki', 'sırada'], True))
        sources._growing.clear()
        self.assertEqual(read(), grown)  # the same as reading all of it
        path.write_text(said('user', 'Baştan yazıldı', 0), encoding='utf-8')
        self.assertEqual([t['text'] for t in read()['turns']], ['Baştan yazıldı'])

    def test_a_conversation_that_grew_keeps_what_was_stored(self):
        turns = [turn('user' if i % 2 == 0 else 'assistant', f'{i}. ileti ' + 'dolgu metni ' * 400, i) for i in range(40)]
        stored = core.pack(turns[:25])
        self.assertEqual(core.pack(turns, stored, 25), core.pack(turns))
        self.assertEqual(core.unpack(core.pack(turns, stored, 25)), turns)
        changed = turns[:9] + [turn('assistant', 'başka', 9)] + turns[10:]
        self.assertEqual(core.pack(changed, stored, 9), core.pack(changed))
        self.store.capture(conversation('Codex', 's', turns[:25], 'a.jsonl', title='Başlık'))
        self.assertEqual(self.store.capture(conversation('Codex', 's', turns, 'a.jsonl', title='Başlık')), 'updated')
        self.assertEqual({(r['turn'], r['count']) for r in self.store.db.execute('select turn,count from history_blocks')}, {(0, 40)})
        self.assertEqual(len(list(self.store.turns_using(['dolgu']))), 40)

    def test_the_copy_outside_the_database_is_written_by_the_hourly_upkeep(self):
        self.store.capture(conversation('Codex', 's', [turn('user', 'Merhaba'), turn('assistant', 'Selam')], 'a.jsonl', title='Başlık', cwd='C:\\İş'))
        row = self.store.db.execute('select archive_path from conversations').fetchone()
        self.assertFalse(Path(row[0]).exists())
        self.store.maintenance()
        with gzip.open(row[0], 'rt', encoding='utf-8') as f:
            kept = json.load(f)
        self.assertEqual((kept['agent'], kept['id'], kept['title'], kept['source_path'], [t['text'] for t in kept['turns']]), ('Codex', 's', 'Başlık', 'a.jsonl', ['Merhaba', 'Selam']))
        written = Path(row[0]).stat().st_mtime_ns
        self.store.maintenance()  # nothing changed since
        self.assertEqual(Path(row[0]).stat().st_mtime_ns, written)
        Path(row[0]).unlink()
        self.store.archive.rmdir()
        self.store.maintenance()  # a copy that is gone is written again
        self.assertEqual([p.name for p in self.store.archive.iterdir()], [Path(row[0]).name])


if __name__ == '__main__':
    unittest.main()
