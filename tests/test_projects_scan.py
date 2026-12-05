"""The project list follows the workspace folder: new folders appear, groups split into projects."""
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import api_v3, claude_client, projects_scan, steward
from backend.core import Store


class ProjectScanTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.workspace = root / 'workspace'
        self.store = Store(root / 'data', root / 'vault')
        with patch('threading.Thread.start'):
            projects_scan.setup(self.store)
            steward.setup(self.store)
        api_v3.setup(self.store)
        self.patch = patch.object(projects_scan, 'WORKSPACE', self.workspace)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.store.close()
        self.temp.cleanup()

    def folder(self, *parts, files=('README.md',)):
        path = self.workspace.joinpath(*parts)
        path.mkdir(parents=True, exist_ok=True)
        for name in files:
            (path / name).write_text('# ' + parts[-1], encoding='utf-8')
        return path

    def projects(self):
        return {n['title']: n for n in self.store.summary_notes() if n.get('entity_type') == 'project'}

    def test_folders_become_projects_and_groups_split(self):
        self.folder('Oyun', files=('project.godot',))
        self.folder('Sesli Kitaplar', 'Kitap A', files=())
        self.folder('Sesli Kitaplar', 'Kitap B', files=('package.json',))
        self.folder('Repo Kabı', 'Asıl Repo')
        self.folder('Repo Kabı', 'tmp-repo')
        (self.workspace / 'Repo Kabı' / 'notlar.txt').write_text('x', encoding='utf-8')
        self.folder('Ai Hafıza', 'Gabi')
        result = projects_scan.scan()
        self.assertEqual(result['created'], 4)
        self.assertEqual(set(self.projects()), {'Oyun', 'Kitap A', 'Kitap B', 'Repo Kabı'})
        self.assertEqual(self.projects()['Kitap A']['properties']['group'], 'Sesli Kitaplar')
        # A second scan neither duplicates projects nor adds record revisions.
        revisions = self.store.db.execute('select count(*) from note_revisions').fetchone()[0]
        self.assertEqual(projects_scan.scan()['created'], 0)
        self.assertEqual(self.store.db.execute('select count(*) from note_revisions').fetchone()[0], revisions)

    def test_existing_project_is_linked_not_duplicated_and_activity_tracked(self):
        self.store.put_note({'id': 'WS-PROJECT-x', 'title': 'Oyun', 'body': '', 'project': 'Oyun', 'entity_type': 'project',
                             'properties': {'purpose': 'Bir oyun', 'state': 'active'}}, actor='system')
        path = self.folder('Oyun', files=('project.godot',))
        os.utime(path / 'project.godot', (time.time(), time.time()))
        projects_scan.scan()
        projects = self.projects()
        self.assertEqual(list(projects), ['Oyun'])
        self.assertEqual(projects['Oyun']['properties']['folder'], str(path))
        row = self.store.db.execute('select last_activity,files from project_folders').fetchone()
        self.assertTrue(row['last_activity'])
        self.assertEqual(row['files'], 1)

    def test_steward_fills_and_later_refreshes_only_its_own_fields(self):
        self.folder('Oyun', files=('project.godot', 'README.md'))
        projects_scan.scan()
        first = {'purpose': 'Platform oyunu.', 'next_step': 'Ses ekle.', 'state': 'active'}
        with patch.object(claude_client, 'ask_json', return_value=(first, 0.0)):
            self.assertEqual(steward.project_job(), 1)
        card = self.projects()['Oyun']['properties']
        self.assertEqual((card['purpose'], card['next_step'], card['state']), ('Platform oyunu.', 'Ses ekle.', 'active'))
        # The user rewrites the purpose; new activity arrives.
        note = self.store.note(self.projects()['Oyun']['id'])
        self.store.put_note({'id': note['id'], 'properties': {**note['properties'], 'purpose': 'Benim tanımım.'}}, expected=note['revision'], actor='user')
        future = (self.workspace / 'Oyun' / 'yeni.gd')
        future.write_text('x', encoding='utf-8')
        os.utime(future, (time.time() + 3600, time.time() + 3600))
        projects_scan.scan()
        second = {'purpose': 'Başka amaç.', 'next_step': 'Menüyü bitir.', 'state': 'active'}
        with patch.object(claude_client, 'ask_json', return_value=(second, 0.0)):
            steward.project_job()
        card = self.projects()['Oyun']['properties']
        self.assertEqual(card['purpose'], 'Benim tanımım.')
        self.assertEqual(card['next_step'], 'Menüyü bitir.')


if __name__ == '__main__':
    unittest.main()
