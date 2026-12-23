"""Cached reads: instant while nothing changed, never older than the last committed write."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from backend import readcache, workspace
from backend.core import Store
from backend.readcache import answer, remember


class ReadCacheTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name) / 'data', Path(self.temp.name) / 'vault')
        self.builds = 0

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def titles(self):
        def build():
            self.builds += 1
            return sorted(n['title'] for n in self.store.records())
        return remember(self.store, 'titles', ('notes',), build)

    def session(self, sha, session, title='Konuşma', created='2026-10-24T10:00:00Z', project='Oyun'):
        self.store.db.execute("INSERT INTO conversations(hash,agent,session_id,title,cwd,created,messages,project,turn_count) VALUES(?,?,?,?,'',?,'[]',?,2)",
                              (sha, 'Codex', session, title, created, project))

    def test_a_write_is_visible_at_once_and_reads_between_writes_are_free(self):
        self.store.put_note({'title': 'Bir', 'body': 'x', 'project': 'Deneme'}, write=False)
        self.assertEqual((self.titles(), self.titles(), self.builds), (['Bir'], ['Bir'], 1))
        saved = self.store.put_note({'title': 'İki', 'body': 'y', 'project': 'Deneme'}, write=False)
        self.assertEqual((self.titles(), self.builds), (['Bir', 'İki'], 2))
        self.store.put_note({**saved, 'title': 'Üç'}, expected=saved['revision'], write=False)
        self.assertEqual(self.titles(), ['Bir', 'Üç'])

    def test_a_read_during_an_open_write_is_not_kept(self):
        self.store.put_note({'title': 'Bir', 'body': 'x', 'project': 'Deneme'}, write=False)
        self.store.db.execute("UPDATE notes SET data=json_set(data,'$.title','Yeni')")
        self.assertEqual(self.titles(), ['Bir'])  # another connection sees only committed data
        self.store.db.commit()
        self.assertEqual(self.titles(), ['Yeni'])

    def test_a_rolled_back_write_changes_nothing(self):
        self.store.put_note({'title': 'Bir', 'body': 'x', 'project': 'Deneme'}, write=False)
        self.titles()
        self.store.db.execute('DELETE FROM notes')
        self.store.db.rollback()
        self.assertEqual((self.titles(), self.builds), (['Bir'], 1))

    def test_only_the_rows_of_a_commit_are_read_again(self):
        for name in 'abc':
            self.session('h' + name, name)
        self.store.db.commit()
        before = {r['hash']: r for r in self.store.sessions()}
        self.store.db.execute("UPDATE conversations SET project='Film' WHERE hash='hb'")
        self.store.db.execute("DELETE FROM conversations WHERE hash='hc'")
        self.session('hd', 'd')
        self.store.db.commit()
        after = {r['hash']: r for r in self.store.sessions()}
        self.assertEqual({k: r['project'] for k, r in after.items()}, {'ha': 'Oyun', 'hb': 'Film', 'hd': 'Oyun'})
        self.assertIs(after['ha'], before['ha'])

    def test_a_replaced_row_is_noticed_under_both_keys(self):
        self.session('old', 's')
        self.store.db.commit()
        self.store.sessions()
        self.store.db.execute("INSERT OR REPLACE INTO conversations(hash,agent,session_id,title,messages) VALUES('new','Codex','s','x','[]')")
        self.store.db.commit()
        self.assertEqual([r['hash'] for r in self.store.sessions()], ['new'])

    def test_a_validity_window_that_closes_is_a_change(self):
        soon = (datetime.now(timezone.utc) + timedelta(seconds=0.3)).isoformat()
        self.store.put_note({'title': 'Süreli', 'body': 'x', 'project': 'Deneme', 'status': 'Geçerli', 'valid_until': soon}, write=False)
        self.assertEqual(self.store.records()[0]['validity'], 'current')
        count = self.store.version('notes')
        self.assertEqual(self.store.version('notes'), count)
        import time
        time.sleep(0.35)
        self.assertGreater(self.store.version('notes'), count)
        self.assertEqual(self.store.records()[0]['validity'], 'expired')

    def test_changing_a_returned_note_does_not_change_the_next_answer(self):
        self.store.put_note({'title': 'Bir', 'body': 'x', 'project': 'Deneme', 'tags': ['a']}, write=False)
        self.store.summary_notes()[0]['tags'].append('b')
        self.assertEqual(self.store.summary_notes()[0]['tags'], ['a'])

    def test_answers_are_plain_json_with_a_tag_and_the_counts_behind_them(self):
        response = answer(self.store, 'k', ('notes',), lambda: {'başlık': [1, None]})
        self.assertEqual(json.loads(response.body), {'başlık': [1, None]})
        self.assertEqual(response.media_type, 'application/json')
        self.assertEqual(response.headers['X-Gabios-Built'], f"notes={self.store.version('notes')}")
        token = readcache.known.set(response.headers['ETag'].strip('"'))
        try:
            self.assertEqual(answer(self.store, 'k', ('notes',), lambda: self.fail('built again')).status_code, 304)
        finally:
            readcache.known.reset(token)

    def test_whoever_listens_hears_a_commit_after_it_happened(self):
        heard = []
        self.store.listeners.add(lambda: heard.append(len(self.store.reader().execute('SELECT 1 FROM notes').fetchall())))
        self.store.put_note({'title': 'Bir', 'body': 'x', 'project': 'Deneme'}, write=False)
        self.assertEqual(heard[0], 1)

    def test_the_orders_of_one_kind_become_one_entry_a_day(self):
        workspace.setup(self.store)
        order = 'translate exactly one page and save it as # in the folder'
        kinds = [('program', '', order, 1), ('program', '', order, 1), ('person', '', 'selam', 1), ('program', '', order, 1), ('program', 'Gece bakımı', order, 1),
                 ('program', 'Gece bakımı', order, 1), ('program', '', order, 1), ('', '', '', 0), ('', '', '', 0)]
        for i, kind in enumerate(kinds):
            self.session(f'h{i}', f's{i}', f'Resim {i}', f'2026-10-{24 if i < 6 else 23}T1{i}:00:00Z')
            self.store.db.execute("INSERT INTO conversation_links(agent,session_id,held,name,opening,said) VALUES('Codex',?,?,?,?,?)", (f's{i}', *kind))
        self.store.db.commit()
        page = workspace.conversation_list(collapse=True)
        behind = lambda c: [r['title'] for r in workspace.conversation_list(like=c['hash'], limit=100)['items']]
        self.assertEqual([c['repeats'] for c in page['items']], [1, 2, 0, 1, 0])
        self.assertEqual([(c['title'], behind(c)) for c in page['items']],
                         [('Resim 5', ['Resim 4']), ('Resim 3', ['Resim 1', 'Resim 0']), ('Resim 2', []), ('Resim 8', ['Resim 7']), ('Resim 6', [])])
        self.assertEqual((page['total'], workspace.conversation_list()['total']), (5, 9))
        found = workspace.conversation_list(query='Resim 3', collapse=True)['items']
        self.assertEqual(([c['title'] for c in found], found[0]['repeats'], workspace.conversation_list(query='Resim 3', like='h3')['items']), (['Resim 3'], 0, []))
        yours = workspace.conversation_list(only_yours=True)
        self.assertEqual(([c['title'] for c in yours['items']], yours['total'], yours['agents'], page['yours']), (['Resim 2'], 1, [{'agent': 'Codex', 'count': 1}], 1))


if __name__ == '__main__':
    unittest.main()
