"""Frozen retrieval contract for memory_context.

Synthetic records only, no user data. Each scenario names the records that must appear in the
top five and the records that must never appear (superseded, unreviewed, expired, other project).
The rules for every project come with every answer, whatever was asked: see GeneralRuleTests.
Do not loosen an expectation to make a change pass: a new expectation needs its own scenario.
Gates: required recall@5 = 100 %, forbidden results = 0.
"""
import tempfile
import unittest
from pathlib import Path

from backend.core import Store, compact

RECORDS = [
    # id, project, kind, status, title, body, extra
    ('r-lang', 'Genel tercihler', 'Kural', 'Geçerli', 'Kullanıcıyla her zaman Türkçe konuş',
     'Yanıtlar, raporlar ve özetler Türkçe yazılır. Kod ve dosya adları olduğu gibi kalır.', {}),
    ('r-key', 'GabiOS', 'Kural', 'Geçerli', 'API anahtarı yalnızca arayüzden girilir',
     'Anahtar data klasöründeki dosyada saklanır. Ajan anahtarı görmez, istemez ve yazmaz.', {}),
    ('r-art-time', 'GabiOS', 'Karar', 'Geçerli', 'Günün çizimi gece yarısı yapılır',
     'Her gün bittiği an, saat 00:00 olunca çizilir; bugün kendiliğinden çizilmez.', {}),
    ('r-art-style', 'GabiOS', 'Karar', 'Geçerli', 'Çizimlerde sabit tema yok',
     'Her gün bağımsız değerlendirilir. İstanbul ya da Boğaz gibi tekrar eden sahneler kullanılmaz.', {}),
    ('r-db', 'Ya Sonra', 'Karar', 'Geçerli', 'Veritabanı olarak PostgreSQL seçildi',
     'Ekip PostgreSQL biliyor, yedekleme araçları hazır.', {}),
    ('r-db-old', 'Ya Sonra', 'Karar', 'Geçerli', 'Veritabanı olarak MySQL seçildi',
     'İlk prototipte MySQL kullanılacaktı.', {'superseded_by': 'r-db'}),
    ('r-review', 'GabiOS', 'Kural', 'İncelemede', 'Testler her commit öncesi çalışmalı',
     'Henüz onaylanmamış bir öneri.', {}),
    ('r-expired', 'GabiOS', 'Karar', 'Geçerli', 'Kasım boyunca deploy dondurma',
     'Kasım ayında yayına çıkış yapılmaz.', {'valid_until': '2020-11-30T23:59:00+00:00'}),
    ('r-schedule', 'Ya Sonra', 'Karar', 'Geçerli', 'Yayın saatleri hafta içi 18:00',
     'Bölümler hafta içi akşam altıda yayınlanır.', {}),
    ('r-commit', 'Genel tercihler', 'Tercih', 'Geçerli', 'Commit mesajları İngilizce olabilir',
     'Kullanıcıya görünen metinler Türkçe kalır.', {}),
    ('r-delete', 'GabiOS', 'Kural', 'Geçerli', 'Silme işlemleri için açık onay gerekir',
     'Geri alınamayan silmeler önce kullanıcıya sorulur; mümkünse çöp kutusu kullanılır.', {}),
    ('r-effort', 'GabiOS', 'Karar', 'Geçerli', 'Claude çağrılarında orta efor kullanılır',
     'Arka plan çağrıları varsayılan olarak medium effort ile yapılır.', {}),
    ('r-palette', 'GabiOS', 'Karar', 'Geçerli', 'Arayüz renkleri arşiv masası paletinden gelir',
     'Serin kâğıt griler, mürekkep siyahı ve tarih damgası moru.', {}),
    ('r-cover', 'Ya Sonra', 'Karar', 'Geçerli', 'Kapak görselleri dikey çekilir',
     'Kapaklar 4:5 oranında, yüz kadrajın üst üçte birinde.', {}),
]

