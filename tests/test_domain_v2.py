"""Isolated real-Store API tests. Never import the running server/global Store."""
import json
import tempfile
import unittest
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from backend.core import Store
from backend import domain_v2, workspace


class DomainTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.store = Store(self.base / 'db', self.base / 'vault')
        domain_v2.setup(self.store)
        workspace.setup(self.store)
        app = FastAPI()
        app.include_router(domain_v2.router)
        app.include_router(workspace.router)
        self.client = TestClient(app)

    def tearDown(self):
        self.client.close()
        self.store.close()
        self.temp.cleanup()

    def create(self, collection, payload):
        response = self.client.post('/api/v2/' + collection, json=payload)
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def test_persistence_restart_revision_conflict_and_recoverable_archive(self):
        project = self.create('projects', {'title': 'Gerçek test projesi', 'properties': {'state': 'active', 'purpose': 'Test kapsamı'}})
        task = self.create('tasks', {'title': 'Doğrulanacak çalışma', 'body': 'Kalıcı görev metni', 'properties': {'project_id': project['id'], 'due_date': '2026-10-01', 'priority': 'high'}})
        self.assertEqual(task['project'], project['title'])
        self.assertEqual(task['status'], 'todo')
        self.assertEqual(self.store.note(task['id'])['status'], 'Taslak')
        done = self.client.patch('/api/v2/tasks/' + task['id'], json={'expectedRevision': task['revision'], 'properties': {'status': 'done'}})
        self.assertEqual(done.status_code, 200)
        latest = done.json()
        stale = self.client.patch('/api/v2/tasks/' + task['id'], json={'expectedRevision': task['revision'], 'body': 'Eski ekran'})
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(self.client.get('/api/v2/workspace').json()['counts']['completed_tasks'], 1)
        archived = self.client.delete('/api/v2/tasks/' + task['id'], params={'expectedRevision': latest['revision']})
        self.assertEqual(archived.status_code, 200)
        self.assertTrue(archived.json()['archived'])
        self.assertEqual(self.client.get('/api/v2/tasks').json()['items'], [])
        self.assertEqual(len(self.client.get('/api/v2/archive').json()['items']), 1)
        self.assertEqual(self.client.get('/api/v2/workspace').json()['counts']['completed_tasks'], 0)
        self.store.close()
        self.store = Store(self.base / 'db', self.base / 'vault')
        domain_v2.setup(self.store)
        workspace.setup(self.store)
        persisted = self.client.get('/api/v2/tasks/' + task['id']).json()
        self.assertEqual(persisted['body'], 'Kalıcı görev metni')
        self.assertTrue(persisted['archived'])
        restored = self.client.patch('/api/v2/tasks/' + task['id'], json={'expectedRevision': persisted['revision'], 'archived': False})
        self.assertEqual(restored.status_code, 200)
        self.assertFalse(restored.json()['archived'])
        self.assertEqual(self.client.get('/api/v2/workspace').json()['counts']['completed_tasks'], 1)

    def test_obisidian_text_is_canonical_and_invalidates_stale_task_form(self):
        task = self.create('tasks', {'title': 'Görev başlığı', 'body': 'İlk görev açıklaması'})
        path = self.store.vault / 'Projeler' / 'Kişisel.md'
        path.write_text(path.read_text(encoding='utf-8').replace('İlk görev açıklaması', 'Obsidian açıklaması').replace('## Görev başlığı', '## Obsidian başlığı'), encoding='utf-8')
        observed = self.client.get('/api/v2/tasks/' + task['id']).json()
        self.assertEqual(observed['body'], 'Obsidian açıklaması')
        self.assertEqual(observed['title'], 'Obsidian başlığı')
        self.assertGreater(observed['revision'], task['revision'])
        conflict = self.client.patch('/api/v2/tasks/' + task['id'], json={'expectedRevision': task['revision'], 'body': 'Geçmiş form'})
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(self.store.note(task['id'])['properties']['status'], 'todo')

    def test_day_is_human_event_date_separate_from_ingestion_and_no_inferred_mood(self):
        journal = self.create('journal', {'title': 'Önceki gün', 'body': 'Kullanıcının gün notu', 'properties': {'day': '2025-02-28'}})
        self.assertEqual(journal['day'], '2025-02-28')
        self.assertEqual(journal['mood'], '')
        self.assertNotEqual(journal['createdAt'][:10], journal['day'])
        for invalid in ['2025-02-29', '2026-13-01', '2026-1-01', 123]:
            response = self.client.post('/api/v2/journal', json={'title': 'Geçersiz', 'properties': {'day': invalid}})
            self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(self.client.post('/api/v2/journal', json={'title': 'Tarihsiz'}).status_code, 422)

    def test_rejects_invalid_typed_payloads_and_preserves_linked_note_provenance(self):
        note = self.store.put_note({'title': 'Kaynaklı not', 'body': 'İnsan ifadesi', 'project': 'Test', 'sources': [{'path': 'source.jsonl', 'quote': 'İnsan ifadesi'}]})
        person = self.create('people', {'name': 'Test kişisi', 'properties': {'note_ids': [note['id']], 'aliases': ['Test adı']}})
        changed = self.client.patch('/api/v2/people/' + person['id'], json={'expectedRevision': person['revision'], 'relationship': 'İş arkadaşı'})
        self.assertEqual(changed.status_code, 200)
        self.assertEqual(changed.json()['note_ids'], [note['id']])
        self.assertEqual(self.store.note(note['id'])['sources'][0]['quote'], 'İnsan ifadesi')
        bad = [
            ('tasks', {'title': 'x', 'properties': {'status': 'Geçerli'}}),
            ('tasks', {'title': 'x', 'properties': {'project_id': 'missing'}}),
            ('people', {'title': 'x', 'properties': {'aliases': 'not a list'}}),
            ('people', {'title': 'x', 'properties': {'note_ids': ['missing']}}),
            ('views', {'title': 'x', 'properties': {'layout': 'unknown'}}),
            ('views', {'title': 'x', 'properties': {'filters': {'path': 'C:\\Windows'}}}),
            ('projects', {'title': 'x', 'properties': {'state': '100%'}}),
            ('tasks', {'title': '', 'body': 'text'}),
        ]
        for collection, payload in bad:
            response = self.client.post('/api/v2/' + collection, json=payload)
            self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(self.client.patch('/api/v2/people/' + person['id'], json={'body': 'no revision'}).status_code, 422)

    def test_a_name_on_a_record_makes_no_project_and_a_new_name_takes_the_records_along(self):
        self.store.put_note({'title': 'Gerçek proje kararı', 'body': 'Korunan geçmiş', 'project': 'Kaynak Projesi', 'status': 'Geçerli'})
        self.assertEqual(self.client.get('/api/v2/projects').json()['items'], [])
        project = self.create('projects', {'title': 'Kaynak Projesi'})
        self.assertEqual(project['state'], 'unknown')
        self.assertEqual(project['purpose'], '')
        renamed = self.client.patch('/api/v2/projects/' + project['id'], json={'expectedRevision': project['revision'], 'title': 'Yeni proje adı'})
        self.assertEqual(renamed.status_code, 200)
        self.assertIn('Kaynak Projesi', renamed.json()['aliases'])
        self.assertEqual(len(self.client.get('/api/v2/projects').json()['items']), 1)
        detail = self.client.get('/api/v2/projects/' + project['id']).json()
        self.assertEqual((detail['notes'][0]['body'], detail['notes'][0]['project']), ('Korunan geçmiş', 'Yeni proje adı'))
        self.assertEqual(self.client.get('/api/v2/workspace').json()['events'][0]['type'], 'workspace_updated')

    def test_a_project_counts_all_its_conversations_and_lists_the_latest_first(self):
        project = self.create('projects', {'title': 'Kayıkçı'})
        # Written in another order than they were held, with the times each provider writes.
        for number, at in enumerate(['1790766000', '2026-10-05T10:00:00Z', '1790762400000', *['2026-01-01T00:00:00Z'] * 200]):
            self.store.db.execute('INSERT INTO conversations(hash,agent,session_id,title,project,messages,turn_count,updated,last_at) VALUES(?,?,?,?,?,?,1,?,?)',
                                  (f'h{number}', 'Codex', f's{number}', f'Konu {number}', 'Kayıkçı', '[]', f'2026-11-01T00:00:{number % 60:02}Z', at))
        self.store.db.commit()
        detail = self.client.get('/api/v2/projects/' + project['id']).json()
        self.assertEqual((detail['conversation_count'], detail['last_conversation']['title']), (203, 'Konu 1'))
        by = lambda **query: self.client.get('/api/conversation-list', params=query).json()
        self.assertEqual(len(by(limit=180)['items']), 180)
        for project_ in (project['id'], 'kayıkçı'):  # a page knows the project by its id, a person by its name
            self.assertEqual([c['title'] for c in by(project=project_, limit=3)['items']], ['Konu 1', 'Konu 0', 'Konu 2'])
        self.assertIsNone(self.client.get('/api/v2/projects/' + self.create('projects', {'title': 'Boş'})['id']).json()['last_conversation'])

    def test_saved_views_persist_exact_filters_and_layout(self):
        view = self.create('views', {'title': 'Açık GabiOS görevleri', 'properties': {'route': 'tasks', 'layout': 'board', 'filters': {'project': 'GabiOS', 'status': 'todo'}, 'columns': ['title', 'status', 'priority']}})
        stored = self.client.get('/api/v2/views/' + view['id']).json()
        self.assertEqual(stored['filters'], {'project': 'GabiOS', 'status': 'todo'})
        self.assertEqual(stored['layout'], 'board')
        self.assertEqual(stored['columns'], ['title', 'status', 'priority'])

    def test_session_listing_has_one_current_snapshot_and_keeps_capture_sources(self):
        from backend.sources import conversation, turn
        short = conversation('Codex', 'same-session', [turn('user', 'mesaj 0', '2026-09-29T10:00:00Z')], 'short.jsonl', title='Kısa', created='2026-09-29T10:00:00Z')
        full = {**short, 'source_path': 'full.jsonl', 'turns': short['turns'] + [turn('assistant', 'yanıt', '2026-09-29T10:01:00Z'), turn('user', 'mesaj 2', '2026-09-29T10:02:00Z')]}
        self.store.capture(short)
        self.store.capture(full)
        self.store.capture(short)
        listing = self.client.get('/api/conversation-list').json()
        self.assertEqual(listing['total'], 1)
        self.assertEqual(listing['items'][0]['turn_count'], 3)
        captures = self.client.get('/api/v2/conversation-captures', params={'agent': 'Codex', 'session_id': 'same-session'}).json()
        self.assertEqual(captures['total'], 1)
        self.assertEqual(len(captures['items'][0]['captures']), 2)
        self.assertEqual(captures['items'][0]['previous_snapshots'], 1)
        self.assertTrue(captures['originals_preserved'])

if __name__ == '__main__':
    unittest.main()
