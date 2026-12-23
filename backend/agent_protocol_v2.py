"""Observable agent handoffs. Traces prove a response was returned, not model compliance."""
import inspect,json,math,re
from fastapi import APIRouter,HTTPException,Body
from .core import compact,now
from .readcache import answer

router=APIRouter(prefix='/api/v2')
STORE=None
PROPOSE=None

def setup(store,propose_callback=None):
 global STORE,PROPOSE
 STORE=store;PROPOSE=propose_callback
 with store.lock:
  store.db.execute('''create table if not exists agent_sessions(
   agent text,session_id text,project text,state text,opened_at text,closed_at text,last_seen text,
   open_count integer default 0,close_count integer default 0,budget integer,returned_tokens integer,
   note_ids text,working_ids text,proposals_requested integer default 0,proposals_saved integer default 0,
   proposals_rejected integer default 0,primary key(agent,session_id))''');store.db.commit();store.watch('agent_sessions')

def identifier(data,key,maximum=200):
 value=data.get(key)
 if not isinstance(value,str) or not value.strip() or len(value)>maximum or re.search(r'[\x00-\x1f]',value):raise HTTPException(422,key+' geçerli ve boş olmayan metin olmalı')
 return value.strip()

def session_value(row):
 if not row:return None
 result=dict(row)
 for key in ('note_ids','working_ids'):result[key]=json.loads(result[key] or '[]')
 return result

def cost(value):return math.ceil(len(compact(value))/2)

@router.post('/agent-sessions/open')
def session_open(data:dict=Body(...)):
 data=dict(data);agent=identifier(data,'agent',120);sid=identifier(data,'session_id');project=STORE.project_called(identifier(data,'project',120))
 if not isinstance(data.get('query',''),str):raise HTTPException(422,'query metin olmalı')
 raw_budget=data.get('budget',1800)
 if isinstance(raw_budget,bool) or not isinstance(raw_budget,int):raise HTTPException(422,'budget tamsayı olmalı')
 budget=max(600,min(raw_budget,4000));at=now()
 with STORE.lock:
  existing=STORE.db.execute('select state from agent_sessions where agent=? and session_id=?',(agent,sid)).fetchone()
  if existing and existing['state']=='closing':raise HTTPException(409,'Oturum kapanışı sürüyor; tamamlanınca tekrar açın')
  context=STORE.context(data.get('query',''),project,max(200,budget-250),agent)
  response={'session':{'agent':agent,'session_id':sid,'project':project,'state':'open'},'context':context,'budget':budget,'estimated_tokens':0,'trace_rule':'Döndürülen bağlam izlenir; modelin kullandığını kanıtlamaz.'}
  while cost(response)>budget-10:
   if context['notes']:context['notes'].pop()
   elif context.get('working_context'):context['working_context'].pop()
   elif len(context.get('query',''))>80:context['query']=context['query'][:80]
   elif context['general_rules']:context['general_rules'].pop()
   else:break
   context['estimated_tokens']=cost(context)
  response['estimated_tokens']=cost(response)+3
  STORE.db.execute('''insert into agent_sessions(agent,session_id,project,state,opened_at,closed_at,last_seen,open_count,close_count,budget,returned_tokens,note_ids,working_ids)
   values(?,?,?,'open',?,null,?,1,0,?,?,?,?)
   on conflict(agent,session_id) do update set project=excluded.project,state='open',opened_at=excluded.opened_at,closed_at=null,last_seen=excluded.last_seen,open_count=open_count+1,budget=excluded.budget,returned_tokens=excluded.returned_tokens,note_ids=excluded.note_ids,working_ids=excluded.working_ids''',
   (agent,sid,project,at,at,budget,response['estimated_tokens'],compact([n['id'] for n in context['notes']]),compact([n['id'] for n in context.get('working_context',[])])))
  STORE.db.commit();STORE.event('agent_session_opened',{'agent':agent,'session_id':sid,'project':project,'returned_note_ids':[n['id'] for n in context['notes']],'returned_working_ids':[n['id'] for n in context.get('working_context',[])],'estimated_tokens':response['estimated_tokens']})
  return response

