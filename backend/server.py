import os,json,time,threading,logging,asyncio,secrets
from pathlib import Path
from contextlib import asynccontextmanager
from fastapi import FastAPI,Request,HTTPException,Body
from fastapi.responses import HTMLResponse
from fastapi.responses import FileResponse,StreamingResponse,JSONResponse
from fastapi.staticfiles import StaticFiles
from watchdog.observers import Observer
from watchdog.events import FileSystemEventHandler
from .core import Store,ROOT,DATA,now,Conflict,LOG,redact
from .paths import owner_name
from .sources import digest,compact,source_origin,codex_metadata
from .calendar_index import router as calendar_router,setup as setup_calendar
from .file_catalog import router as file_router,setup as setup_files
from .paths import home,workspace

PORT=8790
logging.basicConfig(level=logging.INFO,format='%(asctime)s %(levelname)s %(message)s',handlers=[logging.FileHandler(DATA/'service.log',encoding='utf-8')])
store=Store();stop=threading.Event();scan_request=threading.Event();token_path=DATA/'api-token.txt'
if token_path.exists():TOKEN=token_path.read_text().strip()
else:TOKEN=secrets.token_urlsafe(32);token_path.write_text(TOKEN)
def worker():
 first=True;last_full=0;last_scan=0
 while not stop.is_set():
  try:
   store.import_vault()
   if first or scan_request.is_set() or time.monotonic()-last_scan>30:
    full=first or scan_request.is_set() or time.monotonic()-last_full>60
    scan_request.clear()
    store.scan(full=full);first=False;last_scan=time.monotonic()
    if full:last_full=time.monotonic()
   if time.monotonic()-store._last_maintenance>3600 and not store.status.get('running'):store.maintenance()
  except Exception:
   LOG.exception('memory worker failed');store.status.update(phase='hata',running=False)
  stop.wait(2)
class NewHistorySource(FileSystemEventHandler):
 def on_created(self,event):
  if event.is_directory or Path(event.src_path).suffix.lower() in ('.jsonl','.json','.sqlite','.db'):scan_request.set()

def watch_history():
 observer=Observer();handler=NewHistorySource();watched=0
 roots=[(home(r'.claude\projects'),True),(home(r'.codex'),False),(home(r'.codex\sessions'),True),(home(r'.gemini\antigravity\brain'),True),(home(r'.gemini\antigravity\conversations'),True),(home(r'.gemini\antigravity-cli'),True),(home(r'AppData\Local\hermes'),False),(home(r'AppData\Local\hermes\logs'),True),(home(r'AppData\Local\Ollama'),False),(home(r'.ollama'),False)]
 for path,recursive in roots:
  if Path(path).is_dir():
   try:observer.schedule(handler,path,recursive=recursive);watched+=1
   except OSError:LOG.exception('history watcher unavailable: %s',path)
 observer.start();store.status.update(watching=watched,discovery_interval_seconds=60);return observer
@asynccontextmanager
async def lifespan(app):
 # The listening port plus an exclusive local lock prevents duplicate services.
 lock_path=DATA/'service.lock';handle=open(lock_path,'a+b');handle.seek(0);handle.write(b'0');handle.flush();handle.seek(0)
 import msvcrt
 try:msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
 except OSError:raise RuntimeError('GabiOS memory service is already running')
 observer=watch_history();thread=threading.Thread(target=worker,daemon=True,name='memory-worker');thread.start();setup_calendar(store);setup_files(store);LOG.info('GabiOS started')
 try:yield
 finally:stop.set();observer.stop();observer.join(3);thread.join(5);handle.seek(0);msvcrt.locking(handle.fileno(),msvcrt.LK_UNLCK,1);handle.close()
app=FastAPI(title='GabiOS',lifespan=lifespan)
@app.middleware('http')
async def local_only(request:Request,call_next):
 host=request.headers.get('host','').split(':')[0];origin=request.headers.get('origin')
 if host not in ('127.0.0.1','localhost','testserver'):return JSONResponse({'error':'Only loopback access is supported'},status_code=403)
 if origin and origin not in (f'http://127.0.0.1:{PORT}',f'http://localhost:{PORT}'):
  return JSONResponse({'error':'Origin not allowed'},status_code=403)
 if request.method in ('POST','PATCH','PUT','DELETE') and request.url.path.startswith('/api/') and request.url.path not in ('/api/chat','/api/show') and request.headers.get('x-gabios-token')!=TOKEN:
  return JSONResponse({'error':'Missing local write token'},status_code=403)
 return await call_next(request)
@app.get('/api/health')
def health():return {'ok':True,'name':'GabiOS','time':now(),'revision':store.revision,'status':store.status}
def status_brief():return {k:store.status.get(k) for k in ('phase','running','sources_total','sources_done','conversations','notes','review','errors','last_scan','last_changes','watching')}
@app.get('/api/bootstrap')
def bootstrap():
 with store.lock:
  notes=[n for n in store.summary_notes(include_archived=False) if not n.get('excluded_curation')]
  return {'notes':notes,'projects':sorted({n['project'] for n in notes}),'status':store.status.copy(),'revision':store.revision,'mode':'live','vault':str(store.vault),'workspaceVersion':3}
@app.get('/api/sources')
def sources():return store.sources()
@app.get('/api/notes/{id}')
def get_note(id):
 try:
  with store.lock:return store.note(id)
 except KeyError:raise HTTPException(404,'Kayıt bulunamadı')
