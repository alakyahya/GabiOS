"""Protocol verification uses isolated storage and the real proposal guard without importing server globals."""
import ast,json,math,tempfile,unittest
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
  ns={'__package__':'backend','store':self.s,'Request':Request,'Body':Body,'HTTPException':HTTPException,'JSONResponse':JSONResponse,'digest':digest,'compact':compact,'source_origin':lambda c,t:source_origin(c,t,metadata={})}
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
 def test_close_reuses_real_guard_for_human_generated_unknown_and_invented_sources(self):
  human=self.evidence();generated=self.evidence('agent_task');unknown=self.evidence('unknown');self.open()
  result=self.close([self.proposal(human),self.proposal(generated,title='Üretilmiş görev'),self.proposal(unknown,title='Kaynağı belirsiz'),self.proposal({**human,'quote':'Kaynakta bulunmayan uydurma alıntı'})]).json()
  self.assertEqual([r['status'] for r in result['proposals']],['saved','rejected','rejected','rejected'])
  saved=self.s.note(result['proposals'][0]['record']['id']);self.assertEqual(saved['status'],'Geçerli');self.assertEqual(saved['sources'][0]['source_origin']['kind'],'human')
  self.assertEqual(result['session']['proposals_saved'],1);self.assertEqual(result['session']['proposals_rejected'],3)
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

if __name__=='__main__':unittest.main()