# query, project, required ids, forbidden ids
SCENARIOS = [
    ('raporlar hangi dilde yazılmalı', 'Tümü', {'r-lang'}, set()),
    ('api anahtarını nereye kaydediyoruz', 'GabiOS', {'r-key'}, set()),
    ('API ANAHTARI', 'GabiOS', {'r-key'}, set()),
    ('çizim saat kaçta yapılıyor', 'GabiOS', {'r-art-time'}, set()),
    ('İstanbul temalı çizimler', 'GabiOS', {'r-art-style'}, set()),
    ('istanbul cizimleri', 'GabiOS', {'r-art-style'}, set()),
    ('hangi veritabanını seçtik', 'Ya Sonra', {'r-db'}, {'r-db-old'}),
    ('mysql', 'Ya Sonra', set(), {'r-db-old'}),
    ('deploy dondurma', 'GabiOS', set(), {'r-expired'}),
    ('yayın saatleri', 'GabiOS', set(), {'r-schedule'}),
    ('testler commit öncesi', 'Tümü', {'r-commit'}, {'r-review'}),
    ('dosyaları silmeden önce onayı', 'GabiOS', {'r-delete'}, set()),
    ('efor seviyesi', 'GabiOS', {'r-effort'}, set()),
    ('kapak görseli oranı', 'Ya Sonra', {'r-cover'}, set()),
    ('arayüzün renk paleti', 'GabiOS', {'r-palette'}, set()),
]


class RetrievalContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        base = Path(cls.temp.name)
        cls.store = Store(base / 'db', base / 'vault')
        for ident, project, kind, status, title, body, extra in RECORDS:
            note = {'id': ident, 'title': title, 'body': body, 'project': project, 'kind': kind, 'status': status,
                    'revision': 1, 'tags': [], 'history': [], 'sources': [], **extra}
            cls.store._index_note(note)
        cls.store.db.commit()

    @classmethod
    def tearDownClass(cls):
        cls.store.close()
        cls.temp.cleanup()

    def top(self, query, project):
        result = self.store.context(query, project, budget=4000, agent='test')
        return [n['id'] for n in result['notes']][:5]

    def test_required_records_are_recalled_and_forbidden_ones_never_appear(self):
        misses, leaks = [], []
        for query, project, required, forbidden in SCENARIOS:
            got = self.top(query, project)
            misses += [(query, r, got) for r in required if r not in got]
            leaks += [(query, r) for r in forbidden if r in got]
        self.assertEqual(leaks, [], 'forbidden records leaked')
        self.assertEqual(misses, [], 'required records missed')

    def test_every_returned_note_is_current_and_approved(self):
        for query, project, _, _ in SCENARIOS:
            for ident in self.top(query, project):
                note = self.store.note(ident)
                self.assertEqual(note['status'], 'Geçerli')
                self.assertFalse(note.get('superseded_by'))


