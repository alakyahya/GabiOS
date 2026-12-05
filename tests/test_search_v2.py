import json,sqlite3,tempfile,unittest,zlib
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from backend.core import Store
from backend.sources import ROOTS,conversation,turn
from backend import search_v2

class SearchTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.base=Path(self.tmp.name);self.store=Store(self.base/'db',self.base/'vault')
  self.catalog=sqlite3.connect(self.store.base/'file-catalog.sqlite')
  self.catalog.executescript('CREATE TABLE files(path TEXT PRIMARY KEY,root TEXT,size INTEGER,modified REAL,extension TEXT,status TEXT,detail TEXT,version TEXT);CREATE TABLE chunks(path TEXT,chunk INTEGER,text BLOB,PRIMARY KEY(path,chunk));')
  search_v2.setup(self.store,start_worker=False)
  app=FastAPI();app.include_router(search_v2.router);self.client=TestClient(app)
 def tearDown(self):self.client.close();self.catalog.close();self.store.close();self.tmp.cleanup()
 def file(self,name,text='',status='text_indexed',version='v1',root=ROOTS[0],path=None):
  path=path or root+'\\notlar\\'+name
  self.catalog.execute('INSERT OR REPLACE INTO files VALUES(?,?,?,?,?,?,?,?)',(path,root,len(text.encode()),1790708400,Path(name).suffix,status,'Tür ve metadata kaydı; metin okunmadı.' if status=='asset_metadata' else 'Türkçe metin parçası',version))
  self.catalog.execute('DELETE FROM chunks WHERE path=?',(path,))
  if text:self.catalog.execute('INSERT INTO chunks VALUES(?,?,?)',(path,0,zlib.compress(text.encode())))
  self.catalog.commit();return path
 def find(self,q,**kwargs):
  response=self.client.get('/api/v2/search',params={'q':q,**kwargs});self.assertEqual(response.status_code,200,response.text);return response.json()
 def test_original_turkish_snippet_and_contentless_tokens_without_original_open(self):
  path=self.file('taslak.md','başlangıç '+('uzun içerik '*300)+'Hafıza kaynaklarını koru. ŞİMDİ Türkçe açıklama ve ışık. '+('son '*100))
  with patch('builtins.open',side_effect=AssertionError('Original source must not open')):
   search_v2.index_files();results=self.find('hafıza kaynakları',kind='file')
  self.assertTrue(search_v2.STATE['ready']);self.assertEqual(search_v2.STATE['indexed_files'],1)
  item=results['items'][0];self.assertEqual(item['path'],path);self.assertIn('Hafıza kaynaklarını',item['preview']);self.assertIn('ŞİMDİ Türkçe',item['preview'])
  with closing(sqlite3.connect(search_v2.DB)) as db:
   self.assertIsNone(db.execute('SELECT text FROM file_text').fetchone()[0])
   plan=' '.join(str(r) for r in db.execute('EXPLAIN QUERY PLAN SELECT fts_rowid FROM file_rows WHERE path=?',(path,)))
   self.assertIn('INDEX',plan)
 def test_incremental_update_removes_old_tokens_and_protected_body(self):
  path=self.file('değişen.md','ilkbenzersiz kelime')
  search_v2.index_files();self.assertEqual(len(self.find('ilkbenzersiz',kind='file')['items']),1)
  self.file('değişen.md','sonbenzersiz içerik',version='v2');search_v2.index_files()
  self.assertEqual(self.find('ilkbenzersiz',kind='file')['items'],[]);self.assertEqual(len(self.find('sonbenzersiz',kind='file')['items']),1)
  self.file('değişen.md','',status='protected_metadata',version='v3');search_v2.index_files()
  self.assertEqual(self.find('sonbenzersiz',kind='file')['items'],[])
  self.assertEqual(search_v2.STATE['indexed_files'],0)
  protected=self.find('değişen',kind='file')['items'][0];self.assertTrue(protected['metadata_only']);self.assertEqual(protected['file_status'],'protected_metadata')
 def test_scope_rejection_and_metadata_only_media_no_body_claim(self):
  self.file('şarkı gökyüzü.png',status='asset_metadata')
  self.file('kural.md','dışarıbenzersiz',root='C:\\Windows',path='C:\\Windows\\kural.md')
  search_v2.index_files();self.assertFalse(search_v2.STATE['ready']);self.assertEqual(search_v2.STATE['scope_rejected'],1)
  self.assertEqual(self.find('dışarıbenzersiz',kind='file')['items'],[])
  media=self.find('gökyüzü',kind='file')['items'][0];self.assertEqual(media['title'],'şarkı gökyüzü.png');self.assertTrue(media['metadata_only'])
 def test_scoped_typed_results_task_status_and_candidates_distinct_from_context(self):
  for title,kind,props in [('GabiOS kural görevi','task',{'status':'blocked'}),('GabiOS kural kişisi','person',{'aliases':['Deniz']}),('GabiOS kural projesi','project',{'state':'active'}),('GabiOS kural günlüğü','journal',{'day':'2026-09-29'})]:
   self.store.put_note({'title':title,'body':'Türkçe kaynak açıklaması','project':'GabiOS','entity_type':kind,'properties':props,'status':'Taslak'})
  candidate=self.store.put_note({'title':'GabiOS kural adayı','body':'Henüz doğrulanmamış kaynak','project':'GabiOS','status':'İncelemede'})
  self.store.put_note({'title':'GabiOS kural başka proje','body':'diğer kapsam','project':'Başka','status':'Taslak'})
  tasks=self.find('kurallarım GabiOS',kind='task',project='GabiOS',status='blocked')['items'];self.assertEqual(len(tasks),1);self.assertEqual(tasks[0]['status'],'blocked')
  for kind in ('person','project','journal'):
   self.assertEqual(len(self.find('GabiOS kural',kind=kind,project='GabiOS')['items']),1)
  records=self.find('GabiOS kural',kind='record',status='İncelemede')['items'];self.assertEqual(records[0]['id'],candidate['id'])
  context=self.store.context('GabiOS kural','GabiOS',1800,'Test');self.assertFalse(any(n['id']==candidate['id'] for n in context['notes']))
 def test_session_search_returns_current_snapshot_once(self):
  first=conversation('Codex','same',[turn('user','Özgün hafıza kaynaklarını her zaman koru.')],'one.jsonl',title='Kaynak koruma');first['project']='GabiOS'
  self.store.capture(first)
  second={**first,'source_path':'two.jsonl','turns':first['turns']+[turn('assistant','Tamam, kaynaklar korunuyor.')]};self.store.capture(second)
  result=self.find('özgün hafıza',kind='conversation',agent='Codex',project='GabiOS')
  # One current snapshot per session: the hit appears once and points at the retained copy.
  self.assertEqual(len(result['items']),1);self.assertEqual(result['items'][0]['matching_snapshots'],1);self.assertEqual(len(result['items'][0]['references']),1)
  self.assertEqual(self.store.db.execute('SELECT count(*) FROM conversations').fetchone()[0],1)
  self.assertTrue(result['bounded']);self.assertEqual(result['total_meaning'],'matches_in_bounded_search_sample')
 def test_query_safety_dates_prefix_normalization_and_truthful_index_failure(self):
  self.assertEqual(search_v2.normalized('ŞİMDİ IŞIK çığ'),'simdi isik cig')
  self.assertEqual(search_v2.terms('şu kurallarımızı göster kanka'),['kural'])
  self.assertEqual(self.find('" OR 1=1; DROP TABLE notes;')['items'],[])
  self.assertEqual(self.client.get('/api/v2/search',params={'q':'x'*401}).status_code,422)
  self.assertEqual(self.client.get('/api/v2/search',params={'q':'kural','after':'2026-02-30'}).status_code,422)
  self.assertEqual(self.client.get('/api/v2/search',params={'q':'kural','kind':'unknown'}).status_code,422)
  self.file('eksik.md','');search_v2.index_files();self.assertFalse(search_v2.STATE['ready']);self.assertEqual(search_v2.STATE['errors'],1);self.assertEqual(search_v2.STATE['indexed_files'],0)

if __name__=='__main__':unittest.main()
