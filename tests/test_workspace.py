import sqlite3
import json
import threading
import unittest
from types import SimpleNamespace
from backend import workspace


class MixedProviderDates(unittest.TestCase):
 def test_real_provider_date_formats_sort_before_pagination(self):
  db=sqlite3.connect(':memory:');db.row_factory=sqlite3.Row
  db.execute('create table conversations(hash TEXT PRIMARY KEY,agent TEXT,session_id TEXT,title TEXT,cwd TEXT,created TEXT,project TEXT,messages TEXT,turn_count INTEGER DEFAULT 1,updated TEXT,complete INTEGER DEFAULT 1)')
  db.execute('create table captures(id TEXT PRIMARY KEY,path TEXT,selector TEXT,hash TEXT,duplicate_of TEXT,proof TEXT,updated TEXT)')
  rows=[('old','Codex','a','old','','2026-09-29T10:00:00Z','GabiOS'),
        ('new','Hermes','b','new','','1790766000','GabiOS'),
        ('middle','Ollama','c','middle','','1790762400000','GabiOS'),
        ('unknown','Gemini','d','unknown','','','GabiOS')]
  db.executemany('insert into conversations(hash,agent,session_id,title,cwd,created,project,messages) values(?,?,?,?,?,?,?,?)',[(*row,json.dumps([{'role':'user','text':'Fixture only','time':row[5]}])) for row in rows])
  fixture=SimpleNamespace(db=db,lock=threading.RLock())
  # In-memory fixture: no daemon thread, service import or live store mutation.
  workspace.setup(fixture,start_index=False)
  workspace.index_metadata(fixture,once=True)
  page=workspace.conversation_list(offset=0,limit=2)
  self.assertEqual([r['hash'] for r in page['items']],['new','middle'])
  self.assertEqual(page['total'],4)
  self.assertTrue(all(r['turn_count']==1 for r in page['items']))
  self.assertEqual(workspace.conversation_list(offset=2,limit=2)['items'][-1]['hash'],'unknown')
  db.close()


if __name__=='__main__':unittest.main()