class GeneralRuleTests(unittest.TestCase):
    """The person's rules for every project reach every agent by their titles, and leave room for the project that was asked about."""
    RULES = ['Kullanıcıyla her zaman Türkçe konuş', 'Cevapların kısa olsun', 'Silmeden önce yedek al']

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        base = Path(self.temp.name)
        self.store = Store(base / 'db', base / 'vault')
        for n, title in enumerate(self.RULES):
            self.add(title, 'Genel', body=f'Açıklaması yalnız sorulunca gelir, sıra {n}.', kind=('Kural', 'Tercih')[n % 2])

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def add(self, title, project, body='Kısa açıklama.', kind='Kural', status='Geçerli', **extra):
        note = {'id': f'{project}-{title}', 'title': title, 'body': body, 'project': project, 'kind': kind, 'status': status,
                'revision': 1, 'tags': [], 'history': [], 'sources': [], **extra}
        self.store._index_note(note)
        self.store.db.commit()
        return note['id']

    def test_their_titles_come_first_in_every_answer(self):
        self.add('Kapaklar dikey çekilir', 'Ya Sonra')
        for query in ('kapak', 'hiçbir kaydın bilmediği kelimeler', '', 'uzun soru ' * 60):
            for project in ('Ya Sonra', 'Hiç duyulmamış proje', 'Genel', 'Tümü'):
                for budget in (900, 1550, 1800, 4000):
                    result = self.store.context(query, project, budget, 'test')
                    self.assertEqual(result['general_rules'], self.RULES, (query[:20], project, budget))
                    self.assertLess(list(result).index('general_rules'), list(result).index('notes'))

    def test_the_whole_rule_comes_only_when_the_question_is_about_it(self):
        own = self.add('Kapaklar dikey çekilir', 'Ya Sonra')
        self.assertEqual([n['id'] for n in self.store.context('kapak', 'Ya Sonra', 1800, 'test')['notes']], [own])
        asked = self.store.context('bir şey silmeden önce ne yapmalı', 'Ya Sonra', 1800, 'test')
        self.assertIn('Açıklaması yalnız sorulunca gelir, sıra 2.', [n['body'] for n in asked['notes']])

    def test_only_approved_rules_that_go_for_every_project_are_told(self):
        rule = self.add('Yerine yenisi geçen kural', 'Genel', superseded_by='Genel-' + self.RULES[0])
        self.assertTrue(self.store.note(rule)['superseded_by'])
        self.add('Hafızadan çıkarılan kural', 'Genel', excluded_curation=True)
        self.add('Arşivlenen kural', 'Genel', archived=True)
        self.add('İncelemedeki kural', 'Genel', status='İncelemede')
        self.add('Süresi dolan kural', 'Genel', valid_until='2020-11-30T23:59:00+00:00')
        self.add('Aceleyle yazılmış not', 'Genel', kind='Not')
        self.add('Kişisel bilgi', 'Kişisel')
        self.add('Başka projenin kuralı', 'Ya Sonra')
        for project in ('GabiOS', 'Tümü'):
            self.assertEqual(self.store.context('kural', project, 1800, 'test')['general_rules'], self.RULES)

    def test_a_long_list_leaves_the_project_its_room(self):
        self.store.put_note({'title': 'Ya Sonra', 'body': '', 'project': 'Ya Sonra', 'entity_type': 'project', 'status': 'Taslak',
                             'properties': {'purpose': 'Kısa filmler.', 'state': 'active'}})
        own = self.add('Kapaklar dikey çekilir', 'Ya Sonra', body='Kapaklar 4:5 oranında çekilir. ' * 6)
        before = self.store.context('kapak', 'Ya Sonra', 1200, 'test')
        for n in range(80):
            self.add(f'{n}. sıradaki uzun başlıklı genel kural ' + 'ayrıntı ' * (n % 20), 'Genel')
        for budget in (200, 350, 600, 900, 1200, 1800, 4000):
            result = self.store.context('kapak', 'Ya Sonra', budget, 'test')
            self.assertLessEqual(len(compact(result)) / 2, budget)
            self.assertLessEqual(result['estimated_tokens'], budget)
            self.assertLessEqual(len(compact(result['general_rules'])) / 2, budget / 4)
            if budget >= 900:
                self.assertEqual(result['general_rules'][:3], self.RULES)
                self.assertEqual([n['id'] for n in result['notes']][:1], [own])
                self.assertEqual(result['working_context'], before['working_context'])

    def test_a_record_names_its_conversation_and_not_the_log_file_of_it(self):
        self.add('Kapaklar dikey çekilir', 'Ya Sonra', sources=[{'conversation': 'a' * 64, 'turn': 3, 'agent': 'Codex', 'path': 'C:\\günlük.jsonl'}])
        self.add('Kapak yazısı kısa olur', 'Ya Sonra', sources=[{'path': 'C:\\hafıza.md', 'label': 'Kapaklar'}])
        given = {n['title']: n['sources'] for n in self.store.context('kapak', 'Ya Sonra', 1800, 'test')['notes']}
        self.assertEqual(given, {'Kapaklar dikey çekilir': [{'conversation': 'a' * 64, 'turn': 3, 'agent': 'Codex'}],
                                 'Kapak yazısı kısa olur': [{'path': 'C:\\hafıza.md', 'label': 'Kapaklar'}]})


if __name__ == '__main__':
    unittest.main()