def bounded_result(note):
 # Successful proposals can contain thousands of provenance references; keep IDs addressable.
 result={k:note.get(k) for k in ('id','title','project','status','revision','record_result')}
 result['sources_total']=note.get('sources_total',len(note.get('sources',[])));return result

@router.post('/agent-sessions/close')
def session_close(data:dict=Body(...)):
 data=dict(data);agent=identifier(data,'agent',120);sid=identifier(data,'session_id');proposals=data.get('proposals',[])
 if not isinstance(proposals,list) or len(proposals)>12 or any(not isinstance(p,dict) for p in proposals):raise HTTPException(422,'proposals en fazla 12 kayıt nesnesi olmalı')
 with STORE.lock:
  row=STORE.db.execute('select * from agent_sessions where agent=? and session_id=?',(agent,sid)).fetchone()
  if not row:raise HTTPException(404,'Önce bu ajan oturumunu açın')
  if row['state']=='closed':
   if proposals:raise HTTPException(409,'Oturum zaten kapandı; tekrar kayıt için memory_record kullanın')
   return {'session':session_value(row),'proposals':[],'summary_persisted':False,'already_closed':True}
  if row['state']!='open':raise HTTPException(409,'Oturum kapanışı zaten sürüyor')
  project=row['project']
  STORE.db.execute("update agent_sessions set state='closing',last_seen=? where agent=? and session_id=?",(now(),agent,sid));STORE.db.commit()
 results=[]
 for proposal in proposals:
  if PROPOSE is None:
   results.append({'status':'not_saved','error':'Kayıt doğrulayıcısı bağlı değil. memory_find_evidence ve memory_record kullanın.'});continue
  # Session batching accepts record content/evidence, never arbitrary lifecycle or record IDs.
  allowed=('title','body','project','kind','certainty','evidence','scope','why','tags','note','valid_from','valid_until')
  payload={k:proposal[k] for k in allowed if k in proposal};payload.update(project=proposal.get('project') or project,author=agent)
  try:
   record=PROPOSE(payload)
   if inspect.isawaitable(record):raise RuntimeError("Kayıt doğrulayıcısı eşzamanlı olmalı")
   if hasattr(record,'status_code') and record.status_code>=400:
    results.append({'status':'rejected','status_code':record.status_code,'error':'Kayıt doğrulaması veya revizyon çakışması nedeniyle kaydedilmedi.'});continue
   if not isinstance(record,dict) or not record.get('id'):raise RuntimeError('Doğrulayıcı kayıt kimliği döndürmedi')
   results.append({'status':'saved','record':bounded_result(record)})
  except HTTPException as error:results.append({'status':'rejected','status_code':error.status_code,'error':str(error.detail)[:700]})
  except Exception:
   # Do not expose token-bearing tool payloads or internal traces in durable memory.
   results.append({'status':'rejected','error':'Kayıt işlemi tamamlanamadı. Aynı kaynakla memory_record üzerinden tekrar deneyin.'})
 with STORE.lock:
  at=now();saved=sum(r['status']=='saved' for r in results);rejected=sum(r['status']!='saved' for r in results)
  STORE.db.execute("update agent_sessions set state='closed',closed_at=?,last_seen=?,close_count=close_count+1,proposals_requested=proposals_requested+?,proposals_saved=proposals_saved+?,proposals_rejected=proposals_rejected+? where agent=? and session_id=?",(at,at,len(proposals),saved,rejected,agent,sid));STORE.db.commit()
  STORE.event('agent_session_closed',{'agent':agent,'session_id':sid,'proposals_requested':len(proposals),'saved':saved,'rejected':rejected,'record_ids':[r['record']['id'] for r in results if r.get('record')]})
  result=session_value(STORE.db.execute('select * from agent_sessions where agent=? and session_id=?',(agent,sid)).fetchone())
 return {'session':result,'proposals':results,'summary_persisted':False,'rule':'Serbest oturum özeti hafıza olarak saklanmadı; her kalıcı kayıt ayrı kaynak doğrulamasından geçti.'}

