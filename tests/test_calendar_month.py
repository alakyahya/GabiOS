"""The calendar month is cached, but a new note or drawing shows up on the very next request."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import api_v3, day_art
from backend.core import Store


class CalendarMonthTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.store = Store(root / 'data', root / 'vault')
        with patch('threading.Thread.start'):
            day_art.setup(self.store)
        api_v3.setup(self.store)
        api_v3._month_cache.clear()

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def journal(self, identifier, day):
        note = {'id': identifier, 'title': identifier, 'body': 'Gün notu', 'project': 'Genel', 'status': 'Geçerli', 'revision': 1,
                'entity_type': 'journal', 'properties': {'day': day, 'mood': 'Sakin'}}
        self.store.db.execute('INSERT OR REPLACE INTO notes VALUES(?,?,?)', (identifier, json.dumps(note), identifier))
        self.store.db.commit()

    def test_cache_follows_new_notes_and_drawings(self):
        self.assertEqual(api_v3.month_overview('2026-10')['days'], {})
        self.journal('j1', '2026-10-12')
        month = api_v3.month_overview('2026-10')
        self.assertTrue(month['days']['2026-10-12']['journal'])
        self.assertEqual(month['totals']['active_days'], 1)
        # A drawing appears without waiting for the activity cache.
        self.store.db.execute("INSERT INTO day_art(day,revision,status,title,caption,plan,svg,error,models,cost,created,updated) "
                              "VALUES('2026-10-12',3,'ready','Başlık','Not','{}','<svg/>','','',0,'x','x')")
        self.store.db.commit()
        month = api_v3.month_overview('2026-10')
        self.assertEqual(month['art']['2026-10-12']['url'], '/api/day-art/2026-10-12.svg?v=3')
        self.assertEqual(month['totals']['drawn'], 1)
        # Other months stay empty.
        self.assertEqual(api_v3.month_overview('2026-09')['days'], {})


if __name__ == '__main__':
    unittest.main()
