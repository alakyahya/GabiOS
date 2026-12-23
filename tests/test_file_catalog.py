"""The file catalog: what is read, what is found again, and that an unchanged folder costs nothing."""
import _winapi
import sqlite3
import tempfile
import unittest
import zipfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

from backend import file_catalog as catalog
from backend.core import Store


class FileCatalogTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name).resolve()
        self.root = self.base / 'Work'
        self.root.mkdir()
        self.store = Store(self.base / 'data', self.base / 'vault')
        self.roots = patch.object(catalog, 'ROOTS', [str(self.root)])
        self.roots.start()
        catalog.setup(self.store, start_worker=False)

    def tearDown(self):
        self.roots.stop()
        self.store.close()
        self.temp.cleanup()

    def write(self, name, text, encoding='utf-8'):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode(encoding))
        return path

    def scan(self):
        catalog.scan_inventory(self.store)

    def using(self, *words):
        return sorted((row['name'], part) for row, part, _ in catalog.using(words))

    def called(self, *words):
        """The folders count as well, those above the temporary one included: ask for words that no path has."""
        return sorted(row['name'] for row, _ in catalog.called(words))

    def rows(self, sql):
        with closing(sqlite3.connect(self.store.base / 'files.sqlite')) as db:
            return db.execute(sql).fetchall()

    def test_words_are_found_and_the_text_comes_from_the_file_itself(self):
        path = self.write('notlar/taslak.md', 'başlangıç\n' + 'uzun içerik ' * 300 + 'Hafıza kaynaklarını koru. ŞİMDİ ışık.')
        self.scan()
        self.assertEqual(self.using('kaynaklar', 'isik'), [('taslak.md', 0)])
        self.assertIn('Hafıza kaynaklarını koru. ŞİMDİ', catalog.file_content(str(path))['text'])
        self.assertEqual(self.rows('SELECT words FROM texts'), [(None,)])  # no second copy of the text
        self.assertEqual(catalog.STATE['text_indexed'], 1)
        path.unlink()
        with self.assertRaises(HTTPException) as gone:
            catalog.file_content(str(path))
        self.assertEqual(gone.exception.status_code, 404)

    def test_unchanged_folders_are_not_looked_at_again_and_changes_are_noticed(self):
        note, other = self.write('a/not.md', 'ilkbenzersiz'), self.write('b/eskiad.md', 'gidecekkelime')
        self.scan()
        with patch.object(catalog.Walk, 'judge', side_effect=AssertionError('judged again')):
            self.scan()
        self.assertEqual((catalog.STATE['errors'], catalog.STATE['files']), (0, 2))
        note.write_text('sonbenzersiz metin', encoding='utf-8')
        other.unlink()
        other.parent.rmdir()
        self.write('a/yeniad.md', 'yepyeni')
        self.scan()
        self.assertEqual([self.using(w) for w in ('ilkbenzersiz', 'gidecekkelime')], [[], []])
        self.assertEqual([self.using(w) for w in ('sonbenzersiz', 'yepyeni')], [[('not.md', 0)], [('yeniad.md', 0)]])
        self.assertEqual((self.called('eskiad'), self.called('yeniad')), ([], ['yeniad.md']))
        self.assertEqual([r['name'] for r in map(lambda i: {'name': Path(i['path']).name}, catalog.catalog()['items'])], ['not.md', 'yeniad.md'])

    def test_only_changed_folders_are_listed_and_the_result_is_that_of_a_complete_walk(self):
        self.write('a/not.md', 'ilkbenzersiz')
        self.write('a/kalan.md', 'kalanbenzersiz')
        self.write('b/eskiad.md', 'gidecekkelime')
        self.write('b/alt/derinad.md', 'derinkelime')
        self.write('oyun/Assets/kod.cs', 'oyunkodu')
        (self.root / 'oyun' / 'ProjectSettings').mkdir()
        (self.root / 'bosad' / 'alt').mkdir(parents=True)
        self.scan()
        everything = lambda: (self.rows('SELECT d.path,d.root,d.signature,f.name,f.size,f.changed,v.status FROM folders d JOIN files f ON f.folder=d.id JOIN verdicts v ON v.id=f.verdict ORDER BY 1,4'),
                              catalog.catalog()['counts'], catalog.catalog()['issues'], catalog.STATE['errors'], [self.called(w) for w in ('yeniad', 'eskiad', 'derinad', 'bosad', 'onbellek')],
                              [self.using(w) for w in ('ilkbenzersiz', 'sonbenzersiz', 'kalanbenzersiz', 'gidecekkelime', 'derinkelime', 'yepyeni', 'dolukelime', 'onbellekkelimesi')])
        (self.root / 'a' / 'not.md').write_text('sonbenzersiz metin', encoding='utf-8')
        self.write('a/yeniad.md', 'yepyeni')
        (self.root / 'b').rename(self.root / 'c')
        self.write('bosad/alt/dolu.md', 'dolukelime')
        self.write('oyun/Library/onbellek.txt', 'onbellekkelimesi')
        self.write('oyun/node_modules/x/onbellek.txt', 'onbellekkelimesi')
        changed = [self.root, self.root / 'a', self.root / 'bosad' / 'alt', self.root / 'oyun' / 'Library', self.root / 'oyun' / 'node_modules' / 'x', self.root / 'yok', self.base]
        with patch.object(catalog, 'listing', wraps=catalog.listing) as listed:
            catalog.refresh(self.store, {str(folder) for folder in changed})
        self.assertEqual(sorted(call.args[0].removeprefix(str(self.root)) for call in listed.call_args_list), ['', '\\a', '\\bosad', '\\bosad\\alt', '\\c', '\\c\\alt'])
        after = everything()
        self.assertEqual(after[1:], ({'text_indexed': 7}, [], 0, [['yeniad.md'], ['eskiad.md'], ['derinad.md'], ['dolu.md'], []],
                                     [[], [('not.md', 0)], [('kalan.md', 0)], [('eskiad.md', 0)], [('derinad.md', 0)], [('yeniad.md', 0)], [('dolu.md', 0)], []]))
        self.scan()
        self.assertEqual(everything(), after)
        catalog.refresh(self.store, set())
        self.assertEqual(everything(), after)

    def test_a_problem_is_forgotten_once_its_folder_is_fine(self):
        self.write('a/kilitli.md', 'kilitlibenzersiz')
        with patch.object(catalog, 'read', side_effect=PermissionError(13, 'locked')):
            catalog.refresh(self.store, {str(self.root)})
        self.assertEqual((catalog.STATE['errors'], len(catalog.catalog()['issues'])), (1, 1))
        catalog.refresh(self.store, {str(self.root / 'a')})
        self.assertEqual((catalog.STATE['errors'], catalog.catalog()['issues'], self.using('kilitlibenzersiz')), (0, [], [('kilitli.md', 0)]))

    def test_a_file_that_becomes_protected_loses_its_words(self):
        path = self.write('gizli.md', 'sonbenzersiz')
        self.scan()
        with patch.object(catalog, 'POLICY_VERSION', 'next'), patch.object(catalog, 'policy', return_value=('protected_metadata', 'Kimlik bilgisi')):
            self.scan()
            self.assertEqual(self.using('sonbenzersiz'), [])
            self.assertEqual(self.called('gizli'), ['gizli.md'])
            with self.assertRaises(HTTPException):
                catalog.file_content(str(path))
        self.assertEqual(catalog.catalog(status='protected_metadata')['total'], 1)

    def test_nothing_outside_the_roots_is_read(self):
        outside = self.base / 'Baska'
        outside.mkdir()
        (outside / 'kural.md').write_text('disaribenzersiz')
        _winapi.CreateJunction(str(outside), str(self.root / 'baglanti'))
        self.write('.git/config.txt', 'teknikbenzersiz')
        self.write('icerik.md', 'icerikbenzersiz')
        self.scan()
        self.assertEqual((self.using('disaribenzersiz'), self.using('teknikbenzersiz')), ([], []))
        self.assertEqual(self.rows('SELECT kind,target FROM issues'), [('linked_directory', str(outside))])
        self.assertEqual((catalog.STATE['errors'], catalog.STATE['excluded_technical']), (0, 1))
        catalog.scan_inventory(self.store, [str(outside)])  # the first folder is no root any more
        self.assertEqual((self.using('icerikbenzersiz'), self.using('disaribenzersiz')), ([], [('kural.md', 0)]))

    def test_parts_never_cut_a_word_and_are_read_back_the_same(self):
        words = ' '.join(f'şarkı{chr(97 + i % 26)}{chr(97 + i // 26 % 26)}{chr(97 + i // 676)} gökyüzü' for i in range(9000))
        spaced, solid = self.write('uzun.txt', words), self.write('bitisik.txt', 'ğ' * 70_000)
        self.scan()
        for path, whole in ((spaced, words), (solid, 'ğ' * 70_000)):
            first = catalog.file_content(str(path))
            parts = [catalog.file_content(str(path), n)['text'] for n in range(first['chunks'])]
            self.assertGreater(len(parts), 1)
            self.assertEqual(''.join(parts), whole)
        found = {name for word in words.split()[::2] for name, _ in self.using('sarki' + word[5:])}
        self.assertEqual(found, {'uzun.txt'})

    def test_other_encodings_and_documents(self):
        self.write('windows.txt', 'çalışma ışığı', 'cp1254')
        wide = self.write('genis.txt', 'geniş harfler', 'utf-16')
        with zipfile.ZipFile(self.root / 'belge.docx', 'w') as archive:
            archive.writestr('word/document.xml', '<d><t>Sözleşme metni</t></d>')
            archive.writestr('word/media/resim.png', b'x')
        self.write('ses.mp3', b'\x00\x01')
        self.write('bozuk.pdf', b'%PDF-kirik')
        self.scan()
        self.assertEqual([self.using(w) for w in ('isigi', 'genis', 'sozlesme')], [[('windows.txt', 0)], [('genis.txt', 0)], [('belge.docx', 0)]])
        self.assertEqual(catalog.file_content(str(wide))['text'], 'geniş harfler')
        self.assertEqual(catalog.file_content(str(self.root / 'belge.docx'))['text'], 'Sözleşme metni')
        self.assertEqual(catalog.catalog()['counts'], {'text_indexed': 2, 'partial_text': 1, 'asset_metadata': 1, 'error': 1})
        with patch.object(catalog, 'read', side_effect=AssertionError('read again')):
            self.scan()  # a damaged document waits until it changes

    def test_a_locked_file_is_tried_again(self):
        path = self.write('acik.md', 'kilitlibenzersiz')
        with patch.object(catalog, 'read', side_effect=PermissionError(13, 'locked')):
            self.scan()
        self.assertEqual((catalog.catalog()['issues'][0]['path'], catalog.STATE['errors']), (str(path), 1))
        self.scan()
        self.assertEqual((self.using('kilitlibenzersiz'), catalog.catalog()['issues'], catalog.STATE['errors']), ([('acik.md', 0)], [], 0))

    def test_names_are_found_by_any_piece_in_any_writing(self):
        self.write('Şarkılar/Gökyüzü Türküsü.mp3', b'\x00')
        self.write('Şarkılar/liste.txt', 'bir')
        self.write('notlar/liste.txt', 'iki')
        self.scan()
        names = lambda **ask: [Path(i['path']).name for i in catalog.catalog(**ask)['items']]
        self.assertEqual(names(query='yüzü tür'), ['Gökyüzü Türküsü.mp3'])
        self.assertEqual(names(query='sarkilar'), ['Gökyüzü Türküsü.mp3', 'liste.txt'])
        self.assertEqual(names(query='notlar\\lis'), ['liste.txt'])
        self.assertEqual(names(query='ar'), ['liste.txt', 'Gökyüzü Türküsü.mp3', 'liste.txt'])
        self.assertEqual((names(query='liste', offset=1), catalog.catalog('liste')['total']), (['liste.txt'], 2))
        self.assertEqual((names(status='asset_metadata'), names(query='liste', status='asset_metadata')), (['Gökyüzü Türküsü.mp3'], []))
        self.assertEqual((self.called('gokyuzu'), self.called('sarkilar', 'liste'), self.called('yuzu')), (['Gökyüzü Türküsü.mp3'], ['liste.txt'], []))

    def test_rows_of_numbers_and_hashes_stay_out_of_the_index(self):
        words = catalog.index_words('Yıl 2026 ' + ' '.join(str(100000 + i) for i in range(200)) + ' 0a1b2c3d4e5f60718293 kanka kanka kanka').split()
        self.assertEqual(sorted(words), ['2026', 'kanka', 'yil', catalog.HEAVY + 'kanka'])

    def test_keys_and_passwords_never_enter_the_index(self):
        for line in ('DB_PASSWORD=kelebek42x', 'myapi_key: "kelebek42x"', 'client-secret = kelebek42x', 'access_token:kelebek42x', 'passwd=kelebek42x',
                     'sk-ant-kelebek42xkelebek42x', 'github_pat_kelebek42xkelebek42xkelebek42x', 'Authorization: Bearer kelebek42x.kelebek42x.kelebek42x'):
            self.assertNotIn('kelebek42x', catalog.index_words('başka metin ' + line).replace('kelebek42xkelebek42x', 'kelebek42x').split(), line)
        self.assertIn('kelebek42x', catalog.index_words('anahtar kelebek42x').split())

    def test_a_mostly_empty_index_is_compacted(self):
        path = self.base / 'x.sqlite'
        with closing(sqlite3.connect(path)) as db:
            db.execute('create table t(a)')
            db.executemany('insert into t values(?)', [('x' * 1000,)] * 2000)
            db.commit()
            db.execute('delete from t')
            db.commit()
        before = path.stat().st_size
        self.assertEqual(catalog.compact_if_sparse(path), 0)
        self.assertGreater(catalog.compact_if_sparse(path, minimum=1000), 0)
        self.assertLess(path.stat().st_size, before / 10)


if __name__ == '__main__':
    unittest.main()
