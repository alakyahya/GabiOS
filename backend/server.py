import sys,json,re,threading,logging,secrets
import anyio.to_thread
from contextlib import asynccontextmanager
from datetime import datetime
from itertools import islice
from logging.handlers import RotatingFileHandler
from fastapi import FastAPI,Request,HTTPException,Body
from fastapi.responses import HTMLResponse,JSONResponse
from fastapi.staticfiles import StaticFiles
from .core import Store,ROOT,DATA,ISTANBUL,now,Conflict,LOG
from .door import Door,events
from .readcache import answer
from .paths import owner_name
from .sources import WRAPPER,automatic,digest,compact,source_origin,codex_metadata,unwrapped
from .calendar_index import router as calendar_router,setup as setup_calendar
from .file_catalog import router as file_router,setup as setup_files
from .keeper import Keeper

PORT=8790
sys.setswitchinterval(0.0005)  # a page asking during a scan gets its turn at once instead of after 5 ms
logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s',handlers=[RotatingFileHandler(DATA/'service.log',maxBytes=5_000_000,backupCount=2,encoding='utf-8')])
store=Store();keeper=Keeper(store);stop=threading.Event();token_path=DATA/'api-token.txt'
if token_path.exists():TOKEN=token_path.read_text().strip()
else:TOKEN=secrets.token_urlsafe(32);token_path.write_text(TOKEN)
def warm_up():
 """Work out what the first page needs before somebody opens it."""
 day=datetime.now(ISTANBUL).date().isoformat();month=day[:7]
 for build in (overview_answer,workspace_answer,lambda:day_summary.day_summary_answer(day),lambda:month_answer(month),lambda:year_answer(int(day[:4])),
               projects.stats_answer,lambda:day_art.day_answer(day),lambda:day_art.month_answer(month),day_art.status_answer,lambda:triage_answer(1),conversation_list_answer):
  try:build()
  except Exception:LOG.exception('warm-up failed')
def worker():warm_up();keeper.run(stop)
@asynccontextmanager
async def lifespan(app):
 # The listening port plus an exclusive local lock prevents duplicate services.
 lock_path=DATA/'service.lock';handle=open(lock_path,'a+b');handle.seek(0);handle.write(b'0');handle.flush();handle.seek(0)
 import msvcrt
 try:msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
 except OSError:raise RuntimeError('GabiOS memory service is already running')
 anyio.to_thread.current_default_thread_limiter().total_tokens=8  # every worker thread keeps its own database connections open
 setup_calendar(store);setup_files(store);thread=threading.Thread(target=worker,daemon=True,name='memory-worker');thread.start();LOG.info('GabiOS started')
 try:yield
 finally:stop.set();thread.join(5);handle.seek(0);msvcrt.locking(handle.fileno(),msvcrt.LK_UNLCK,1);handle.close()
app=FastAPI(title='GabiOS',lifespan=lifespan)
app.add_middleware(Door,store=store,token=TOKEN,port=PORT)
@app.get('/api/health')
def health():return {'ok':True,'name':'GabiOS','time':now(),'revision':store.revision,'status':store.status}
def status_brief():return {k:store.status.get(k) for k in ('phase','running','sources_total','sources_done','conversations','notes','review','errors','last_scan','last_changes','watching')}
@app.get('/api/bootstrap')
def bootstrap():
 notes=store.records(archived=False)
 return {'notes':notes,'projects':sorted({n['project'] for n in notes}),'status':store.status.copy(),'revision':store.revision,'mode':'live','vault':str(store.vault),'workspaceVersion':3}
@app.get('/api/sources')
def sources():return store.sources()
@app.get('/api/notes/{id}')
def get_note(id):
 row=store.reader().execute('select data from notes where id=?',(id,)).fetchone()
 if not row:raise HTTPException(404,'Kayıt bulunamadı')
 return json.loads(row[0])
@app.get('/api/conversations/{sha}')
def conversation(sha):
 def build():
  item=store.conversation(sha);origin=source_origin(item);item['source_origin']=origin
  link=store.reader().execute('select rule,held from conversation_links where agent=? and session_id=?',(item['agent'],item['session_id'])).fetchone()
  item['project_rule'],item['held']=link or ('','')
  for turn in item['turns']:
   if turn['role']=='user':
    turn['source_origin']={**origin,'kind':'agent_task'} if automatic(turn) else origin
    if WRAPPER.match(turn['text']):turn['said']=unwrapped(turn['text'])  # '' when all of it was written by a program
  return item
 try:return answer(store,('conversation',sha),('conversations','projects'),build)
 except KeyError:raise HTTPException(404,'Kaynak bulunamadı')
