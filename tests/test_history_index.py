"""The words of the conversations: kept without a second copy of the text, and only what changed is written."""
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from backend import core
from backend.core import Store
from backend.sources import conversation, turn


class HistoryIndexTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.store = Store(self.base / 'data', self.base / 'vault')

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def capture(self, session, *texts, title='Sohbet', agent='Codex'):
        return self.store.capture(conversation(agent, session, [turn('user' if i % 2 == 0 else 'assistant', t) for i, t in enumerate(texts)], session + '.jsonl', title=title))

    def using(self, *words, **how):
        sessions = {s['hash']: s['session_id'] for s in self.store.sessions()}
        return sorted((sessions[sha], index) for sha, index, _ in self.store.turns_using(words, **how))

    def rows(self):
        return [tuple(r) for r in self.store.db.execute('select first,turn,count from history_blocks order by first')]

    def test_an_appended_conversation_only_adds_its_new_turns(self):
        self.capture('a', 'elma armut', 'kiraz')
        self.capture('a', 'elma armut', 'kiraz', 'vişne')
        self.assertEqual(self.rows(), [(1, 0, 3)])  # still one block: the new turn follows directly
        self.capture('b', 'incir')
        self.capture('a', 'elma armut', 'kiraz', 'vişne', 'dut')
        self.assertEqual(self.rows(), [(1, 0, 3), (4, 0, 1), (5, 3, 1)])
        self.assertEqual((self.using('visne'), self.using('dut'), self.using('incir')), ([('a', 2)], [('a', 3)], [('b', 0)]))
        # A turn that was rewritten takes its words, and those of everything after it, with it.
        self.capture('a', 'elma armut', 'ayva', 'nar', 'erik', 'üzüm')
        self.assertEqual((self.using('kiraz'), self.using('dut'), self.using('elma')), ([], [], [('a', 0)]))
        self.assertEqual((self.using('ayva'), self.using('üzüm'.replace('ü', 'u'))), ([('a', 1)], [('a', 4)]))
        self.assertEqual(sum(count for _, _, count in self.rows()), self.store.db.execute('select count(*) from history_docsize').fetchone()[0])

    def test_a_new_title_is_found_and_the_old_one_is_not(self):
        self.capture('a', 'elma', title='Meyve listesi')
        self.capture('a', 'elma', 'armut', title='Sebze listesi')
        self.assertEqual((self.using('meyve'), self.using('sebze')), ([], [('a', 0), ('a', 1)]))
        self.assertEqual((self.using('sebze', ranked=False), self.using('sebze', 'armut')), ([], [('a', 1)]))

    def test_agents_get_whole_words_first_and_then_longer_ones(self):
        self.capture('uzun', 'Hafızaları koru', title='Uzun')
        self.capture('tam', 'Bu hafıza önemli', title='Tam')
        found = self.store.search_history('HAFIZA')['matches']
        self.assertEqual([(m['session_id'], m['turn'], m['role'], m['snippet']) for m in found], [('tam', 0, 'user', 'Bu hafıza önemli'), ('uzun', 0, 'user', 'Hafızaları koru')])
        self.assertEqual(len(self.store.search_history('hafıza', limit=1)['matches']), 1)
        self.assertEqual((self.store.search_history('hafıza', agent='Hermes')['matches'], self.store.search_history('" OR *')['matches']), ([], []))

    def test_a_quote_leads_to_its_turn(self):
        self.capture('a', 'önce', 'Kaynakları her zaman koru, sonra devam et.')
        self.capture('b', 'Başka konu', agent='Hermes')
        def found(quote, agent=''):
            return [(row['session_id'], i, t['role']) for row, i, t in self.store.quoted(quote, agent)]
        self.assertEqual(found('nakları her zaman koru, son'), [('a', 1, 'assistant')])
        self.assertEqual((found('zaman her koru sonra devam'), found('Her zaman koru'), found('her zaman koru', 'Hermes')), ([], [], []))
        self.assertEqual((found('aşka'), found('ka kon'), found('.')), ([('b', 0, 'user')], [('b', 0, 'user')], [('a', 1, 'assistant')]))

    def test_one_message_is_read_without_the_others(self):
        for count in (0, 1, 7, 90):
            turns = [turn('user', f'{i} ' + 'uzun metin ' * (i * 40)) for i in range(count)]
            stored = core.pack(turns)
            self.assertEqual(core.unpack(stored), turns)
            self.assertEqual([core.unpack_one(stored, i) for i in range(-1, count + 1)], [None, *turns, None])
        self.assertGreater(len(list(core._pieces(stored))), 5)
        self.assertEqual((core.unpack('[{"text":"a"}]'), core.unpack_one('[{"text":"a"}]', 0), core.unpack_one('[]', 0), core.unpack(None)), ([{'text': 'a'}], {'text': 'a'}, None, []))

    def test_messages_are_stored_compressed_and_read_back_the_same(self):
        self.capture('a', 'Türkçe metin', 'yanıt')
        stored = self.store.db.execute('select messages from conversations').fetchone()[0]
        self.assertIsInstance(stored, bytes)
        sha = self.store.sessions()[0]['hash']
        self.assertEqual([t['text'] for t in self.store.conversation(sha)['turns']], ['Türkçe metin', 'yanıt'])
        self.assertEqual((self.store.turn(sha, 1), self.store.turn(sha, 9), self.store.turn('yok', 0)), (('yanıt', 'assistant'), ('', ''), ('', '')))

    def test_secrets_are_hidden_once_and_stay_hidden(self):
        for text, hidden in (('password: hunter2secret ve devam', 'password: [anahtar gizlendi] ve devam'), ('{"api_key": "abcdefghijkl"}', '{"api_key": "[anahtar gizlendi]"}'),
                             ('Bearer abcdefghijklmnopqrstuvwxyz0123', 'Bearer [anahtar gizlendi]'), ('password: kısa', 'password: kısa')):
            self.assertEqual((core.redact(text), core.redact(hidden)), (hidden, hidden))

    def test_a_database_with_the_old_index_is_brought_over(self):
        self.capture('a', 'elma armut', 'kiraz')
        path = self.store.base / 'gabios.sqlite'
        self.store.close()
        with closing(sqlite3.connect(path)) as db:
            db.create_function('text', 1, lambda stored: json.dumps(core.unpack(stored)))
            db.executescript('''UPDATE conversations SET messages=replace(text(messages),'armut','password: hunter2secret');
                DELETE FROM meta;
                DROP TABLE history; DROP TABLE history_blocks;
                CREATE VIRTUAL TABLE note_search USING fts5(id UNINDEXED,title);
                CREATE VIRTUAL TABLE history_search USING fts5(hash UNINDEXED,turn_idx UNINDEXED,text);
                CREATE TABLE history_indexed(hash TEXT PRIMARY KEY);
                INSERT INTO history_indexed SELECT hash FROM conversations;''')
            self.assertEqual(json.loads(db.execute('SELECT messages FROM conversations').fetchone()[0])[1]['text'], 'kiraz')
        self.store = Store(self.base / 'data', self.base / 'vault')
        self.assertEqual(self.using('kiraz'), [])
        self.store.prepare_history_index()
        self.assertEqual(self.using('kiraz'), [('a', 1)])
        self.assertIsInstance(self.store.db.execute('select messages from conversations').fetchone()[0], bytes)
        self.assertEqual(self.store.turn(self.store.sessions()[0]['hash'], 0), ('elma password: [anahtar gizlendi]', 'user'))
        self.assertEqual(self.store.db.execute("select count(*) from sqlite_master where name in ('note_search','history_search','history_indexed')").fetchone()[0], 0)


if __name__ == '__main__':
    unittest.main()
