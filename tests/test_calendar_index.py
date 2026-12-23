"""The calendar follows the current snapshot of each session and never multiplies events."""
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from backend import calendar_index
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
            return db.execute('SELECT s.agent,s.session_id,m.turn,m.day FROM messages m JOIN sessions s ON s.id=m.session ORDER BY m.turn').fetchall()

    def days(self):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute('SELECT day,messages,first_turn FROM day_sessions ORDER BY day,session').fetchall()

    def test_growing_session_reindexes_in_place(self):
        base = conversation('Codex', 's1', [turn('user', 'ilk', '2026-10-01T21:30:00Z'), turn('assistant', 'yanıt', '2026-10-01T21:31:00Z')], 'a.jsonl')
        self.store.capture(base)
        state = {}
        update_index(self.store, self.path, state)
        self.assertEqual(len(self.events()), 2)
        # Istanbul is UTC+3: 21:30Z belongs to the next local day.
        self.assertEqual(self.events()[0][3], '2026-10-02')
        grown = {**base, 'turns': base['turns'] + [turn('user', 'devam', '2026-10-02T08:00:00Z'), turn('assistant', 'tarihsiz')]}
        self.store.capture(grown)
        update_index(self.store, self.path, state)
        self.assertEqual(len(self.events()), 3)
        self.assertEqual(state['unknown_dates'], 1)
        self.assertEqual(self.days(), [('2026-10-02', 3, 0)])
        self.assertFalse(update_index(self.store, self.path, state))
        self.assertEqual(len(self.events()), 3)

    def test_a_session_that_is_gone_leaves_the_calendar(self):
        self.store.capture(conversation('Codex', 's1', [turn('user', 'ilk', '2026-10-01T10:00:00Z')], 'a.jsonl'))
        self.assertTrue(update_index(self.store, self.path, {}))
        self.store.db.execute('DELETE FROM conversations')
        self.store.db.commit()
        self.assertTrue(update_index(self.store, self.path, {}))
        self.assertEqual((self.events(), self.days()), ([], []))

    def test_an_unreadable_session_is_counted_and_read_again_after_it_changed(self):
        self.store.db.execute("INSERT INTO conversations(hash,agent,session_id,title,messages) VALUES('h','Codex','s','x','{}')")
        self.store.db.commit()
        state = {}
        update_index(self.store, self.path, state)
        self.assertEqual((state['errors'], self.events()), (1, []))
        self.store.db.execute('UPDATE conversations SET hash=?,messages=?', ('h2', '[{"role":"user","text":"a","time":"2026-10-01T10:00:00Z"}]'))
        self.store.db.commit()
        update_index(self.store, self.path, state)
        self.assertEqual((state['errors'], len(self.events()), 'error' in state), (0, 1, False))

    def test_repeated_identical_turns_stay_separate_events(self):
        same = turn('user', 'aynı', '2026-10-01T10:00:00Z')
        self.store.capture(conversation('Hermes', 's2', [same, dict(same)], 'h.db', selector='session:s2'))
        update_index(self.store, self.path, {})
        self.assertEqual(len(self.events()), 2)

    def test_the_day_shows_what_the_person_wrote_and_not_the_talk_of_scripts(self):
        wrapper = '# AGENTS.md instructions for C:\\Game\n\n<INSTRUCTIONS>\nAlways test.\n</INSTRUCTIONS>'
        self.store.capture(conversation('Codex', 'mine', [turn('user', wrapper, '2026-10-01T10:00:00Z'), turn('user', 'Kapıyı çiz', '2026-10-01T10:00:01Z'),
                                                          turn('assistant', 'Çizdim', '2026-10-01T10:01:00Z')], 'a.jsonl', program=False))
        for day in (1, 2):
            self.store.capture(conversation('Codex', f'script-{day}', [turn('user', 'Draw door 7', f'2026-10-0{day}T11:00:00Z')], f'{day}.jsonl', program=True))
        update_index(self.store, self.path, {})

        def flow(day):
            with patch.object(calendar_index, 'STORE', self.store):
                return json.loads(calendar_index.calendar('2026-10', day).body)
        first, second = flow('2026-10-01'), flow('2026-10-02')
        self.assertEqual([(m['preview'], m['role'], m['origin'] == 'agent_task') for m in first['items']], [('Kapıyı çiz', 'user', False), ('Çizdim', 'assistant', False)])
        self.assertEqual((first['total'], first['days']['2026-10-01']['messages']), (3, 4))
        self.assertEqual([(m['preview'], m['origin']) for m in second['items']], [('Draw door 7', 'agent_task')])

    def test_the_day_does_not_take_the_order_of_another_session_for_the_persons(self):
        order = 'Background (from the session that started this one):\nBir oyun için kapı çizilecek.'
        self.store.capture(conversation('Claude', 'side', [turn('user', order, '2026-10-01T10:00:00Z'), turn('assistant', 'Çizdim', '2026-10-01T10:01:00Z'),
                                                           turn('user', 'Kapı güzel olmuş', '2026-10-01T10:02:00Z')], 'a.jsonl'))
        update_index(self.store, self.path, {})
        with patch.object(calendar_index, 'STORE', self.store):
            items = json.loads(calendar_index.calendar('2026-10', '2026-10-01').body)['items']
        self.assertEqual([m['origin'] == 'agent_task' for m in items], [True, False, False])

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
