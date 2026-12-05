import json,math,tempfile,unittest
from unittest.mock import patch
from pathlib import Path
from fastapi import FastAPI
from fastapi.testclient import TestClient
from backend.core import Store,Conflict
from backend.memory_v2 import setup,router

class MemoryLifecycleTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();base=Path(self.tmp.name);self.s=Store(base/'db',base/'vault');setup(self.s)
  app=FastAPI();app.include_router(router);self.api=TestClient(app)
 def tearDown(self):self.api.close();self.s.close();self.tmp.cleanup()
 def note(self,**props):return self.s.put_note({'title':'GabiOS karar','body':'Kaynakları ve özgün kayıtları koru.','project':'GabiOS','status':'Geçerli',**props})
 def test_lean_export_and_external_edit_preserve_all_evidence(self):
  evidence=[{'conversation':'source-'+str(i),'turn':i,'quote':'kaynak alıntısı '*1000,'role':'user'} for i in range(75)]
  n=self.note(sources=evidence,history=[{'text':'özgün geçmiş','time':'2026-01-01'}]);path=self.s.vault/'Projeler'/'GabiOS.md'
  self.assertLess(path.stat().st_size,6000)
  self.assertNotIn('kaynak alıntısı',path.read_text(encoding='utf-8'))
  summary=self.s.summary_notes()[0];self.assertEqual(summary['sources_total'],75);self.assertEqual(len(summary['sources']),2);self.assertNotIn('quote',summary['sources'][0])
  path.write_text(path.read_text(encoding='utf-8').replace('Kaynakları ve özgün kayıtları koru.','Obsidian güncel içeriği'),encoding='utf-8');self.s.import_vault()
  current=self.s.note(n['id']);self.assertEqual(current['body'],'Obsidian güncel içeriği');self.assertEqual(current['sources'],evidence);self.assertEqual(len(current['history']),2)
  restored=self.api.post('/api/v2/memory/'+n['id']+'/restore',json={'revision':1,'expectedRevision':current['revision']});self.assertEqual(restored.status_code,200)
  self.assertEqual(self.s.note(n['id'])['sources'],evidence);self.assertEqual(self.s.note(n['id'])['body'],n['body'])
 def test_restore_creates_revision_and_rejects_stale_writes(self):
  n=self.note(sources=[{'path':'first-source'}]);changed=self.s.put_note({'id':n['id'],'body':'Değişmiş içerik','sources':[{'path':'first-source'},{'path':'second-source'}]},expected=1)
  detail=self.api.get('/api/v2/memory/'+n['id']+'/revisions/1').json();self.assertTrue(any(x['field']=='body' for x in detail['diff']))
  stale=self.api.post('/api/v2/memory/'+n['id']+'/restore',json={'revision':1,'expectedRevision':1});self.assertEqual(stale.status_code,409);self.assertEqual(self.s.note(n['id'])['body'],'Değişmiş içerik')
  response=self.api.post('/api/v2/memory/'+n['id']+'/restore',json={'revision':1,'expectedRevision':changed['revision']});self.assertEqual(response.status_code,200)
  restored=self.s.note(n['id']);self.assertEqual(restored['revision'],3);self.assertEqual(len(restored['sources']),2)
  self.assertEqual([r['revision'] for r in self.api.get('/api/v2/memory/'+n['id']+'/revisions').json()['revisions']],[3,2,1])
 def test_context_excludes_expired_scheduled_review_superseded_and_foreign_tasks(self):
  valid=self.note(kind='Kural');expired=self.note(title='GabiOS eski karar',valid_until='2020-01-01');future=self.note(title='GabiOS gelecek',valid_from='2099-01-01');review=self.note(title='GabiOS yorum',status='İncelemede');superseded=self.note(title='GabiOS değişti',superseded_by=valid['id'])
  project=self.note(title='GabiOS',status='Taslak',entity_type='project',properties={'purpose':'Ortak çalışma alanı','state':'active','next_step':'Takvimi doğrula'})
  task=self.note(title='Takvim QA',entity_type='task',status='Taslak',properties={'project_id':project['id'],'status':'doing'})
  foreign=self.note(title='Başka görev',project='Başka proje',status='Taslak',entity_type='task',properties={'status':'blocked'})
  context=self.s.context('GabiOS','GabiOS',1800,'test');ids={x['id'] for x in context['notes']};self.assertIn(valid['id'],ids)
  self.assertFalse(ids&{expired['id'],future['id'],review['id'],superseded['id'],project['id'],task['id'],foreign['id']})
  self.assertEqual({x['id'] for x in context['working_context']},{project['id'],task['id']});self.assertTrue(context['notes'][0]['matchReasons'])
  self.assertLessEqual(math.ceil(len(json.dumps(context,ensure_ascii=False,separators=(',',':')))/2),1800)
  extreme=self.s.context('GabiOS '*1000,'GabiOS'*1000,200,'test');self.assertLessEqual(extreme['estimated_tokens'],200)
 def test_supersede_requires_current_approved_replacement_and_keeps_sources(self):
  old=self.note(sources=[{'path':'original'}]);draft=self.note(title='GabiOS taslak',status='İncelemede')
  response=self.api.post('/api/v2/memory/'+old['id']+'/supersede',json={'replacementId':draft['id'],'expectedRevision':1});self.assertEqual(response.status_code,422)
  new=self.note(title='GabiOS yeni karar');response=self.api.post('/api/v2/memory/'+old['id']+'/supersede',json={'replacementId':new['id'],'expectedRevision':1});self.assertEqual(response.status_code,200)
  current=self.s.note(old['id']);self.assertEqual(current['sources'],[{'path':'original'}]);self.assertEqual(current['superseded_by'],new['id']);self.assertTrue(current['valid_until'])
  edge=response.json()['relationship'];self.assertEqual(edge['from_id'],new['id']);self.assertEqual(edge['to_id'],old['id'])
  self.assertNotIn(old['id'],{x['id'] for x in self.s.context('GabiOS','GabiOS')['notes']})
 def test_relationships_validate_endpoints_and_health_reports_without_auto_approval(self):
  one=self.note();two=self.note(status='İncelemede');response=self.api.post('/api/v2/relationships',json={'fromId':one['id'],'toId':two['id'],'type':'contradicts','explanation':'İnsan incelemesi gerekli'});self.assertEqual(response.status_code,200)
  invalid=self.api.post('/api/v2/relationships',json={'fromId':one['id'],'toId':'invented','type':'supports'});self.assertEqual(invalid.status_code,404)
  self.assertEqual(self.s.note(two['id'])['status'],'İncelemede');health=self.api.get('/api/v2/memory-health').json();self.assertEqual(health['counts']['review'],1);self.assertEqual(len(health['contradictions']),1)
 def test_unavailable_old_revision_is_not_fabricated(self):
  n=self.note();self.s.db.execute('delete from note_revisions where note_id=?',(n['id'],));self.s.db.commit()
  self.assertEqual(self.api.get('/api/v2/memory/'+n['id']+'/revisions/0').status_code,404)
  self.assertEqual(len(self.api.get('/api/v2/memory/'+n['id']+'/revisions').json()['revisions']),1)
 def test_atomic_retry_recovers_transient_windows_read_lock(self):
  import os
  path=self.s.vault/'atomic-retry.md';path.write_text('original',encoding='utf-8');real_replace=os.replace;calls=[]
  def replace(source,target):
   calls.append((source,target))
   if len(calls)<3:raise PermissionError('Windows sharing violation')
   return real_replace(source,target)
  with patch('backend.core.os.replace',side_effect=replace),patch('backend.core.time.sleep') as sleep:
   self.s._atomic(path,'successful replacement');self.assertEqual(sleep.call_count,2)
  self.assertEqual(len(calls),3);self.assertEqual(path.read_text(encoding='utf-8'),'successful replacement');self.assertEqual(list(self.s.vault.glob('*.tmp')),[])
 def test_atomic_retry_protects_edit_that_happens_during_lock(self):
  path=self.s.vault/'concurrent-retry.md';path.write_text('original',encoding='utf-8')
  def replace(source,target):
   path.write_text('external Obsidian change',encoding='utf-8');raise PermissionError('Windows sharing violation')
  with patch('backend.core.os.replace',side_effect=replace) as rename,patch('backend.core.time.sleep'):
   with self.assertRaises(Conflict):self.s._atomic(path,'stale replacement')
   self.assertEqual(rename.call_count,1)
  self.assertEqual(path.read_text(encoding='utf-8'),'external Obsidian change');self.assertEqual(list(self.s.vault.glob('*.tmp')),[])
 def test_persistent_atomic_failure_rolls_back_full_note_and_removes_temp(self):
  original=self.note(sources=[{'path':'full-original-evidence','quote':'Original source must survive.'}],status='İncelemede');path=self.s.vault/'İnceleme'/'GabiOS.md';original_md=path.read_text(encoding='utf-8')
  with patch('backend.core.os.replace',side_effect=PermissionError('persistent Windows lock')) as rename,patch('backend.core.time.sleep'):
   with self.assertRaises(Conflict):self.s.put_note({'id':original['id'],'body':'Unsaved content'},expected=original['revision'])
   self.assertEqual(rename.call_count,5)
  current=self.s.note(original['id']);self.assertEqual(current['body'],original['body']);self.assertEqual(current['status'],original['status']);self.assertEqual(current['sources'],original['sources']);self.assertEqual(current['revision'],original['revision']);self.assertEqual(path.read_text(encoding='utf-8'),original_md)
  self.assertEqual(list(self.s.vault.rglob('*.tmp')),[]);self.assertEqual(self.s.db.execute('select count(*) from note_revisions where note_id=?',(original['id'],)).fetchone()[0],1)

if __name__=='__main__':unittest.main()