AGENT_NAMES={'claude':'Claude','claude code':'Claude','claude-code':'Claude','codex':'Codex','codex cli':'Codex','hermes':'Hermes','ollama':'Ollama','antigravity':'Antigravity','gemini':'Gemini','gemini cli':'Gemini'}
def canonical_agent(name):
 low=str(name or '').strip().lower()
 if low in AGENT_NAMES:return AGENT_NAMES[low]
 # Subagents report as "Codex /root" or "Codex calendar audit"; they belong to their parent agent.
 for prefix,canonical in (('codex','Codex'),('/root','Codex'),('claude','Claude'),('hermes','Hermes'),('antigravity','Antigravity'),('gemini','Gemini'),('ollama','Ollama')):
  if low.startswith(prefix):return canonical
 if low in ('cli','memory_cli','unknown',''):return 'Komut satırı'
 return name

@router.get('/agent-activity')
def agent_activity_answer():return answer(STORE,'agent-activity',('conversations','usage','events','agent_sessions'),agent_activity)

def agent_activity():
 merged=_agent_activity()
 # Clients report themselves under different names ("Claude Code", "claude"); one agent, one card.
 agents={}
 for row in merged['agents']:
  name=canonical_agent(row['agent'])
  name=next((known for known in agents if known.lower()==name.lower()),name) # "Helper" and "helper" are one agent
  if name not in agents:agents[name]={**row,'agent':name,'aliases':[]};item=agents[name]
  else:
   item=agents[name]
   for key in ('source_conversations','context_reads','memory_writes','total_sessions','open_sessions'):item[key]=(item.get(key) or 0)+(row.get(key) or 0)
   for key in ('last_context_read','last_memory_write','last_session_seen'):item[key]=max(filter(None,[item.get(key),row.get(key)]),default=None)
  if row['agent']!=name:item['aliases'].append(row['agent'])
 merged['agents']=sorted(agents.values(),key=lambda a:-(a['source_conversations']+a['context_reads']))
 for row in merged['sessions']:row['agent']=canonical_agent(row['agent'])
 for row in merged['recent_context']:row['agent']=canonical_agent(row['agent'])
 return merged

def _agent_activity():
 db=STORE.reader();sources={};writes={}
 for r in STORE.sessions():sources[r['agent']]=sources.get(r['agent'],0)+1
 usage={r['agent']:dict(r) for r in db.execute('select agent,count(*) context_reads,max(at) last_context_read from usage group by agent')}
 for row in db.execute("select json_extract(details,'$.actor') actor,count(*) n,max(at) last from events where type='note_updated' group by 1"):writes[row['actor'] or 'unknown']={'memory_writes':row['n'],'last_memory_write':row['last']}
 sessions=[session_value(r) for r in db.execute('select * from agent_sessions order by last_seen desc limit 100')]
 groups={r['agent']:dict(r) for r in db.execute("select agent,count(*) total_sessions,sum(state='open') open_sessions,max(last_seen) last_session_seen from agent_sessions group by agent")}
 agents=[]
 for agent in sorted(set(sources)|set(usage)|set(writes)|set(groups)):
  agents.append({'agent':agent,'source_conversations':sources.get(agent,0),'context_reads':usage.get(agent,{}).get('context_reads',0),'last_context_read':usage.get(agent,{}).get('last_context_read'),**writes.get(agent,{'memory_writes':0,'last_memory_write':None}),**{k:v for k,v in groups.get(agent,{'total_sessions':0,'open_sessions':0,'last_session_seen':None}).items() if k!='agent'}})
 recent_context=[{**dict(r),'note_ids':json.loads(r['note_ids'] or '[]')} for r in db.execute('select at,agent,project,budget,returned_tokens,note_ids from usage order by id desc limit 30')]
 return {'agents':agents,'sessions':sessions,'recent_context':recent_context,'trace_rule':'Kaynak toplama, bağlam döndürme, kayıt yazma ve oturum protokolü ayrı işlemlerdir. Bir modelin bağlamı gerçekten uyguladığı iddia edilmez.'}
