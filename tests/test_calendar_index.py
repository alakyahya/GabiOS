"""The calendar follows the current snapshot of each session and never multiplies events."""
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from backend.calendar_index import prepare_index, update_index
from backend.core import Store
from backend.sources import conversation, turn


class CalendarIndexTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name) / 'data', Path(self.temp.name) / 'vault')
        self.path = self.store.base / 'calendar.sqlite'
        prepare_index(self.path)

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def events(self):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute('SELECT agent,session_id,turn_idx,day FROM messages ORDER BY turn_idx').fetchall()

    def test_growing_session_reindexes_in_place(self):
        base = conversation('Codex', 's1', [turn('user', 'ilk', '2026-10-01T21:30:00Z'), turn('assistant', 'yanıt', '2026-10-01T21:31:00Z')], 'a.jsonl')
        self.store.capture(base)
        state = {}
        update_index(self.store.base, self.path, state)
        self.assertEqual(len(self.events()), 2)
        # Istanbul is UTC+3: 21:30Z belongs to the next local day.
        self.assertEqual(self.events()[0][3], '2026-10-02')
        grown = {**base, 'turns': base['turns'] + [turn('user', 'devam', '2026-10-02T08:00:00Z'), turn('assistant', 'tarihsiz')]}
        self.store.capture(grown)
        update_index(self.store.base, self.path, state)
        self.assertEqual(len(self.events()), 3)
        self.assertEqual(state['unknown_dates'], 1)
        update_index(self.store.base, self.path, state)
        self.assertEqual(len(self.events()), 3)

    def test_repeated_identical_turns_stay_separate_events(self):
        same = turn('user', 'aynı', '2026-10-01T10:00:00Z')
        self.store.capture(conversation('Hermes', 's2', [same, dict(same)], 'h.db', selector='session:s2'))
        update_index(self.store.base, self.path, {})
        self.assertEqual(len(self.events()), 2)

    def test_old_schema_is_rebuilt(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("UPDATE calendar_meta SET value='2' WHERE key='version'")
            db.execute('CREATE TABLE message_sources(message_id TEXT,hash TEXT,turn_idx INTEGER)')
            db.commit()
        prepare_index(self.path)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertIsNone(db.execute("SELECT 1 FROM sqlite_master WHERE name='message_sources'").fetchone())


if __name__ == '__main__':
    unittest.main()
