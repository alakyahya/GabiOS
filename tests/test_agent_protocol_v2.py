"""Protocol verification uses isolated storage and the real proposal guard without importing server globals."""
import ast,json,math,re,tempfile,unittest
from pathlib import Path
from fastapi import FastAPI,HTTPException,Request,Body
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from backend.core import Store
from backend.sources import conversation,turn,digest,compact,source_origin
from backend.agent_protocol_v2 import setup,router

class AgentProtocolTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();base=Path(self.tmp.name);self.s=Store(base/'db',base/'vault')
  # Compile only this route function, never server.py's global Store()/worker/runtime.
  tree=ast.parse((Path(__file__).resolve().parents[1]/'backend/server.py').read_text(encoding='utf-8'))
  fn=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='propose');fn.decorator_list=[]
  ns={'__package__':'backend','re':re,'store':self.s,'Request':Request,'Body':Body,'HTTPException':HTTPException,'JSONResponse':JSONResponse,'digest':digest,'compact':compact,'source_origin':lambda c,t:source_origin(c,t,metadata={})}
  exec(compile(ast.Module(body=[fn],type_ignores=[]),'isolated-propose-guard','exec'),ns)
  self.propose=ns['propose']
  def callback(data):return self.propose(data.copy())
  setup(self.s,callback);app=FastAPI();app.include_router(router);self.api=TestClient(app)
 def tearDown(self):self.api.close();self.s.close();self.tmp.cleanup()
 def open(self,sid='session-1',**props):return self.api.post('/api/v2/agent-sessions/open',json={'agent':'Codex','session_id':sid,'project':'GabiOS','query':'GabiOS','budget':1800,**props})
 def evidence(self,kind='human',text='Kaynaklar bu projede korunacak.',role='user'):
  t=turn(role,text);t['source_origin']={'kind':kind,'thread_source':'user' if kind=='human' else 'subagent' if kind=='agent_task' else ''}
  c=conversation('Codex','source-'+kind,[t],str(Path(self.tmp.name)/(kind+'.jsonl')),title='GabiOS kaynak');self.s.capture(c)
  sha=self.s.db.execute('select hash from conversations where session_id=?',(c['id'],)).fetchone()[0]
  return {'conversation':sha,'turn':0,'quote':text}
 def proposal(self,evidence,**props):return {'title':'GabiOS açık karar','body':'Özgün kaynaklar korunur.','kind':'Karar','certainty':'explicit_user_decision','evidence':evidence,**props}
 def close(self,proposals,**props):return self.api.post('/api/v2/agent-sessions/close',json={'agent':'Codex','session_id':'session-1','proposals':proposals,**props})
 def test_handoff_is_bounded_and_actual_ids_traced(self):
  n=self.s.put_note({'title':'GabiOS çalışma kuralı','body':'Kaynakları koru.','project':'GabiOS','status':'Geçerli'})
  response=self.open();self.assertEqual(response.status_code,200);value=response.json();self.assertLessEqual(math.ceil(len(compact(value))/2),1800);self.assertLessEqual(value['estimated_tokens'],1800)
  activity=self.api.get('/api/v2/agent-activity').json();agent=next(x for x in activity['agents'] if x['agent']=='Codex');self.assertEqual(agent['context_reads'],1);self.assertEqual(agent['open_sessions'],1)
  self.assertEqual(activity['sessions'][0]['note_ids'],[x['id'] for x in value['context']['notes']]);self.assertIn(n['id'],activity['sessions'][0]['note_ids'])
 def test_handoff_tells_the_general_rules_and_stays_in_its_budget_with_the_longest_names(self):
  self.s.put_note({'title':'Kullanıcıyla her zaman Türkçe konuş','body':'Yanıtlar Türkçe yazılır.','project':'Genel','kind':'Kural','status':'Geçerli'})
  self.assertEqual(self.open().json()['context']['general_rules'],['Kullanıcıyla her zaman Türkçe konuş'])
  for n in range(40):self.s.put_note({'title':f'{n}. uzun başlıklı genel kural','body':'Açıklama.','project':'Genel','kind':'Tercih','status':'Geçerli'})
  for budget in (600,900,1800):
   for query in ('kapak','uzun soru '*80):
    value=self.open('s'*200,agent='a'*120,project='p'*120,query=query,budget=budget).json()
    self.assertLessEqual(math.ceil(len(compact(value))/2),budget);self.assertLessEqual(value['estimated_tokens'],budget)
    if budget==1800 or query=='kapak':self.assertEqual(value['context']['general_rules'][0],'Kullanıcıyla her zaman Türkçe konuş')
 def test_close_reuses_real_guard_for_human_generated_unknown_and_invented_sources(self):
  human=self.evidence();generated=self.evidence('agent_task');unknown=self.evidence('unknown');self.open()
  result=self.close([self.proposal(human),self.proposal(generated,title='Üretilmiş görev'),self.proposal(unknown,title='Kaynağı belirsiz'),self.proposal({**human,'quote':'Kaynakta bulunmayan uydurma alıntı'})]).json()
  self.assertEqual([r['status'] for r in result['proposals']],['saved','rejected','rejected','rejected'])
  saved=self.s.note(result['proposals'][0]['record']['id']);self.assertEqual(saved['status'],'Geçerli');self.assertEqual(saved['sources'][0]['source_origin']['kind'],'human')
  self.assertEqual(result['session']['proposals_saved'],1);self.assertEqual(result['session']['proposals_rejected'],3)
 def test_an_order_of_another_session_is_no_decision_of_the_person(self):
  text='Kapaklar bundan sonra dikey çekilecek.'
  def said(message):
   id=digest(message)[:12];self.s.capture(conversation('Claude',id,[{**turn('user',message),'source_origin':{'kind':'user_role','thread_source':'sdk'}}],id+'.jsonl'))
   return {'conversation':self.s.db.execute('select hash from conversations where session_id=?',(id,)).fetchone()[0],'turn':0,'quote':text}
  goal='<codex_internal_context source="goal">\nContinue working toward the active thread goal.\n\n<objective>\n'+text+'\n</objective>\n</codex_internal_context>'
  for title,mine in (('Kişinin iletisi',said(text)),('Kişinin hedefi',{**self.evidence(text=goal),'quote':text})):self.assertEqual(self.propose(self.proposal(mine,project='GabiOS',title=title))['status'],'Geçerli')
  for n,order in enumerate(('Background (from the session that started this one):\n'+text,'Task (from the session that started this one):\n'+text,'<cross-session-message from="local_1">'+text+'</cross-session-message>')):
   evidence=said(order);title=f'Oturum talimatı {n}'
   with self.assertRaises(HTTPException):self.propose(self.proposal(evidence,project='GabiOS',title=title))
   asked=self.propose(self.proposal(evidence,project='GabiOS',title=title,certainty='candidate'));self.assertEqual((asked['status'],asked['sources'][0]['source_origin']['kind']),('İncelemede','agent_task'))
 def test_unknown_candidate_is_review_and_freeform_summary_not_memory(self):
  evidence=self.evidence('unknown');self.open();secret_summary='TOOL_DUMP_SHOULD_NEVER_BECOME_MEMORY'
  response=self.close([self.proposal(evidence,certainty='candidate')],summary=secret_summary).json();self.assertFalse(response['summary_persisted']);record=self.s.note(response['proposals'][0]['record']['id']);self.assertEqual(record['status'],'İncelemede')
  dump=''.join(line for line in self.s.db.iterdump());self.assertNotIn(secret_summary,dump)
  retry=self.close([]);self.assertEqual(retry.status_code,200);self.assertTrue(retry.json()['already_closed']);self.assertEqual(self.close([self.proposal(evidence)]).status_code,409)
 def test_unconfigured_validator_reports_not_saved(self):
  setup(self.s,None);self.open();response=self.close([self.proposal({'conversation':'missing','turn':0,'quote':'Bu kaynak gerçek değil.'})]).json();self.assertEqual(response['proposals'][0]['status'],'not_saved');self.assertFalse(self.s.all_notes())
 def test_missing_open_and_invalid_payloads_do_not_create_traces(self):
  self.assertEqual(self.close([]).status_code,404);self.assertEqual(self.open(agent='',budget=True).status_code,422)
  self.assertEqual(self.api.get('/api/v2/agent-activity').json()['sessions'],[])
 def test_reopen_advances_observable_handoff_without_fake_source_activity(self):
  self.open();self.close([]);self.open();row=self.api.get('/api/v2/agent-activity').json()['sessions'][0];self.assertEqual(row['open_count'],2);self.assertEqual(row['close_count'],1)
  agent=next(x for x in self.api.get('/api/v2/agent-activity').json()['agents'] if x['agent']=='Codex');self.assertEqual(agent['source_conversations'],0);self.assertEqual(agent['context_reads'],2)
 def test_an_agent_has_one_row_however_it_writes_its_name(self):
  for name in ('Codex /root','codex','Helper','helper'):self.s.context('GabiOS','GabiOS',300,name)
  agents=self.api.get('/api/v2/agent-activity').json()['agents']
  self.assertEqual({a['agent']:(a['context_reads'],a['aliases']) for a in agents},{'Codex':(2,['Codex /root','codex']),'Helper':(2,['helper'])})

if __name__=='__main__':unittest.main()
