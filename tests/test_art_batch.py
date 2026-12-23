"""The bulk redraw with Claude replaced by canned answers: grouped plans, batches, stopping, restarts."""
import gzip
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import art_batch, claude_client, day_art
from backend.claude_client import ClaudeError
from backend.core import Store

STYLES = ['japanese woodblock print', 'swiss poster grid', 'botanical plate engraving', 'pixel mosaic tiles', 'stained glass window', 'embroidery sampler',
          'risograph zine overprint', 'paper collage cutout', 'tarot card gilding', 'blueprint cyanotype lines', 'isometric diorama toys', 'charcoal sketch smudge']


def plan(day, index):
    return {'day': day, 'title': f'Resim {index}', 'caption': 'Bir cümle.', 'style': STYLES[index % len(STYLES)], 'subject': f'subject {index}',
            'scene': f'Scene {index}.', 'motion': 'It turns.', 'palette': ['#112233', '#ddeeff'], 'mood': 'calm'}


SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 800"><circle r="4"><animate attributeName="r" values="4;8;4" dur="4s" repeatCount="indefinite"/></circle></svg>'


class ArtBatchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name) / 'data', Path(self.temp.name) / 'vault')
        with patch('threading.Thread.start'):
            day_art.setup(self.store)
        self.days = [f'2026-09-{n:02d}' for n in range(1, 13)]
        for day in self.days:
            self.store.db.execute("INSERT INTO day_art(day,revision,status,title,caption,plan,svg,error,models,cost,created,updated) "
                                  "VALUES(?,1,'ready','Eski','eski cümle','{}','<svg/>','','old-model',0.02,'2026-09-01','2026-09-01')", (day,))
        self.store.db.commit()
        self.sent, self.cancelled, self.asked = {}, [], []
        self.answers = {}
        self.patches = [patch.object(claude_client, 'batches_usable', return_value=True), patch.object(claude_client, 'api_key', return_value='sk-ant-test'),
                        patch.object(claude_client, 'ask', side_effect=self.ask), patch.object(claude_client, 'batch_open', side_effect=self.open),
                        patch.object(claude_client, 'batch_answers', side_effect=lambda i: self.answers.get(i)),
                        patch.object(claude_client, 'batch_cancel', side_effect=self.cancelled.append),
                        patch.object(day_art, 'day_context', side_effect=lambda day: (f'Tarih: {day}.', True))]
        for item in self.patches:
            item.start()

    def tearDown(self):
        for item in self.patches:
            item.stop()
        self.store.close()
        self.temp.cleanup()

    def ask(self, prompt, system, model, **kwargs):
        self.asked.append(prompt)
        days = [d for d in reversed(self.days) if f'=== {d} ===' in prompt]
        return json.dumps([plan(d, self.days.index(d)) for d in days]), 0.08

    def open(self, requests):
        identifier = f'msgbatch_{len(self.sent) + 1}'
        self.sent[identifier] = requests
        return identifier

    def finish(self, identifier, **special):
        self.answers[identifier] = {day: special.get(day.replace('-', '_'), (SVG, 0.3)) for day in self.sent[identifier]}

    def test_newest_days_go_out_in_groups_and_every_picture_replaces_its_old_one(self):
        day_art.start_redraw()
        self.assertEqual(art_batch.step(), 2)
        self.assertEqual(list(self.sent['msgbatch_1']), self.days[::-1][:8])
        self.assertIn('Motion: It turns.', self.sent['msgbatch_1']['2026-09-12'][0])
        self.assertEqual(day_art.redraw_state()['under_way'], 8)
        art_batch.step()
        self.assertEqual(list(self.sent['msgbatch_2']), self.days[::-1][8:])
        self.assertIn('Resim 11', self.asked[1])  # the second plan sees what the first group is about to become
        self.assertEqual(day_art.row('2026-09-12')['title'], 'Eski')  # nothing changes before the drawing is there
        self.finish('msgbatch_1')
        self.assertEqual(art_batch.step(), art_batch.LOOK_SECONDS)
        new = day_art.row('2026-09-12')
        self.assertEqual((new['title'], new['models'], new['revision'], new['status'], new['cost']), ('Resim 11', day_art.MODEL, 2, 'ready', 0.31))
        self.finish('msgbatch_2')
        self.assertIsNone(art_batch.step())
        state = day_art.redraw_state()
        self.assertEqual((state['remaining'], state['done'], state['under_way']), (0, 12, 0))
        with gzip.open(next(self.store.base.glob('day-art-before-*.json.gz')), 'rt', encoding='utf-8') as f:
            self.assertEqual(len(json.load(f)), 12)

    def test_a_trial_stops_by_itself(self):
        day_art.start_redraw(3)
        art_batch.step()
        self.assertEqual(len(self.sent['msgbatch_1']), 3)
        self.assertEqual(art_batch.step(), art_batch.LOOK_SECONDS)
        self.assertEqual(len(self.sent), 1)
        self.finish('msgbatch_1')
        art_batch.step()
        self.assertFalse(day_art.settings()['redraw'])
        self.assertEqual(day_art.redraw_state()['remaining'], 9)

    def test_stopping_cancels_open_batches_and_keeps_what_was_finished(self):
        day_art.start_redraw()
        art_batch.step()
        day_art.save_settings({**day_art.settings(), 'redraw': False})
        self.assertEqual(art_batch.step(), art_batch.LOOK_SECONDS)
        self.assertEqual(self.cancelled, ['msgbatch_1'])
        art_batch.step()
        self.assertEqual(self.cancelled, ['msgbatch_1'])  # asked once
        self.answers['msgbatch_1'] = {day: (SVG, 0.3) if day == '2026-09-12' else ClaudeError('İptal edildi.') for day in self.sent['msgbatch_1']}
        self.assertIsNone(art_batch.step())
        self.assertEqual(day_art.row('2026-09-12')['title'], 'Resim 11')
        self.assertEqual((day_art.row('2026-09-11')['title'], day_art.row('2026-09-11')['error']), ('Eski', ''))
        self.assertEqual(len(self.sent), 1)

    def test_a_restart_finds_its_batches_and_a_bad_drawing_keeps_the_old_picture(self):
        day_art.start_redraw(8)
        art_batch.step()
        art_batch._memory.clear()  # what a restart forgets
        self.assertEqual(len(art_batch.days_under_way(self.store)), 8)
        self.finish('msgbatch_1', **{'2026_09_12': ('<svg><broken', 0.3), '2026_09_11': ClaudeError('Zamanında işlenemedi.')})
        art_batch.step()
        self.assertEqual(day_art.row('2026-09-12')['title'], 'Eski')
        self.assertIn('SVG', day_art.row('2026-09-12')['error'])
        self.assertIn('Zamanında', day_art.row('2026-09-11')['error'])
        self.assertEqual(day_art.row('2026-09-10')['title'], 'Resim 9')
        # A failed day rests before it is tried again.
        self.assertNotIn('2026-09-12', day_art.outdated_days())

    def test_plans_are_not_paid_for_twice_when_sending_fails(self):
        day_art.start_redraw()
        with patch.object(claude_client, 'batch_open', side_effect=ClaudeError('API kullanılamadı')):
            with self.assertRaises(ClaudeError):
                art_batch.step()
        self.assertEqual(len(self.asked), 1)
        art_batch.step()
        self.assertEqual(len(self.asked), 1)
        self.assertEqual(len(self.sent['msgbatch_1']), 8)

    def test_a_plan_that_repeats_is_asked_for_again_once(self):
        def same_style(prompt, system, model, **kwargs):
            self.asked.append(prompt)
            days = [d for d in reversed(self.days) if f'=== {d} ===' in prompt]
            return json.dumps([{**plan(d, self.days.index(d)), 'style': 'japanese woodblock print'} for d in days]), 0.05
        with patch.object(claude_client, 'ask', side_effect=same_style):
            plans, cost = day_art.plan_days(self.days[:3])
        self.assertEqual((len(plans), len(self.asked), round(cost, 2)), (3, 2, 0.1))
        self.assertIn('rejected', self.asked[1])
        self.assertNotIn(f'=== {self.days[2]} ===', self.asked[1])  # the first plan of the group was fine


class BatchAnswerTests(unittest.TestCase):
    def test_answers_carry_the_batch_price_and_failures_their_reason(self):
        from types import SimpleNamespace as N
        done = lambda text, stop='end_turn': N(type='succeeded', message=N(stop_reason=stop, content=[N(type='thinking'), N(type='text', text=text)], usage=N(input_tokens=1000, output_tokens=20000)))
        results = [N(custom_id='a', result=done('<svg/>')), N(custom_id='b', result=done('', 'max_tokens')), N(custom_id='c', result=N(type='expired')),
                   N(custom_id='d', result=N(type='errored', error=N(error=N(message='too long'))))]
        batches = N(retrieve=lambda i: N(processing_status='ended'), results=lambda i: iter(results))
        with patch.object(claude_client, '_sdk', return_value=N(messages=N(batches=batches))):
            answers = claude_client.batch_answers('msgbatch_1')
        self.assertEqual(answers['a'], ('<svg/>', 0.202))
        self.assertIn('uzunluk', str(answers['b']))
        self.assertIn('Zamanında', str(answers['c']))
        self.assertIn('too long', str(answers['d']))


if __name__ == '__main__':
    unittest.main()