@app.get('/api/context')
def context(query:str='',project:str='Tümü',budget:int=2000,agent:str='unknown'):return store.context(query,project,budget,agent)
@app.get('/api/evidence/find')
def find_evidence(quote:str,agent:str=''):
 if len(quote)<12:raise HTTPException(422,'En az 12 karakterlik birebir alıntı gerekli')
 found=list(islice(store.quoted(quote,agent),20))
 try:metadata=codex_metadata([row['session_id'] for row,_,_ in found])
 except Exception:metadata={}
 return {'matches':[{'conversation':row['hash'],'agent':row['agent'],'session_id':row['session_id'],'title':row['title'],'project_path':row['cwd'],'turn':i,'role':t['role'],'quote':quote,
  'source_origin':source_origin({k:row[k] for k in ('agent','session_id','title','cwd')},t,metadata)} for row,i,t in found],'exact':True}
@app.get('/api/usage')
def usage():
 return [dict(r) for r in store.reader().execute('select * from usage order by id desc limit 100')]
@app.get('/api/history')
def history(query:str,agent:str='',limit:int=6):return store.search_history(query,agent,limit)
@app.post('/api/scan')
def scan():keeper.asked.set();return {'queued':True}
@app.post('/api/notes')
def create(n:dict=Body(...)):
 if not n.get('title') or not n.get('body'):raise HTTPException(422,'Başlık ve içerik gerekli')
 n.update(source='GabiOS · kullanıcı kaydı',author=owner_name() or 'Kullanıcı',history=[{'text':'GabiOS içinde oluşturuldu.','time':now()}])
 try:return store.put_note(n)
 except Conflict as e:return JSONResponse({'error':str(e)},status_code=409)
 except ValueError as e:raise HTTPException(422,str(e))
@app.patch('/api/notes/{id}')
def update(id,data:dict=Body(...)):
 expected=data.pop('expectedRevision',None);actor=data.pop('actor','user')
 if expected is None:raise HTTPException(422,'expectedRevision gerekli')
 try:
  old=store.note(id);data.update(id=id,history=[{'text':'GabiOS içinde düzenlendi.' if actor=='user' else actor+' tarafından düzenlendi.','time':now()},*old.get('history',[])])
  return store.put_note(data,expected=expected,actor=actor)
 except Conflict as e:return JSONResponse({'error':str(e),'current':store.note(id)},status_code=409)
 except KeyError:raise HTTPException(404,'Kayıt bulunamadı')
 except ValueError as e:raise HTTPException(422,str(e))
@app.post('/api/memory/propose')
def propose(data:dict=Body(...)):
 data=dict(data);evidence=data.pop('evidence',None)
 if data.get('id'):raise HTTPException(422,'Mevcut kayıt güncellemesi expectedRevision kullanan kayıt API’sinden yapılmalıdır.')
 if not evidence or not evidence.get('quote') or not evidence.get('conversation'):raise HTTPException(422,'Exact source evidence is required')
 try:c=store.conversation(evidence['conversation']);turn=c['turns'][int(evidence['turn'])]
 except (KeyError,IndexError,ValueError):raise HTTPException(422,'Source turn not found')
 if evidence['quote'] not in turn['text']:raise HTTPException(422,'Quote does not match the source; not saved')
 # Evidence is checked, but ambiguous proposals never become an approved fact automatically.
 from .sources import noise
 certainty=data.pop('certainty','candidate');origin=source_origin(c,turn)
 if certainty=='explicit_user_decision' and (origin.get('kind')=='agent_task' or c['agent']=='Codex' and origin.get('kind')!='human'):
  raise HTTPException(422,'Generated or unverified agent task messages cannot be approved as an explicit human decision; use candidate certainty.')
 explicit=certainty=='explicit_user_decision' and turn['role']=='user' and not noise(turn['text']) and not re.search(r'\?|sence|belki|bu sefer|uyuyor olacağım',evidence['quote'],re.I) and bool(data.get('project'))
 data['status']='Geçerli' if explicit else 'İncelemede';data['origin']='agent_record';data['reviewed_by']='explicit_user_evidence' if explicit else '';data['sources']=[{**evidence,'role':turn['role'],'agent':c['agent'],'source_origin':origin}];data['source']=c['agent']+' · '+c['title'];data['quote']=evidence['quote'];data['author']=data.get('author','agent')
 expected=None
 if not data.get('id'):
  # Exact retries share one record. Current edits survive a repeated historical proposal.
  data['id']='MEM-R-'+digest(compact([data.get(k,'') for k in ('project','kind','title','body')]+[c['agent'],c['session_id'],evidence['quote']]))[:20]
  with store.lock:
   # The shared rows leave the quote out, so the few records with the same text are read whole.
   same=[n['id'] for n in store.records() if n['id']==data['id'] or (not n.get('superseded_by') and not n.get('excluded_curation') and all(n.get(k)==data.get(k) for k in ('project','kind','title','body')))]
   existing=next((n for n in map(store.note,same) if n['id']==data['id'] or n.get('quote')==evidence['quote']),None)
   if existing:
    same_body=all(existing.get(k)==data.get(k) for k in ('project','kind','title','body'))
    if explicit and same_body and existing['status']=='İncelemede' and not existing.get('reviewed_by'):
     data['id']=existing['id'];expected=existing['revision']
    else:return {**existing,'record_result':'already_recorded'}
 try:return store.put_note(data,expected=expected,actor=data['author'])
 except Conflict as e:return JSONResponse({'error':str(e),'current':store.note(data['id'])},status_code=409)
 except ValueError as e:raise HTTPException(422,str(e))
