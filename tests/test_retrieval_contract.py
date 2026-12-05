"""Frozen retrieval contract for memory_context.

Synthetic records only, no user data. Each scenario names the records that must appear in the
top five and the records that must never appear (superseded, unreviewed, expired, other project).
Do not loosen an expectation to make a change pass: a new expectation needs its own scenario.
Gates: required recall@5 = 100 %, forbidden results = 0.
"""
import tempfile
import unittest
from pathlib import Path

from backend.core import Store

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


if __name__ == '__main__':
    unittest.main()
