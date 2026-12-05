"""Automatic review keeps durable user rules, drops noise and stays reversible."""
import tempfile
import unittest
from pathlib import Path

from backend import triage
from backend.core import Store


def candidate(store, ident, body, agent='Hermes', session='s1', project='Genel', origin='history_candidate', kind='Plan'):
    note = {'id': ident, 'title': body[:80], 'body': body, 'quote': body, 'project': project, 'kind': kind, 'status': 'İncelemede',
            'origin': origin, 'revision': 1, 'tags': [], 'history': [],
            'sources': [{'conversation': 'c-' + ident, 'turn': 0, 'quote': body, 'role': 'user', 'agent': agent, 'session_id': session}]}
    store._index_note(note)
    store.db.commit()
    return note


class TriageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name) / 'data', Path(self.temp.name) / 'vault')

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def verdict(self, ident):
        return self.store.note(ident)['triage']['verdict']

    def test_verdicts(self):
        candidate(self.store, 'rule', 'Konuşma tarzımız her zaman samimi bir sohbet havasında olmalı.')
        candidate(self.store, 'question', 'Bunu her zaman böyle mi yapacağız sence?')
        candidate(self.store, 'oneoff', 'Şimdi kaldığın yerden devam et ve hatayı onar kesinlikle.')
        candidate(self.store, 'reply', 'Tabi ki böyle yapalım normal oyunda asla çalışmasın bu kanka.')
        candidate(self.store, 'spec', '## My request: aşağıdaki görevleri sırayla yap\n- bir\n- iki\n- üç')
        candidate(self.store, 'log', '30 Eylül: üretim hattı sırada, başarı bekleniyor.', origin='agent_record', kind='result')
        result = triage.run(self.store)
        self.assertEqual(result['pending'], 6)
        self.assertEqual(self.verdict('rule'), 'approve')
        note = self.store.note('rule')
        self.assertEqual(note['status'], 'Geçerli')
        self.assertEqual(note['reviewed_by'], 'auto_triage')
        for ident in ('question', 'oneoff', 'spec', 'log'):
            self.assertEqual(self.verdict(ident), 'dismiss', ident)
            self.assertTrue(self.store.note(ident)['excluded_curation'])
        self.assertNotEqual(self.verdict('reply'), 'approve')
        # A second pass with unchanged rules does nothing.
        self.assertEqual(triage.run(self.store), {'pending': 0})

    def test_duplicates_merge_into_one_record_with_all_evidence(self):
        candidate(self.store, 'a', 'Her zaman Türkçe cevap ver, soruları da Türkçe sor.', session='s1')
        candidate(self.store, 'b', 'Her zaman Türkçe cevap ver ve soruları Türkçe sor.', session='s2')
        result = triage.run(self.store)
        self.assertEqual(result['merged'], 1)
        merged = [self.store.note(i) for i in ('a', 'b')]
        survivor = next(n for n in merged if not n.get('superseded_by'))
        self.assertEqual(len(survivor['sources']), 2)

    def test_undo_returns_to_inbox_and_is_never_retriaged(self):
        candidate(self.store, 'rule', 'Asla tarayıcı alert kullanma, her zaman sayfa içi bildirim göster.')
        triage.run(self.store)
        note = self.store.note('rule')
        triage.undo(self.store, 'rule', note['revision'])
        note = self.store.note('rule')
        self.assertEqual(note['status'], 'İncelemede')
        self.assertTrue(note['triage_locked'])
        self.assertEqual(triage.run(self.store), {'pending': 0})

    def test_codex_subagent_prompts_are_not_auto_approved(self):
        candidate(self.store, 'sub', 'Her zaman kısa ve kalıcı raporlar yaz, asla uzun döküm verme.', agent='Codex', session='unknown-thread')
        triage.run(self.store)
        self.assertNotEqual(self.verdict('sub'), 'approve')


if __name__ == '__main__':
    unittest.main()
