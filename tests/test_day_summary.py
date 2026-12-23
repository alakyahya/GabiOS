"""Historical evidence and transition semantics against isolated real Store DBs."""
import json
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from backend.core import Store
from backend.calendar_index import prepare_index, update_index
from backend import day_summary


class DaySummaryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name) / 'data', Path(self.temp.name) / 'vault')
        prepare_index(self.store.base / 'calendar.sqlite')
        day_summary.setup(self.store)
        app = FastAPI()
        app.include_router(day_summary.router)
        self.client = TestClient(app)

    def tearDown(self):
        self.client.close()
        self.store.close()
        self.temp.cleanup()

    def note(self, identifier, **fields):
        note = {'id': identifier, 'title': identifier, 'body': 'Content', 'project': 'GabiOS',
                'status': 'Geçerli', 'revision': 1, **fields}
        self.store.db.execute('INSERT OR REPLACE INTO notes VALUES(?,?,?)', (identifier, json.dumps(note), identifier))
        self.store.db.commit()
        return note

    def message(self, identifier, day, text='Bunu kalıcı tutalım', role='user', title='Çalışma'):
        self.store.db.execute('INSERT OR IGNORE INTO conversations(hash,agent,session_id,title,messages) VALUES(?,?,?,?,?)',
                              (identifier, 'Codex', identifier, title, json.dumps([{'role': role, 'text': text, 'time': day+'T10:00:00Z'}])))
        self.store.db.commit()
        update_index(self.store, self.store.base / 'calendar.sqlite', {})

    def revision(self, note, revision, at, status, actor='user'):
        snapshot = {**note, 'revision': revision, 'properties': {**note.get('properties', {}), 'status': status}}
        self.store.db.execute('INSERT INTO note_revisions VALUES(?,?,?,?,?,?,?)',
            (note['id'], revision, zlib.compress(json.dumps(snapshot).encode()), at, actor, note['title'], 'Taslak'))
        self.store.db.commit()

    def get(self, day='2026-09-30'):
        self.store.__dict__.pop('_answers', None)
        response = self.client.get('/api/day-summary', params={'day': day})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_decisions_use_exact_human_evidence_date_not_import(self):
        self.message('old', '2026-09-29')
        self.message('today', '2026-09-30')
        def evidence(identifier, quote='Bunu kalıcı tutalım', kind='human'):
            return [{'conversation': identifier, 'turn': 0, 'quote': quote, 'source_origin': {'kind': kind}}]
        self.note('old-decision', reviewed_by='explicit_user_evidence', sources=evidence('old'), updatedAt='2026-09-30T12:00:00Z')
        self.note('dated-decision', reviewed_by='explicit_user_evidence', sources=evidence('today'), updatedAt='2026-10-01T12:00:00Z')
        self.note('candidate', status='İncelemede', sources=evidence('today'))
        self.note('wrong-quote', reviewed_by='explicit_user_evidence', sources=evidence('today', 'Not present'))
        self.note('agent-prompt', reviewed_by='explicit_user_evidence', sources=evidence('today', kind='agent_task'))
        result = self.get()
        self.assertEqual([d['id'] for d in result['decisions']['items']], ['dated-decision'])
        self.assertEqual(result['decisions']['items'][0]['source']['hash'], 'today')
        self.assertEqual(self.get('2026-09-29')['decisions']['total'], 1)

    def test_the_order_of_another_session_is_no_decision_of_the_day(self):
        words = 'Bunu kalıcı tutalım'
        for identifier, text in (('person', words), ('order', 'Background (from the session that started this one):\n' + words),
                                 ('relayed', '<cross-session-message from="local_1">' + words + '</cross-session-message>')):
            turns = [{'role': 'user', 'text': text, 'time': '2026-09-30T10:00:00Z', 'source_origin': {'kind': 'user_role', 'thread_source': 'sdk'}}]
            self.store.db.execute('INSERT INTO conversations(hash,agent,session_id,title,messages) VALUES(?,?,?,?,?)', (identifier, 'Claude', identifier, 'Kapı', json.dumps(turns)))
            self.note('from-' + identifier, reviewed_by='explicit_user_evidence', sources=[{'conversation': identifier, 'turn': 0, 'quote': words}])
        update_index(self.store, self.store.base / 'calendar.sqlite', {})
        self.assertEqual([d['id'] for d in self.get()['decisions']['items']], ['from-person'])

    def test_completion_transitions_and_historical_remaining_not_due_date(self):
        task = self.note('finished-later', entity_type='task', properties={'status': 'done', 'due_date': '2026-09-30'})
        self.revision(task, 1, '2026-09-29T12:00:00+00:00', 'todo')
        self.revision(task, 2, '2026-10-01T12:00:00+00:00', 'done')
        task = self.note('completed', entity_type='task', properties={'status': 'done', 'due_date': '2026-10-05'})
        self.revision(task, 1, '2026-09-29T12:00:00+00:00', 'doing')
        self.revision(task, 2, '2026-09-30T12:00:00+00:00', 'done')
        imported = self.note('imported-done', entity_type='task', properties={'status': 'done'})
        self.revision(imported, 1, '2026-09-29T12:00:00+00:00', 'todo', 'import')
        self.revision(imported, 2, '2026-09-30T12:00:00+00:00', 'done', 'import')
        self.note('current-only', entity_type='task', properties={'status': 'todo'})
        result = self.get()['tasks']
        self.assertEqual([t['id'] for t in result['completed']['items']], ['completed'])
        self.assertEqual([t['id'] for t in result['remaining']['historical']['items']], ['finished-later'])
        self.assertEqual([t['id'] for t in result['remaining']['current']['items']], ['current-only'])

    def test_a_task_opened_again_the_same_day_is_not_finished(self):
        task = self.note('reopened', entity_type='task', properties={'status': 'todo'})
        for number, (hour, status) in enumerate([('08', 'todo'), ('10', 'done'), ('11', 'todo')], 1):
            self.revision(task, number, f'2026-09-30T{hour}:00:00+00:00', status)
        self.assertEqual(self.get()['tasks']['completed']['total'], 0)
        self.revision(task, 4, '2026-09-30T12:00:00+00:00', 'done')
        self.store.changed('notes')
        self.assertEqual(self.get()['tasks']['completed']['total'], 1)

    def test_manual_journal_and_clean_bounded_work(self):
        self.note('journal', entity_type='journal', body='Kendi yazdığım not.',
                  properties={'day': '2026-09-30', 'mood': 'Sakin', 'highlights': ['İş bitti']})
        for i in range(12):
            self.message('s'+str(i), '2026-09-30', title='# AGENTS.md instructions\n<INSTRUCTIONS>internal</INSTRUCTIONS>')
            self.store.db.execute('''INSERT OR REPLACE INTO conversations(hash,agent,session_id,title,project,cwd)
                VALUES(?,?,?,?,?,?)''', ('s'+str(i), 'Codex', 's'+str(i), 'Haritayı test et '+str(i), 'Game', 'C:\\Game'))
        self.store.db.commit()
        result = self.get()
        self.assertEqual(result['work']['total'], 12)
        self.assertEqual(len(result['work']['items']), 8)
        self.assertEqual(result['work']['items'][0]['title'], 'Haritayı test et 0')
        self.assertEqual(result['journal']['items'][0]['mood'], 'Sakin')
        self.assertEqual(result['journal']['items'][0]['body'], 'Kendi yazdığım not.')
        self.assertFalse(result['generated'])

    def test_empty_and_invalid_day(self):
        result = self.get()
        self.assertEqual(result['messages_total'], 0)
        for key in ('work', 'decisions', 'journal'):
            self.assertEqual(result[key]['items'], [])
        self.assertEqual(result['tasks']['completed']['total'], 0)
        for day in ('2026-02-30', '2026-9-30', '0000-01-01', 'hello'):
            self.assertEqual(self.client.get('/api/day-summary', params={'day': day}).status_code, 400)

    def test_evidence_without_an_origin_takes_it_from_its_message(self):
        self.message('source', '2026-09-30')
        turns = [{'role': 'user', 'text': 'Bunu kalıcı tutalım', 'source_origin': {'kind': 'human'}}]
        self.store.db.execute('''INSERT OR REPLACE INTO conversations(hash,agent,session_id,title,messages)
            VALUES(?,?,?,?,?)''', ('source', 'Codex', 'source', 'Kapı', json.dumps(turns)))
        self.note('original-origin', reviewed_by='explicit_user_evidence',
                  sources=[{'conversation': 'source', 'turn': 0, 'quote': 'Bunu kalıcı tutalım'}])
        with patch.object(day_summary, 'codex_metadata', return_value={}):
            self.assertEqual(self.get()['decisions']['total'], 1)
        with patch.object(day_summary, 'codex_metadata', return_value={'source': {'source': {'subagent': {}}}}):
            self.assertEqual(self.get()['decisions']['total'], 0)

    def test_the_persons_conversations_come_before_the_orders_of_scripts(self):
        order = 'draw one more picture of the small red door for the game'
        for identifier, title, project, held, opening, messages in (
                ('mine', 'Haritayı test edelim', 'Game', 'person', 'haritayı test edelim', 1), ('stop', 'dur, vazgeçtim', '', 'person', '', 1),
                ('nothing', 'Konuşma', '', 'person', '', 1), ('note', 'Checked and saved', 'Game', '', '', 1),
                ('order-1', 'A red door', 'Game', 'program', order, 3), ('order-2', 'A blue door', 'Game', 'program', order, 3), ('alone', 'Kapıyı say', '', 'program', 'say', 1)):
            turns = [{'role': 'user', 'text': 'Kapı', 'time': '2026-09-30T10:00:00Z'}] * messages
            self.store.db.execute('INSERT OR REPLACE INTO conversations(hash,agent,session_id,title,project,messages) VALUES(?,?,?,?,?,?)',
                                  (identifier, 'Codex', identifier, title, project, json.dumps(turns)))
            self.store.db.execute('INSERT INTO conversation_links(agent,session_id,held,name,opening,said) VALUES(?,?,?,?,?,?)', ('Codex', identifier, held, '', opening, messages))
        self.store.db.commit()
        update_index(self.store, self.store.base / 'calendar.sqlite', {})
        result = self.get()
        work = result['work']
        self.assertEqual((result['messages_total'], work['total'], work['yours'], work['agents']), (11, 4, 1, 1))
        self.assertEqual(work['items'][0]['title'], 'Haritayı test edelim')
        self.assertEqual([(p['project'], p['messages'], p['sessions'], [(w['title'], w['yours'], w['sessions'], w['messages']) for w in p['items']]) for p in work['projects']],
                         [('Game', 7, 3, [('Haritayı test edelim', True, 1, 1), ('A red door', False, 2, 6)]), ('', 1, 1, [('Kapıyı say', False, 1, 1)])])


if __name__ == '__main__':
    unittest.main()
