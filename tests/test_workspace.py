"""The conversation list on a real, empty store."""
import json
import tempfile
import unittest
from pathlib import Path

from backend import workspace
from backend.core import Store


class MixedProviderDates(unittest.TestCase):
    def test_real_provider_date_formats_sort_before_pagination(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder) / 'data', Path(folder) / 'vault')
            for sha, agent, session, created in (('old', 'Codex', 'a', '2026-09-29T10:00:00Z'), ('new', 'Hermes', 'b', '1790766000'),
                                                 ('middle', 'Ollama', 'c', '1790762400000'), ('unknown', 'Gemini', 'd', '')):
                store.db.execute('INSERT INTO conversations(hash,agent,session_id,title,cwd,created,project,messages,turn_count,last_at) VALUES(?,?,?,?,?,?,?,?,1,?)',
                                 (sha, agent, session, sha, '', created, 'GabiOS', json.dumps([{'role': 'user', 'text': 'Fixture only', 'time': created}]), created))
            store.db.commit()
            workspace.setup(store)
            page = workspace.conversation_list(offset=0, limit=2)
            self.assertEqual([r['hash'] for r in page['items']], ['new', 'middle'])
            self.assertEqual(page['total'], 4)
            self.assertTrue(all(r['turn_count'] == 1 for r in page['items']))
            self.assertEqual(page['items'][0]['last_at'], '2026-09-30T11:00:00+00:00')
            self.assertEqual(workspace.conversation_list(offset=2, limit=2)['items'][-1]['hash'], 'unknown')
            self.assertEqual([r['hash'] for r in workspace.conversation_list(query='midd')['items']], ['middle'])
            # The agents are counted within what was searched; the chosen one stays in the row even with nothing found.
            self.assertEqual(workspace.conversation_list(query='midd', agent='Codex')['agents'], [{'agent': 'Ollama', 'count': 1}, {'agent': 'Codex', 'count': 0}])
            self.assertEqual(len(workspace.conversation_list(agent='Codex')['agents']), 4)
            store.close()


if __name__ == '__main__':
    unittest.main()
