import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend import file_catalog, links, search_v2
from backend.core import Store
from backend.sources import conversation, turn


class SearchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name).resolve()
        self.root = self.base / 'Work'
        self.root.mkdir()
        self.store = Store(self.base / 'data', self.base / 'vault')
        self.roots = patch.object(file_catalog, 'ROOTS', [str(self.root)])
        self.roots.start()
        file_catalog.setup(self.store, start_worker=False)
        search_v2.setup(self.store)
        app = FastAPI()
        app.include_router(search_v2.router)
        self.client = TestClient(app)

    def tearDown(self):
        self.client.close()
        self.roots.stop()
        self.store.close()
        self.temp.cleanup()

    def find(self, q, **kwargs):
        response = self.client.get('/api/v2/search', params={'q': q, **kwargs})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def capture(self, session, *texts, **extra):
        self.store.capture({**conversation('Codex', session, [turn('user' if i % 2 == 0 else 'assistant', t) for i, t in enumerate(texts)], session + '.jsonl', title='Kaynak koruma'),
                            'project': 'GabiOS', **extra})

    def test_files_are_found_by_text_and_by_name(self):
        (self.root / 'taslak.md').write_text('uzun içerik ' * 300 + 'Hafıza kaynaklarını koru. ŞİMDİ Türkçe.', encoding='utf-8')
        (self.root / 'şarkı gökyüzü.png').write_bytes(b'\x00')
        file_catalog.scan_inventory(self.store)
        item = self.find('hafıza kaynakları', kind='file')['items'][0]
        self.assertEqual((item['path'], item['chunk']), (str(self.root / 'taslak.md'), 0))
        self.assertIn('Hafıza kaynaklarını koru. ŞİMDİ', item['preview'])
        picture = self.find('gökyüzü')['items'][0]
        self.assertEqual((picture['title'], picture['metadata_only']), ('şarkı gökyüzü.png', True))
        self.assertEqual(self.find('gökyüzü', project='Başka')['items'], [])
        # The files of a project are those in the folders it is worked on in, whatever these are called.
        with patch.object(links, 'used_folders', return_value={'Resimler': [str(self.root)], 'Başka': [str(self.base / 'Wor')]}):
            self.store.changed('projects')
            self.assertEqual([len(self.find('gökyüzü', project=name)['items']) for name in ('Resimler', 'Başka')], [1, 0])
        self.assertTrue(self.client.get('/api/v2/search-status').json()['ready'])

    def test_kinds_projects_and_states_narrow_the_result(self):
        for title, kind, props in [('GabiOS kural görevi', 'task', {'status': 'blocked'}), ('GabiOS kural kişisi', 'person', {'aliases': ['Deniz']}),
                                   ('GabiOS kural projesi', 'project', {'state': 'active'}), ('GabiOS kural günlüğü', 'journal', {'day': '2026-09-29'})]:
            self.store.put_note({'title': title, 'body': 'Türkçe kaynak açıklaması', 'project': 'GabiOS', 'entity_type': kind, 'properties': props, 'status': 'Taslak'})
        candidate = self.store.put_note({'title': 'GabiOS kural adayı', 'body': 'Henüz doğrulanmamış kaynak', 'project': 'GabiOS', 'status': 'İncelemede'})
        self.store.put_note({'title': 'GabiOS kural başka proje', 'body': 'diğer kapsam', 'project': 'Başka', 'status': 'Taslak'})
        tasks = self.find('kurallarım GabiOS', kind='task', project='GabiOS', status='blocked')['items']
        self.assertEqual([t['status'] for t in tasks], ['blocked'])
        for kind in ('person', 'project', 'journal'):
            self.assertEqual(len(self.find('GabiOS kural', kind=kind, project='GabiOS')['items']), 1)
        self.assertEqual(self.find('GabiOS kural', kind='record', status='İncelemede')['items'][0]['id'], candidate['id'])
        context = self.store.context('GabiOS kural', 'GabiOS', 1800, 'Test')
        self.assertFalse(any(n['id'] == candidate['id'] for n in context['notes']))

    def test_a_project_comes_first_under_every_name_it_has(self):
        self.store.put_note({'title': 'Eşik', 'body': '', 'project': 'Eşik', 'entity_type': 'project', 'status': 'Taslak', 'properties': {'aliases': ['Kapı Oyunu'], 'purpose': 'Bir oyun.'}})
        for n in range(4):
            self.store.put_note({'title': f'Kapı oyunu için kural {n}', 'body': 'Kapı oyunu, eşik ve kapı oyunu', 'project': 'Eşik', 'status': 'Taslak'})
        for typed, says in (('kapı', 'Diğer adı: Kapı Oyunu'), ('kapı oyunu', 'Diğer adı: Kapı Oyunu'), ('Eşi', 'Bir oyun.')):
            first = self.find(typed)['items'][0]
            self.assertEqual((first['kind'], first['title'], first['preview']), ('project', 'Eşik', says))

    def test_a_conversation_is_one_row_with_its_best_turn(self):
        self.capture('ilk', 'Özgün hafıza kaynaklarını her zaman koru.')
        self.capture('ilk', 'Özgün hafıza kaynaklarını her zaman koru.', 'Tamam, kaynaklar korunuyor.', 'Hafıza neydi?')
        self.capture('ikinci', 'Işık hakkında', 'Şunu ekle: hafıza ve ışık')
        result = self.find('hafıza', kind='conversation', agent='Codex', project='GabiOS')
        self.assertEqual({i['title']: i['matches'] for i in result['items'] if i['matches'] > 1}, {'Kaynak koruma': 2})
        self.assertEqual((len(result['items']), result['total_meaning']), (2, 'matches_in_bounded_search_sample'))
        light = self.find('isik hafiza', kind='conversation')['items']  # both words in one turn, written without Turkish letters
        self.assertEqual([(i['turn'], i['preview']) for i in light], [(1, 'Şunu ekle: hafıza ve ışık')])
        self.assertEqual(self.find('hafıza', kind='conversation', project='Başka')['items'], [])
        self.assertEqual(self.find('hafıza', kind='conversation', before='2001-01-01')['items'], [])

    def test_one_kind_does_not_fill_the_page(self):
        for i in range(30):
            self.store.put_note({'title': f'Oyun kaydı {i}', 'body': 'oyun', 'project': 'GabiOS', 'status': 'Taslak'})
            (self.root / f'oyun-{i}.md').write_text('oyun')
            self.capture(f's{i}', f'oyun hakkında {i}')
        file_catalog.scan_inventory(self.store)
        kinds = [i['kind'] for i in self.find('oyun', limit=24)['items']]
        self.assertGreater(min(kinds.count(k) for k in ('record', 'conversation', 'file')), 2)

    def test_queries_are_safe_and_checked(self):
        self.assertEqual(search_v2.terms('şu kurallarımızı göster kanka'), ['kural'])
        self.assertEqual(self.find('" OR 1=1; DROP TABLE notes;')['items'], [])
        for wrong in ({'q': 'x' * 401}, {'q': 'kural', 'after': '2026-02-30'}, {'q': 'kural', 'kind': 'unknown'}, {'q': 'kural', 'after': '2026-02-02', 'before': '2026-02-01'}):
            self.assertEqual(self.client.get('/api/v2/search', params=wrong).status_code, 422)

    def test_a_file_preview_hides_secrets_that_reach_into_it(self):
        filler = 'dolgu metni ' * 900
        for text in (filler + 'password: hunter2secret plan burada', filler + 'secret=' + 'x' * 5000 + '/plan burada', 'token yok, plan burada ' + filler):
            shown = search_v2.file_preview(text, ['plan'])
            self.assertIn('burada', shown)
            self.assertNotIn('hunter2', shown)
            self.assertNotIn('xxx', shown)

    def test_words_are_found_however_they_are_written(self):
        for text in ('Büyük ŞARKI', 'eski s\u0327arkı', 'sarki', 'x Şarkıları'):
            self.assertIsNotNone(search_v2.first_place(text, ['sarki']), text)
        self.assertIsNone(search_v2.first_place('başarki', ['sarki']))
        self.assertEqual(search_v2.spoken('# Plan\n**Önce** `kod`, sonra [belge](https://ornek.com/a)'), 'Plan\nÖnce kod, sonra belge')

    def test_the_preview_shows_the_place_that_matched(self):
        self.assertEqual(search_v2.preview('Straße ' * 20 + 'ŞARKI burada', ['sarki'])[-12:], 'ŞARKI burada')
        self.assertEqual(search_v2.preview('kısa', ['yok']), 'kısa')


if __name__ == '__main__':
    unittest.main()
