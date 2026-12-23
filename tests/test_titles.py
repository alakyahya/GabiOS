"""What a conversation is called: the name it was given, or else what it is about."""
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import project_reader as reader, sources
from backend.core import Store, fold
from backend.sources import conversation, plain, title_of, turn

STEPS = 'Write exactly ONE short poem. Do not edit any other file.\n- Lines: 4\n'


def said(*texts):
    return [turn('user', text) for text in texts]


class TitleTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.store = Store(self.base / 'data', self.base / 'vault')

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def capture(self, id, *texts, name='', agent='Codex', time='2026-05-01T10:00:00Z', path='', **more):
        turns = [turn('user' if n % 2 == 0 else 'assistant', text, time) for n, text in enumerate(texts)]
        self.store.capture(conversation(agent, id, turns, path or id + '.jsonl', title=name, created=time, **more))
        return self.title(id)

    def title(self, id):
        return self.store.db.execute('select title from conversations where session_id=?', (id,)).fetchone()[0]

    def found(self, word):
        """In how many messages the index has this word in the title."""
        return self.store.db.execute('select count(*) from history where history match ?', ('title:' + fold(word),)).fetchone()[0]

    def test_the_first_line_that_says_something(self):
        for texts, title in (
                (('Selam kanka',), 'Selam kanka'),
                (('Selam kanka', 'Kapıyı düzelt'), 'Kapıyı düzelt'),
                (('selam kanka. Kapıyı düzeltelim mi',), 'Kapıyı düzeltelim mi'),
                (('Kanka .txt dosyasını sil',), '.txt dosyasını sil'),
                (('Sahneyi aç',), 'Sahneyi aç'),
                (('Merhaba\n\n---\n## Bugünkü iş\nHaritayı çiz',), 'Bugünkü iş'),
                (('- **Kapı** `ses` &#39;kısa&#39;',), "Kapı ses 'kısa'"),
                (('## Referenced chats with Codex:\nInside\n## My request:\nSelam [@Oyun](thread://abc?hostId=local) devam edelim',), '@Oyun devam edelim'),
                (('IMAGE PROMPT:\ndoor.png, key.png\nA red door',), 'A red door'),
                (('door.png', 'Kapıyı çiz'), 'door.png'),
                (('[$draw](C:\\my skills\\draw.md) [Oyun](https://a.b/c) için kapı çiz',), '$draw Oyun için kapı çiz'),
                (('@"C:\\My Work\\door.png" @"C:\\My Work\\key.png"\nBu kapıya bu anahtarı ekle',), 'Bu kapıya bu anahtarı ekle'),
                (('Read C:\\My Work\\Game\\door.png and D:/a/notes.md, then see https://a.b/c/d',), 'Read door.png and notes.md, then see https://a.b/c/d')):
            self.assertEqual(title_of(said(*texts)), title)
        self.assertEqual(title_of([turn('assistant', '\n**Bitti.** Dört dosya hazır.')]), 'Bitti. Dört dosya hazır.')
        self.assertEqual(title_of([]), sources.UNNAMED)
        long = plain('kelime ' * 40)
        self.assertTrue(len(long) <= 111 and long.endswith('kelime…'))

    def test_orders_that_begin_alike_are_called_by_what_sets_them_apart(self):
        first = self.capture('a', STEPS + 'About a kite over the sea.', time='2026-05-01T10:00:00Z')
        self.assertEqual(first, 'Write exactly ONE short poem. Do not edit any other file.')
        self.assertEqual(self.capture('b', STEPS + 'About a slow train at night.', time='2026-05-01T10:01:00Z'), 'About a slow train at night.')
        self.assertEqual(self.capture('c', STEPS + 'About a slow train at noon.', time='2026-05-01T10:02:00Z'), 'About a slow train at noon.')
        self.assertEqual(self.capture('c', STEPS + 'About a slow train at noon.', 'Done.', time='2026-05-01T10:02:00Z'), 'About a slow train at noon.')

    def test_a_given_name_stays_and_a_greeting_is_given_up(self):
        self.assertEqual(self.capture('a', 'Selam kanka', 'Selam!'), 'Selam kanka')
        self.assertEqual(self.capture('a', 'Selam kanka', 'Selam!', 'Kapıyı düzelt', 'Tamam'), 'Kapıyı düzelt')
        self.assertEqual(self.found('kapıyı'), 4)
        self.assertEqual(self.capture('a', 'Selam kanka', 'Selam!', 'Kapıyı düzelt', 'Tamam', name='Eşik'), 'Eşik')
        self.assertEqual((self.found('kapıyı'), self.found('eşik')), (0, 4))
        # Another source of the same conversation does not know the name.
        self.assertEqual(self.capture('a', 'Selam kanka', 'Selam!', 'Kapıyı düzelt', 'Tamam', 'Bitti mi?', path='other.jsonl'), 'Eşik')

    def test_codex_tells_a_name_from_a_first_message(self):
        lists = self.base / 'state.sqlite'
        db = sqlite3.connect(lists)
        db.execute('create table threads(id,title,cwd,created_at,first_user_message)')
        db.executemany('insert into threads values(?,?,?,?,?)', [('a', 'Kapıyı düzelt', '', 1, 'Kapıyı düzelt'), ('b', 'Eşik', '', 1, 'Kapıyı düzelt')])
        db.commit()
        with patch.object(sources, 'home', return_value=str(lists)):
            self.assertEqual([sources.codex_name(id) for id in 'abc'], ['', 'Eşik', ''])
            db.execute('alter table threads add name')
            db.execute("update threads set title=first_user_message,name='Kapı sesi' where id='b'")
            db.commit()
            self.assertEqual([sources.codex_name(id) for id in 'abc'], ['', 'Kapı sesi', ''])
        db.close()

    def test_old_titles_are_repaired_once(self):
        files = '# Files mentioned by the user:\n\n## a.md: C:/a.md\n\n## My request for Codex:\nBu dosyayı oku'
        self.capture('raw', files)
        self.capture('named', 'Kapıyı düzelt', agent='Claude')
        self.capture('repeated', 'Selam kanka\nMenüyü çiz', agent='Hermes')
        self.capture('open', 'Anahtar şu: api_key=ornekdeger1234567890abcdef, yaz', agent='Claude')
        for id, title in (('raw', files), ('named', 'Codex&#39;in kapısı'), ('repeated', 'Selam kanka Menüyü'), ('open', 'Anahtar şu: api_key=ornekdeger1234567890abcdef, yaz')):
            self.store.db.execute('update conversations set title=? where session_id=?', (title, id))
        self.store.db.execute('delete from conversation_links')
        self.store.db.commit()
        with patch.object(reader, 'STORE', self.store), patch.object(reader, 'origins', return_value={}):
            self.assertEqual((reader.fill(), reader.fill()), (4, 0))
        self.assertEqual([self.title(id) for id in ('raw', 'named', 'repeated')], ['Bu dosyayı oku', "Codex'in kapısı", 'Menüyü çiz'])
        self.assertIn('api_key=[anahtar gizlendi]', self.title('open'))
        self.assertEqual((self.found('mentioned'), self.found('dosyayı')), (0, 1))
        # The name is known to be one from now on.
        self.assertEqual(self.capture('named', 'Kapıyı düzelt', 'Tamam', agent='Claude'), "Codex'in kapısı")


if __name__ == '__main__':
    unittest.main()
