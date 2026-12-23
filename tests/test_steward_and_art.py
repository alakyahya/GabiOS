"""Background agents with Claude replaced by canned answers: decisions are logged and reversible."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import claude_client, day_art, steward
from backend.core import Store
from backend.claude_client import ClaudeError


class StewardTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name) / 'data', Path(self.temp.name) / 'vault')
        steward.STORE = self.store
        with patch('threading.Thread.start'):
            steward.setup(self.store)

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def candidate(self, ident, body):
        note = {'id': ident, 'title': body[:60], 'body': body, 'project': 'Genel', 'kind': 'Plan', 'status': 'İncelemede', 'revision': 1,
                'tags': [], 'history': [], 'sources': []}
        self.store._index_note(note)
        self.store.db.commit()

    def test_inbox_decisions_are_applied_logged_and_undoable(self):
        self.candidate('keep', 'Raporlar her zaman Türkçe olsun')
        self.candidate('drop', 'şu dosyayı bir kontrol et')
        answer = [{'id': 'keep', 'verdict': 'approve', 'kind': 'Tercih', 'title': 'Raporlar Türkçe yazılır', 'reason': 'Kalıcı dil tercihi.'},
                  {'id': 'drop', 'verdict': 'dismiss', 'reason': 'Tek seferlik talimat.'},
                  {'id': 'missing', 'verdict': 'approve', 'reason': 'yok'}]
        with patch.object(claude_client, 'ask_json', return_value=(answer, 0.0)):
            self.assertEqual(steward.inbox_job(), 2)
        kept = self.store.note('keep')
        self.assertEqual((kept['status'], kept['kind'], kept['title'], kept['reviewed_by']), ('Geçerli', 'Tercih', 'Raporlar Türkçe yazılır', 'steward'))
        self.assertTrue(self.store.note('drop')['excluded_curation'])
        actions = steward.overview()['actions']
        self.assertEqual(len(actions), 2)
        steward.undo(next(a['id'] for a in actions if a['target_id'] == 'keep'))
        restored = self.store.note('keep')
        self.assertEqual(restored['status'], 'İncelemede')
        self.assertTrue(restored['triage_locked'])
        # A record the user took back is never decided again.
        with patch.object(claude_client, 'ask_json', return_value=([], 0.0)) as ask:
            steward.inbox_job()
            sent = json.loads(ask.call_args[0][0]) if ask.called else []
        self.assertNotIn('keep', [s['id'] for s in sent])

    def test_duplicates_are_looked_for_again_only_after_records_changed(self):
        for i in range(5):
            self.store.put_note({'id': f'r{i}', 'title': f'Kural {i}', 'body': f'Kural {i} her zaman geçerlidir', 'project': 'Genel', 'kind': 'Kural', 'status': 'Geçerli'})
        answer = {'groups': [{'keep': 'r0', 'drop': ['r1'], 'reason': 'Aynı kural.'}]}
        with patch.object(claude_client, 'ask_json', return_value=(answer, 0.0)) as ask:
            self.assertEqual([steward.duplicate_job() for _ in range(3)], [1, 0, 0])
            self.assertEqual(ask.call_count, 1)
            self.assertEqual(self.store.note('r1')['superseded_by'], 'r0')
            self.store.put_note({'id': 'r2', 'body': 'Kural 2 artık değişti'}, expected=1)
            ask.return_value = ({'groups': []}, 0.0)
            self.assertEqual([steward.duplicate_job() for _ in range(2)], [0, 0])
            self.assertEqual(ask.call_count, 2)
            # An answer that never came is asked for again.
            self.store.put_note({'id': 'r3', 'body': 'Kural 3 de değişti'}, expected=1)
            ask.side_effect = ClaudeError('Claude ulaşılamadı.')
            for _ in range(2):
                self.assertRaises(ClaudeError, steward.duplicate_job)
            self.assertEqual(ask.call_count, 4)

    def test_unreachable_claude_stops_the_run_without_crashing(self):
        self.candidate('a', 'Her zaman kısa yaz')
        with patch.object(claude_client, 'ask_json', side_effect=ClaudeError('Claude ulaşılamadı.')):
            summary = steward.run_once()
        self.assertIn('hata', summary['inbox'])
        ran = steward.STATE['last_run']
        with patch('threading.Thread.start'):  # after a restart it still knows when that was
            steward.STATE['last_run'] = None
            steward.setup(self.store)
        self.assertEqual(steward.STATE['last_run'][:19], ran[:19])


class DayArtTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name) / 'data', Path(self.temp.name) / 'vault')
        with patch('threading.Thread.start'):
            day_art.setup(self.store)

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def test_plan_then_draw_stores_sanitized_svg(self):
        plan = json.dumps({'title': 'Sessiz cumartesi', 'caption': 'Arşiv masasında bir gün.', 'scene': 'A desk lamp over index cards.',
                           'palette': ['#112233', 'not-a-colour', '#ddeeff'], 'mood': 'calm'})
        svg = ('Here it is:\n<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 800" onload="alert(1)">'
               '<script>alert(1)</script><rect width="1200" height="800" fill="#112233"/>'
               '<image href="https://evil.example/x.png"/><a href="javascript:alert(1)"><circle r="4">'
               '<animate attributeName="r" values="4;8;4" dur="4s" repeatCount="indefinite"/></circle>'
               '<set attributeName="href" to="javascript:alert(1)"/></a></svg>')
        answers = iter([(plan, 0.001), (svg, 0.02)])
        with patch.object(day_art, 'day_context', return_value=('Tarih: 2026-10-24', True)), \
             patch.object(claude_client, 'ask', side_effect=lambda *a, **k: next(answers)):
            day_art.generate('2026-10-24')
        art = day_art.row('2026-10-24')
        self.assertEqual(art['status'], 'ready')
        self.assertEqual(art['title'], 'Sessiz cumartesi')
        for bad in ('<script', 'onload', '<image', 'javascript:', 'Here it is'):
            self.assertNotIn(bad, art['svg'])
        self.assertTrue(art['svg'].startswith('<svg'))
        self.assertEqual(art['models'], 'claude-opus-5-6')
        self.assertTrue(day_art.public(art)['animated'])
        # Calendar pages get the same picture without its motion.
        still = day_art.image('2026-10-24', still_only=True).body.decode()
        self.assertNotIn('<animate', still)
        self.assertIn('<circle r="4"></circle>', still)
        self.assertIn('<animate', day_art.image('2026-10-24', still_only=False).body.decode())
        self.assertEqual(json.loads(art['plan'])['palette'], ['#112233', '#ddeeff'])

    def test_only_active_days_are_due_and_backfill_waits_for_key(self):
        with patch.object(day_art, 'active_days', return_value=['2026-10-23', '2026-10-20']), \
             patch.object(claude_client, 'api_key', return_value=None):
            self.assertNotIn('2026-10-20', day_art.due_days())
        with patch.object(day_art, 'active_days', return_value=['2026-10-23', '2026-10-20']), \
             patch.object(claude_client, 'api_key', return_value='sk-ant-test'):
            due = day_art.due_days()
        self.assertEqual([d for d in due if d < '2026-10-24'], ['2026-10-23', '2026-10-20'])
        # Once started, the batch continues on the Claude session even without a key.
        with patch.object(day_art, 'active_days', return_value=['2026-10-23']), \
             patch.object(claude_client, 'api_key', return_value=None):
            self.assertIn('2026-10-23', day_art.due_days())

    def test_planner_sees_recent_drawings_and_repeats_are_replanned(self):
        old = {'title': 'Eski', 'caption': 'c', 'style': 'risograph zine two-colour', 'subject': 'paper boats',
               'scene': 's', 'palette': ['#111111']}
        self.store.db.execute("INSERT INTO day_art(day,revision,status,title,caption,plan,svg,error,models,cost,created,updated) "
                              "VALUES('2026-10-20',1,'ready','Eski','c',?,'<svg/>','','',0,'x','x')", (json.dumps(old),))
        self.store.db.commit()
        stock = {'title': 'Boğazda akşam', 'caption': 'c', 'style': 'flat editorial illustration', 'subject': 'ferry',
                 'scene': 'A ferry on the Bosphorus in Istanbul at dusk.', 'palette': ['#223344']}
        fresh = {'title': 'Kuyruktaki Kartlar', 'caption': 'c', 'style': 'Japanese woodblock print', 'subject': 'cranes sorting cards',
                 'scene': 'Cranes sort cards in a woodblock landscape.', 'palette': ['#aa3322']}
        prompts = []
        answers = iter([(json.dumps(stock), 0.001), (json.dumps(fresh), 0.001), ('<svg viewBox="0 0 1200 800"><rect/></svg>', 0.02)])

        def ask(prompt, system, model, **kwargs):
            prompts.append(prompt)
            return next(answers)

        with patch.object(day_art, 'day_context', return_value=('Tarih: 2026-10-24 (Cumartesi).\nÇalışma: kuyruk düzeni', True)), \
             patch.object(claude_client, 'ask', side_effect=ask):
            day_art.generate('2026-10-24')
        self.assertNotIn('İstanbul', prompts[0])
        self.assertIn('risograph zine two-colour', prompts[0])  # the planner is told what to move away from
        self.assertIn('bosphorus', prompts[1].lower())  # the second attempt says why the first was rejected
        self.assertIn('Art direction: Japanese woodblock print', prompts[2])
        self.assertEqual(day_art.row('2026-10-24')['title'], 'Kuyruktaki Kartlar')
        too_close = {**fresh, 'style': 'risograph zine, two-colour overprint'}
        self.assertIn('2026-10-20', day_art.repetition(too_close, day_art.recent_drawings('2026-10-25'), 'x'))

    def test_a_day_without_a_drawing_shows_the_last_one_before_it(self):
        self.assertEqual((day_art.get_day('2026-10-02')['art'], day_art.get_day('2026-10-02')['last']), (None, None))
        self.store.db.execute("INSERT INTO day_art(day,revision,status,title,svg) VALUES('2026-09-30',1,'ready','Ay sonu','<svg/>')")
        self.store.db.commit()
        self.assertEqual(day_art.get_day('2026-10-02')['last']['title'], 'Ay sonu')  # also across the end of a month
        shown = day_art.get_day('2026-09-30')
        self.assertEqual((shown['art']['title'], shown['last']), ('Ay sonu', None))

    def test_a_day_is_drawn_once_it_is_over(self):
        class Clock(day_art.datetime):
            @classmethod
            def now(cls, tz=None):
                return day_art.datetime(2026, 10, 26, 0, 1, tzinfo=day_art.TZ)

        def drawn(day, at, plan='{"style": "woodblock"}'):
            self.store.db.execute("INSERT INTO day_art(day,revision,status,title,caption,plan,svg,error,models,cost,created,updated) "
                                  "VALUES(?,1,'ready','t','c',?,'<svg/>','','',0,?,?)", (day, plan, at, at))
            self.store.db.commit()

        drawn('2026-10-25', '2026-10-25T22:30:00+03:00')  # drawn by hand before the day ended
        drawn('2026-10-23', '2026-10-24T10:00:00+03:00')  # drawn after its day: kept
        with patch.object(day_art, 'datetime', Clock), \
             patch.object(day_art, 'active_days', return_value=['2026-10-26', '2026-10-25', '2026-10-23', '2026-10-20']), \
             patch.object(claude_client, 'api_key', return_value='sk-ant-test'):
            self.assertEqual(day_art.due_days(), ['2026-10-25', '2026-10-20'])
        # Yesterday does not wait for the backfill key.
        with patch.object(day_art, 'datetime', Clock), \
             patch.object(day_art, 'active_days', return_value=['2026-10-25', '2026-10-20']), \
             patch.object(day_art, 'backfill_allowed', return_value=False):
            self.assertEqual(day_art.due_days(), ['2026-10-25'])
        self.assertGreater(day_art.seconds_to_midnight(), 0)
        # Pictures by an earlier model wait for the user. With an API key they go out in batches (art_batch);
        # the signed-in session draws them here, newest first, after the missing ones.
        drawn('2026-10-21', '2026-10-22T10:00:00+03:00')
        drawn('2026-10-19', '2026-10-20T10:00:00+03:00')
        self.store.db.execute("UPDATE day_art SET models='claude-opus-5-6' WHERE day='2026-10-23'")
        self.store.db.commit()
        days = ['2026-10-25', '2026-10-23', '2026-10-21', '2026-10-20', '2026-10-19']
        with patch.object(day_art, 'datetime', Clock), \
             patch.object(day_art, 'active_days', return_value=days), \
             patch.object(claude_client, 'api_key', return_value='sk-ant-test'):
            self.assertEqual(day_art.due_days(), ['2026-10-25', '2026-10-20'])
            day_art.redraw_all({'start': True})
            self.assertEqual(day_art.due_days(), ['2026-10-25', '2026-10-20'])
            self.assertEqual(day_art.outdated_days(), ['2026-10-25', '2026-10-21', '2026-10-19'])
            state = day_art.redraw_state()
            self.assertEqual((state['active'], state['remaining'], state['done'], state['under_way']), (True, 3, 1, 0))
            self.assertEqual(len(list(self.store.base.glob('day-art-before-*.json.gz'))), 1)
        with patch.object(day_art, 'datetime', Clock), \
             patch.object(day_art, 'active_days', return_value=days), \
             patch.object(claude_client, 'api_key', return_value=None):
            self.assertEqual(day_art.due_days(), ['2026-10-25', '2026-10-20', '2026-10-21', '2026-10-19'])
        # A redraw that failed keeps its old picture and waits six hours instead of looping.
        self.store.db.execute("UPDATE day_art SET error='Claude ulaşılamadı.', updated='2026-10-25T23:50:00+03:00' WHERE day='2026-10-19'")
        self.store.db.commit()
        with patch.object(day_art, 'datetime', Clock), \
             patch.object(day_art, 'active_days', return_value=['2026-10-21', '2026-10-19']), \
             patch.object(claude_client, 'api_key', return_value=None):
            self.assertEqual(day_art.due_days(), ['2026-10-25', '2026-10-21'])
            day_art.redraw_all({'start': False})
            self.assertEqual(day_art.due_days(), [])

    def test_a_malformed_drawing_never_replaces_a_good_one(self):
        with self.assertRaises(ClaudeError):
            day_art.sanitize('<svg viewBox="0 0 1200 800"><g><rect/></svg>')

    def test_failure_is_recorded_and_retried_later(self):
        with patch.object(day_art, 'day_context', return_value=('x', False)), \
             patch.object(claude_client, 'ask', side_effect=ClaudeError('Claude ulaşılamadı.')):
            day_art.generate('2026-10-20')
        art = day_art.row('2026-10-20')
        self.assertEqual(art['status'], 'failed')
        self.assertIn('ulaşılamadı', art['error'])


if __name__ == '__main__':
    unittest.main()
