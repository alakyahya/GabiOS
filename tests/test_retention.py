"""Tables that grow with use have ceilings; the newest rows always survive maintenance."""
import tempfile
import unittest
from pathlib import Path

from backend.core import Store


class RetentionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        base = Path(self.temp.name)
        self.store = Store(base / 'db', base / 'vault')

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def test_growth_is_bounded_and_newest_rows_stay(self):
        db = self.store.db
        db.executemany('insert into events(at,type,details) values(?,?,?)', [(str(i), 'note_updated', '{}') for i in range(30)])
        db.executemany('insert into events(at,type,details) values(?,?,?)', [(str(i), 'rare', '{}') for i in range(3)])
        db.executemany('insert into usage(at,agent,query,project,budget,returned_tokens,note_ids) values(?,?,?,?,?,?,?)',
                       [(str(i), 'a', 'q', 'p', 1, 1, '[]') for i in range(25)])
        db.executemany('insert into note_revisions values(?,?,?,?,?,?,?)', [('n1', r, b'x', str(r), 'test', 't', 'Geçerli') for r in range(1, 16)])
        db.executemany('insert into note_revisions values(?,?,?,?,?,?,?)', [('n2', r, b'x', str(r), 'test', 't', 'Geçerli') for r in range(1, 4)])
        db.commit()
        self.store.maintenance(keep_events=10, keep_usage=20, keep_note_revisions=5)
        count = lambda sql, *a: db.execute(sql, a).fetchone()[0]
        self.assertEqual(count("select count(*) from events where type='note_updated'"), 10)
        self.assertEqual(count("select min(at) from events where type='note_updated'"), '20')
        self.assertEqual(count("select count(*) from events where type='rare'"), 3)
        self.assertEqual(count('select count(*) from usage'), 20)
        self.assertEqual([r[0] for r in db.execute("select revision from note_revisions where note_id='n1' order by revision")], [11, 12, 13, 14, 15])
        self.assertEqual(count("select count(*) from note_revisions where note_id='n2'"), 3)


if __name__ == '__main__':
    unittest.main()
