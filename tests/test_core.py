import unittest,tempfile,json
from pathlib import Path
from backend.core import Store,Conflict
from backend.sources import automatic,conversation,turn,read_export_md,read_codex_jsonl
class MemoryTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();base=Path(self.temp.name);self.s=Store(base/'db',base/'vault')
 def tearDown(self):self.s.close();self.temp.cleanup()
 def test_one_row_per_session_and_old_snapshots_resolve(self):
  a=conversation('Codex','same',[turn('user','aynı kullanıcı metni'),turn('assistant','aynı yanıt')],'first.jsonl')
  self.assertEqual(self.s.capture(a),'captured');first=self.s.db.execute("select hash from conversations where session_id='same'").fetchone()[0]
  b={**a,'source_path':'copy.jsonl'};self.assertEqual(self.s.capture(b),'duplicate')
  self.assertEqual(self.s.capture(a),'unchanged')
  # A continuation replaces the session row; the earlier hash resolves to the current snapshot.
  changed={**a,'source_path':'continuation.jsonl','turns':a['turns']+[turn('user','yeni karar')]};self.assertEqual(self.s.capture(changed),'updated')
  rows=self.s.db.execute("select hash,turn_count from conversations where session_id='same'").fetchall();self.assertEqual(len(rows),1);self.assertEqual(rows[0]['turn_count'],3)
  self.assertEqual(self.s.conversation(first)['hash'],rows[0]['hash']);self.assertEqual(len(self.s.conversation(first)['turns']),3)
  # A shorter copy from another source never replaces the fuller one.
  self.assertEqual(self.s.capture(b),'superseded');self.assertEqual(self.s.db.execute("select turn_count from conversations where session_id='same'").fetchone()[0],3)
  other_id={**a,'id':'different','source_path':'other.jsonl'};self.assertEqual(self.s.capture(other_id),'captured')
  image=conversation('Codex','image-only',[turn('user','',attachments=['first-image'])],'image.jsonl');self.assertEqual(self.s.capture(image),'captured')
  changed_image={**image,'turns':[turn('user','',attachments=['second-image'])]};self.assertEqual(self.s.capture(changed_image),'updated')
  self.assertEqual(self.s.db.execute('select count(*) from conversations').fetchone()[0],3)
  self.assertEqual(self.s.db.execute('select count(distinct hash) from history_blocks').fetchone()[0],3)
 def test_growing_partial_source_does_not_create_snapshots_per_scan(self):
  p=Path(self.temp.name)/'partial.jsonl';events=[{'type':'session_meta','payload':{'id':'partial'}},{'type':'event_msg','payload':{'type':'user_message','message':'görünen metin'}}]
  p.write_text('\n'.join(json.dumps(e) for e in events)+'\n{incomplete',encoding='utf-8')
  partial=read_codex_jsonl(p)[0];self.assertFalse(partial['complete'])
  self.assertEqual(self.s.capture(partial),'captured')
  # Invisible byte changes in the same partial file do not change the visible content.
  p.write_text('\n'.join(json.dumps(e) for e in events)+'\n{incomplete-but-longer',encoding='utf-8')
  self.assertEqual(self.s.capture(read_codex_jsonl(p)[0]),'unchanged')
  full={**partial,'source_path':'full.jsonl','complete':True}
  self.assertEqual(self.s.capture(full),'duplicate');self.assertEqual(self.s.db.execute('select complete from conversations').fetchone()[0],1)
 def test_repeated_evidence_in_later_snapshots_is_not_duplicated(self):
  quote='Bundan sonra hafıza kayıtlarında kaynak her zaman korunmalı ve silinmemeli.'
  a=conversation('Codex','evidence',[turn('user',quote)],'a.jsonl');self.s.capture(a)
  for extra in range(3):
   a={**a,'turns':a['turns']+[turn('assistant','yanıt '+str(extra))]};self.s.capture(a)
  notes=[n for n in self.s.all_notes() if n.get('origin')=='history_candidate']
  self.assertEqual(len(notes),1);self.assertEqual(len(notes[0]['sources']),1)
 def test_observed_markdown_edit_invalidates_stale_api_revision(self):
  n=self.s.put_note({'title':'Kaynaklı karar','body':'ilk metin','project':'Test','status':'Geçerli','reviewed_by':'explicit_user_evidence'},actor='Codex')
  path=self.s.vault/'Projeler'/'Test.md';path.write_text(path.read_text(encoding='utf-8').replace('ilk metin','Obsidian değişikliği'),encoding='utf-8')
  self.s.import_vault();self.assertEqual(self.s.note(n['id'])['body'],'Obsidian değişikliği')
  import re
  meta=json.loads(re.search(r'<!-- gabios:record (.*?) -->',path.read_text(encoding='utf-8'))[1]);self.assertEqual(meta['revision'],self.s.note(n['id'])['revision'])
  with self.assertRaises(Conflict):self.s.put_note({'id':n['id'],'title':'Kaynaklı karar','body':'eski ekran metni'},expected=n['revision'])
  self.assertEqual(self.s.note(n['id'])['body'],'Obsidian değişikliği')
  current=self.s.note(n['id']);updated=self.s.put_note({'id':n['id'],'title':'Düzenlenen başlık'},expected=current['revision'])
  self.assertEqual(updated['reviewed_by'],'explicit_user_evidence')
 def test_context_budget_and_review_isolation(self):
  self.s.put_note({'title':'GabiOS kayıt akışı','body':'Geçerli kaynaklı bilgi.','project':'GabiOS','status':'Geçerli'})
  self.s.put_note({'title':'GabiOS belirsiz fikir','body':'Henüz karar değil.','project':'GabiOS','status':'İncelemede'})
  result=self.s.context('GabiOS','GabiOS',200,'Codex');self.assertLessEqual(result['estimated_tokens'],200);self.assertTrue(all(n['status']=='Geçerli' for n in result['notes']));self.assertFalse(any('belirsiz' in n['title'] for n in result['notes']))
 def test_only_what_the_person_wrote_becomes_a_record(self):
  own='Kapak yazılarında her zaman kalın yazı kullan kanka.';order='Kapak yazılarını her zaman ince yazıyla üret ve kaydet.'
  begun=' (from the session that started this one):\nProje: kapaklar.\n\n'+order;sent={'kind':'user_role','thread_source':'sdk'}
  first=[('Claude','Background'+begun,sent),('Claude','Task'+begun,sent),
   ('Claude','<cross-session-message from="local_1" name="Kapaklar">\n\n'+order+'\n\n</cross-session-message>',sent),
   ('Claude','<side-sessions-event>Notlar yukarıda.\n\n'+order+'\n\n</side-sessions-event>',sent),
   ('Claude',order,{'kind':'agent_task','thread_source':'scheduled'}),
   ('Hermes','[Continuing toward your standing goal]\n\n'+order,{'kind':'user_role','thread_source':''}),
   ('Codex','<heartbeat>\n<instructions>\n\n'+order+'\n\n</instructions>\n</heartbeat>',{'kind':'human','thread_source':'user'}),
   ('Codex',order,{'kind':'agent_task','thread_source':'subagent'}),
   ('Codex','# AGENTS.md instructions for C:\\Game\n\n<INSTRUCTIONS>\n\n'+order+'\n\n</INSTRUCTIONS>\n\n'+own,{'kind':'human','thread_source':'user'})]
  for n,(agent,text,origin) in enumerate(first):
   self.s.capture(conversation(agent,f's{n}',[{**turn('user',text),'source_origin':origin},turn('assistant','Tamam.'),turn('user',own)],f'{n}.jsonl'))
  self.assertEqual([(n['body'],len(n['sources'])) for n in self.s.all_notes()],[(own,len(first))])
  self.assertFalse(automatic(turn('user','',attachments=['yalnız bir resim'])))
 def test_the_goal_of_the_person_is_taken_out_of_the_order_that_repeats_it(self):
  own='Kapak yazılarında her zaman kalın yazı kullan kanka.';rule='Hedef bitene kadar bu kuralları her zaman aynen uygula ve asla durma.'
  for n,tag in enumerate(('objective','untrusted_objective')):
   goal=f'<codex_internal_context source="goal">\nContinue working toward the active thread goal.\n\n{rule}\n\n<{tag}>\nKapakları üret.\n\n{own}\n</{tag}>\n\n{rule}\n\n</codex_internal_context>'
   self.s.capture(conversation('Codex',f'g{n}',[turn('user','Başla'),{**turn('user',goal),'source_origin':{'kind':'human','thread_source':'user'}}],f'g{n}.jsonl'))
  self.assertEqual([(n['body'],[(s['turn'],s['quote']) for s in n['sources']]) for n in self.s.all_notes()],[(own,[(1,own)]*2)])
 def test_declared_ollama_project_survives_reclassification(self):
  c=conversation('Ollama','scoped',[turn('user','Ya Sonra bilgilerini GabiOS hafızasıyla karıştırma; bu kuralı her zaman koru.')],'ollama.json',title='Ya Sonra başvurusu');c['project']='GabiOS'
  self.s.capture(c);self.assertTrue(self.s.all_notes());self.s.reclassify_candidates()
  self.assertTrue(all(n['project']=='GabiOS' for n in self.s.all_notes()))
 def test_character_export_can_be_recovered_exactly(self):
  original='---\nid: "x"\nagent: "Codex"\ntitle: "Örnek"\n---\n\n### 👤 Kullanıcı\n\nkarar metni\n\n---\n\n### 💻 Codex\n\nyanıt metni\n\n---\n'
  p=Path(self.temp.name)/'legacy.md';p.write_text('\n'.join(original),encoding='utf-8')
  parsed=read_export_md(p);self.assertEqual(parsed[0]['turns'][0]['text'],'karar metni');self.assertEqual(parsed[0]['turns'][1]['text'],'yanıt metni')
if __name__=='__main__':unittest.main()