@app.get('/api/events')
async def changes(request:Request):return events(store,request,status_brief)
def index_page(name='index.html'):
 # The write token reaches only same-origin pages; cross-origin reads are blocked by the browser.
 html=(ROOT/'dist'/name).read_text(encoding='utf-8').replace('</head>',f'<meta name="gabios-token" content="{TOKEN}"></head>',1)
 return HTMLResponse(html,headers={'Cache-Control':'no-store'})
@app.get('/')
async def index():return index_page()
@app.get('/film',include_in_schema=False)
async def film_page():return index_page('film.html')
class HashedFiles(StaticFiles):
 # Scripts and styles carry a content hash in their name, so a reload need not ask for them again. Font names do not.
 def file_response(self,full_path,*args,**kwargs):
  response=super().file_response(full_path,*args,**kwargs)
  response.headers['Cache-Control']='public, max-age=604800' if str(full_path).endswith('.woff2') else 'public, max-age=31536000, immutable'
  return response
if (ROOT/'dist'/'assets').exists():app.mount('/assets',HashedFiles(directory=ROOT/'dist'/'assets'),name='assets')
from .ollama_bridge import router as ollama_router,setup as setup_ollama
setup_ollama(store);app.include_router(ollama_router)
from .workspace import router as workspace_router,setup as setup_workspace,conversation_list_answer
setup_workspace(store);app.include_router(workspace_router)
app.include_router(calendar_router)
app.include_router(file_router)
from . import day_summary,day_covers
day_summary.setup(store);app.include_router(day_summary.router)
day_covers.setup(store);app.include_router(day_covers.router)

from .domain_v2 import router as domain_router,setup as setup_domain,workspace_answer
from .memory_v2 import router as memory_router,setup as setup_memory
from .search_v2 import router as search_router,setup as setup_search
from .agent_protocol_v2 import router as protocol_router,setup as setup_protocol
setup_domain(store)
setup_memory(store);app.include_router(memory_router)
setup_search(store);app.include_router(search_router)

def validated_proposal(payload):
 result=propose(dict(payload))
 if isinstance(result,JSONResponse):raise HTTPException(result.status_code,json.loads(result.body))
 return result

setup_protocol(store,validated_proposal);app.include_router(protocol_router)

@app.get('/api/v2/archived-memory')
def archived_memory():
 return {'items':[n for n in store.records() if n.get('archived') and not n.get('entity_type')]}

@app.post('/api/v2/review')
def review_batch(data:dict=Body(...)):
 actions=data.get('actions',[])
 if not isinstance(actions,list) or len(actions)>50:raise HTTPException(422,'Bir seferde en fazla 50 kayıt incelenebilir.')
 results=[]
 for item in actions:
  if item.get('status') not in ('Geçerli','Taslak','İncelemede'):raise HTTPException(422,'Geçerli bir kayıt durumu gerekli.')
  try:
   if not isinstance(item.get('expectedRevision'),int):raise ValueError('expectedRevision gerekli')
   note=store.put_note({'id':item['id'],'status':item['status']},expected=item['expectedRevision'],actor='user')
   results.append({'id':note['id'],'status':'saved','revision':note['revision']})
  except (KeyError,ValueError,Conflict) as error:results.append({'id':item.get('id'),'status':'rejected','error':str(error)})
 return {'results':results}

app.include_router(domain_router)

from .api_v3 import router as v3_router,setup as setup_v3,overview_answer,month_answer,year_answer,triage_answer
setup_v3(store);app.include_router(v3_router)
from . import art_film,day_art,project_reader,projects,steward
projects.setup(store);app.include_router(projects.router)
project_reader.setup(store);app.include_router(project_reader.router)
art_film.setup(store);app.include_router(art_film.router)
day_art.setup(store);app.include_router(day_art.router)
steward.setup(store);app.include_router(steward.router)

@app.get('/{path:path}',include_in_schema=False)
async def client_route(path:str):
 # Interface routes are client-side; unknown API paths stay 404.
 if path.startswith(('api/','assets/')):raise HTTPException(404,'Bulunamadı')
 return index_page()