@app.get('/api/conversations/{sha}')
def conversation(sha):
 try:
  item=store.conversation(sha);origin=source_origin(item);item['source_origin']=origin
  for turn in item['turns']:
   if turn['role']=='user':turn['source_origin']=origin.copy()
  return item
 except KeyError:raise HTTPException(404,'Kaynak bulunamadı')
@app.get('/api/context')
def context(query:str='',project:str='Tümü',budget:int=2000,agent:str='unknown'):return store.context(query,project,budget,agent)
@app.get('/api/evidence/find')
def find_evidence(quote:str,agent:str=''):
 if len(quote)<12:raise HTTPException(422,'En az 12 karakterlik birebir alıntı gerekli')
 results=[]
 try:metadata=codex_metadata()
 except Exception:metadata={}
 with store.lock:
  needle=json.dumps(quote,ensure_ascii=False)[1:-1].replace('!','!!').replace('%','!%').replace('_','!_')
  rows=store.db.execute("select hash,agent,session_id,title,cwd,messages from conversations where (?='' or agent=?) and messages like ? escape '!' limit 100",(agent,agent,'%'+needle+'%')).fetchall()
  for row in rows:
   for i,t in enumerate(json.loads(row['messages'])):
    if quote in t['text']:results.append({'conversation':row['hash'],'agent':row['agent'],'session_id':row['session_id'],'title':row['title'],'project_path':row['cwd'],'turn':i,'role':t['role'],'quote':quote,'source_origin':source_origin(dict(row),t,metadata)})
 return {'matches':results[:20],'exact':True}
@app.get('/api/usage')
def usage():
 with store.lock:return [dict(r) for r in store.db.execute('select * from usage order by id desc limit 100')]
@app.get('/api/history')
def history(query:str,agent:str='',limit:int=6):return store.search_history(query,agent,limit)
@app.post('/api/scan')
def scan():scan_request.set();return {'queued':True}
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
 import re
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
   existing=next((n for n in store.all_notes() if n['id']==data['id'] or (not n.get('superseded_by') and not n.get('excluded_curation') and all(n.get(k)==data.get(k) for k in ('project','kind','title','body')) and n.get('quote')==evidence['quote'])),None)
   if existing:
    same_body=all(existing.get(k)==data.get(k) for k in ('project','kind','title','body'))
    if explicit and same_body and existing['status']=='İncelemede' and not existing.get('reviewed_by'):
     data['id']=existing['id'];expected=existing['revision']
    else:return {**existing,'record_result':'already_recorded'}
 try:return store.put_note(data,expected=expected,actor=data['author'])
 except Conflict as e:return JSONResponse({'error':str(e),'current':store.note(data['id'])},status_code=409)
 except ValueError as e:raise HTTPException(422,str(e))
@app.get('/api/events')
async def events(request:Request):
 async def stream():
  last_revision=None;last_phase=None;beat=0
  while not await request.is_disconnected():
   # Data changes and scan progress are separate events; clients refetch only on 'update'.
   if store.revision!=last_revision:
    last_revision=store.revision;yield 'event: update\ndata: '+json.dumps({'revision':store.revision})+'\n\n'
   phase=(store.status.get('phase'),store.status.get('running'))
   if phase!=last_phase or beat%15==0:
    last_phase=phase;yield 'event: status\ndata: '+json.dumps(status_brief(),ensure_ascii=False)+'\n\n'
   else:yield ': heartbeat\n\n'
   beat+=1;await asyncio.sleep(2)
 return StreamingResponse(stream(),media_type='text/event-stream',headers={'Cache-Control':'no-cache','X-Accel-Buffering':'no'})
def index_page():
 # The write token reaches only same-origin pages; cross-origin reads are blocked by the browser.
 html=(ROOT/'dist'/'index.html').read_text(encoding='utf-8').replace('</head>',f'<meta name="gabios-token" content="{TOKEN}"></head>',1)
 return HTMLResponse(html,headers={'Cache-Control':'no-store'})
@app.get('/')
def index():return index_page()
if (ROOT/'dist'/'assets').exists():app.mount('/assets',StaticFiles(directory=ROOT/'dist'/'assets'),name='assets')
from .ollama_bridge import router as ollama_router,setup as setup_ollama
setup_ollama(store);app.include_router(ollama_router)
from .workspace import router as workspace_router,setup as setup_workspace
setup_workspace(store);app.include_router(workspace_router)
app.include_router(calendar_router)
app.include_router(file_router)
from . import day_summary,day_covers
day_summary.setup(store);app.include_router(day_summary.router)
day_covers.setup(store);app.include_router(day_covers.router)

from .domain_v2 import router as domain_router,setup as setup_domain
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
 return {'items':[n for n in store.summary_notes() if n.get('archived') and not n.get('entity_type')]}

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

from .api_v3 import router as v3_router,setup as setup_v3
setup_v3(store);app.include_router(v3_router)
from . import day_art,steward,projects_scan
projects_scan.setup(store);app.include_router(projects_scan.router)
day_art.setup(store);app.include_router(day_art.router)
steward.setup(store);app.include_router(steward.router)

@app.get('/{path:path}',include_in_schema=False)
def client_route(path:str):
 # Interface routes are client-side; unknown API paths stay 404.
 if path.startswith(('api/','assets/')):raise HTTPException(404,'Bulunamadı')
 return index_page()
