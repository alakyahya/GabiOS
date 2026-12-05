"""Scoped keyword search. File FTS stores tokens; previews use catalog chunks only."""
import json,re,sqlite3,threading,unicodedata,zlib
from contextlib import closing
from datetime import date,datetime,timezone
from zoneinfo import ZoneInfo
from pathlib import PureWindowsPath
from fastapi import APIRouter,HTTPException
from .core import redact
from .sources import ROOTS

router=APIRouter();STORE=None;DB=None;_thread=None;_index_lock=threading.Lock()
STATE={'running':False,'indexed_files':0,'indexed_names':0,'processed_files':0,'total_files':0,'errors':0,'scope_rejected':0,'ready':False,'last_run':None,'error':None}
STOP={'ve','ile','bir','bu','su','icin','ilgili','olan','bana','kanka','bul','goster','ara','hakkinda'}
ALIASES={'kurallarim':'kural','kurallari':'kural','kurallar':'kural','kuralini':'kural','kararlar':'karar','kararlari':'karar','kararlarim':'karar','notlarim':'not','notlari':'not','mesajlar':'mesaj','gorevler':'gorev','projeler':'proje','tercihler':'tercih','hafizam':'hafiza','hafizami':'hafiza'}

def normalized(value):
 value=str(value).lower().replace('ı','i')
 return ''.join(c for c in unicodedata.normalize('NFKD',value) if not unicodedata.combining(c))
def terms(query):
 result=[]
 for word in re.findall(r'\w+',normalized(query)):
  if word in STOP or len(word)<2:continue
  word=ALIASES.get(word,word)
  if len(word)>5:
   match=re.fullmatch(r'(.{3,}?)(?:lar|ler)(?:imiz|imizdan|imizde|imizden|imizi|im|imi|i|in|ini|da|de|dan|den|a|e)?',word)
   if match:word=match[1]
  if word not in result:result.append(word)
 return result[:12]
def fts_query(words,native=False):
 def part(word):
  variants=[word]
  if native:
   positions=[i for i,c in enumerate(word) if c=='i'][:5]
   for mask in range(1,1<<len(positions)):
    chars=list(word)
    for bit,index in enumerate(positions):
     if mask&(1<<bit):chars[index]='ı'
    variants.append(''.join(chars))
  return '('+' OR '.join('"'+variant.replace('"','')+'"*' for variant in variants)+')'
 return ' AND '.join(part(word) for word in words)
def in_scope(path,root=None):
 """Lexical root check: never stat/open/resolve an original path."""
 candidate=PureWindowsPath(str(path))
 if '..' in candidate.parts or not candidate.is_absolute():return False
 low=str(candidate).casefold().rstrip('\\')
 roots=[str(PureWindowsPath(value)).casefold().rstrip('\\') for value in ROOTS]
 if root is not None and str(PureWindowsPath(str(root))).casefold().rstrip('\\') not in roots:return False
 return any(low==allowed or low.startswith(allowed+'\\') for allowed in roots)
def setup(store,start_worker=True):
 global STORE,DB,_thread
 STORE=store;DB=store.base/'unified-search.sqlite'
 with closing(sqlite3.connect(DB)) as db:
  db.executescript('''PRAGMA journal_mode=WAL;
   CREATE TABLE IF NOT EXISTS indexed(path TEXT PRIMARY KEY,version TEXT,status TEXT);
   CREATE INDEX IF NOT EXISTS indexed_status ON indexed(status);
   CREATE TABLE IF NOT EXISTS file_rows(path TEXT,chunk INTEGER,fts_rowid INTEGER UNIQUE,PRIMARY KEY(path,chunk));
   CREATE TABLE IF NOT EXISTS name_rows(path TEXT PRIMARY KEY,version TEXT,status TEXT,fts_rowid INTEGER UNIQUE);''')
  current=db.execute("SELECT sql FROM sqlite_master WHERE name='file_text'").fetchone()
  if current and 'contentless_delete' not in current[0]:
   # Only derived search data; originals and catalog remain intact.
   db.execute('DROP TABLE file_text');db.execute('DELETE FROM indexed');db.execute('DELETE FROM file_rows')
  db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS file_text USING fts5(text,content='',contentless_delete=1,tokenize='unicode61 remove_diacritics 2')")
  db.execute("CREATE VIRTUAL TABLE IF NOT EXISTS file_names USING fts5(text,content='',contentless_delete=1,tokenize='unicode61 remove_diacritics 2')")
  db.commit()
 if not start_worker or (_thread and _thread.is_alive()):return
 local_store=store
 def loop():
  while STORE is local_store:
   index_files();threading.Event().wait(120)
 _thread=threading.Thread(target=loop,name='unified-file-search',daemon=True);_thread.start()
def _remove(out,path):
 # Lookup by indexed row IDs, not an FTS scan per source.
 out.execute('DELETE FROM file_text WHERE rowid IN (SELECT fts_rowid FROM file_rows WHERE path=?)',(path,))
 out.execute('DELETE FROM file_rows WHERE path=?',(path,));out.execute('DELETE FROM indexed WHERE path=?',(path,))
def index_files():
 catalog=STORE.base/'file-catalog.sqlite'
 if not catalog.exists() or not _index_lock.acquire(blocking=False):return
 STATE.update(running=True,errors=0,ready=False,processed_files=0,scope_rejected=0,error=None)
 try:
  with closing(sqlite3.connect(catalog.resolve().as_uri()+'?mode=ro',uri=True,timeout=30)) as src,closing(sqlite3.connect(DB,timeout=30)) as out:
   eligible="status IN ('text_indexed','partial_text')"
   STATE['total_files']=src.execute('SELECT count(*) FROM files WHERE '+eligible).fetchone()[0]
   cached={r[0]:r[1:] for r in out.execute('SELECT path,version,status FROM indexed')};seen=set()
   for path,root,version,status in src.execute('SELECT path,root,version,status FROM files WHERE '+eligible):
    STATE['processed_files']+=1
    if not in_scope(path,root):STATE['scope_rejected']+=1;continue
    seen.add(path)
    if cached.get(path)!=(version,status):
     try:
      out.execute('SAVEPOINT file_index');_remove(out,path);chunks=0
      for chunk,compressed in src.execute('SELECT chunk,text FROM chunks WHERE path=? ORDER BY chunk',(path,)):
       text=redact(zlib.decompress(compressed).decode('utf-8'))
       inserted=out.execute('INSERT INTO file_text(text) VALUES(?)',(normalized(text),))
       out.execute('INSERT INTO file_rows VALUES(?,?,?)',(path,chunk,inserted.lastrowid));chunks+=1
      if not chunks:raise ValueError('Katalog metin durumunda fakat içerik parçası yok.')
      out.execute('INSERT OR REPLACE INTO indexed VALUES(?,?,?)',(path,version,status));out.execute('RELEASE file_index')
     except Exception as error:
      out.execute('ROLLBACK TO file_index');out.execute('RELEASE file_index');STATE['errors']+=1;STATE['error']=str(error)[:250]
    if STATE['processed_files']%100==0:
     out.commit();STATE['indexed_files']=out.execute('SELECT count(*) FROM indexed').fetchone()[0]
   for path in cached.keys()-seen:_remove(out,path)
   cached_names={r[0]:r[1:] for r in out.execute('SELECT path,version,status,fts_rowid FROM name_rows')};seen_names=set()
   for path,root,version,status in src.execute("SELECT path,root,version,status FROM files WHERE status<>'excluded_technical'"):
    if not in_scope(path,root):continue
    seen_names.add(path);old=cached_names.get(path)
    if old and old[:2]==(version,status):continue
    if old:out.execute('DELETE FROM file_names WHERE rowid=?',(old[2],))
    inserted=out.execute('INSERT INTO file_names(text) VALUES(?)',(normalized(path),))
    out.execute('INSERT OR REPLACE INTO name_rows VALUES(?,?,?,?)',(path,version,status,inserted.lastrowid))
   for path in cached_names.keys()-seen_names:
    out.execute('DELETE FROM file_names WHERE rowid=?',(cached_names[path][2],));out.execute('DELETE FROM name_rows WHERE path=?',(path,))
   out.commit();STATE['indexed_files']=out.execute('SELECT count(*) FROM indexed').fetchone()[0]
   STATE['indexed_names']=out.execute('SELECT count(*) FROM name_rows').fetchone()[0]
   STATE['ready']=STATE['errors']==0 and STATE['scope_rejected']==0 and STATE['indexed_files']==STATE['total_files']
   STATE['last_run']=datetime.now(timezone.utc).isoformat()
 except Exception as error:STATE.update(error=str(error)[:250],errors=STATE['errors']+1,ready=False)
 finally:STATE['running']=False;_index_lock.release()
def summaries():return STORE.summary_notes() if hasattr(STORE,'summary_notes') else STORE.all_notes()
def preview(text,words,maximum=280):
 for match in re.finditer(r'\w+',text):
  if any(normalized(match[0]).startswith(term) for term in words):
   start=max(0,match.start()-65);end=min(len(text),start+maximum)
   return ('…' if start else '')+text[start:end].strip()+('…' if end<len(text) else '')
 return text[:maximum]
def stamp_day(value):
 if isinstance(value,str) and re.fullmatch(r'\d{4}-\d{2}-\d{2}',value):return value
 try:
  numeric=float(value);stamp=datetime.fromtimestamp(numeric/1000 if abs(numeric)>1e11 else numeric,tz=timezone.utc)
 except (ValueError,TypeError,OverflowError,OSError):
  try:stamp=datetime.fromisoformat(str(value).replace('Z','+00:00'))
  except (ValueError,TypeError):return ''
 if stamp.tzinfo is None:stamp=stamp.replace(tzinfo=timezone.utc)
 return stamp.astimezone(ZoneInfo('Europe/Istanbul')).date().isoformat()
def date_filter(value,after,before):
 day=stamp_day(value)
 return (not after or day>=after) and (not before or bool(day) and day<=before)

@router.get('/api/v2/search')
def search(q:str='',kind:str='all',project:str='',status:str='',limit:int=40,offset:int=0,after:str='',before:str='',agent:str=''):
 if len(q)>400:raise HTTPException(422,'Arama en fazla 400 karakter olabilir.')
 if kind not in ('all','record','task','person','project','journal','conversation','file'):raise HTTPException(422,'Desteklenmeyen arama türü.')
 for value in (after,before):
  if value:
   try:
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}',value):raise ValueError()
    date.fromisoformat(value)
   except ValueError:raise HTTPException(422,'Tarih YYYY-MM-DD olmalı.')
 if after and before and after>before:raise HTTPException(422,'Başlangıç bitiş tarihinden sonra olamaz.')
 limit=max(1,min(80,limit));offset=max(0,offset);words=terms(q);items=[]
 sample={'conversation_limit':120,'file_text_limit':60,'file_name_limit':30}
 if not words:return {'items':[],'total':0,'query':q,'file_index':STATE.copy(),'mode':'keywords_and_scope','bounded':True}
 if kind in ('all','record','task','person','project','journal'):
  for note in summaries():
   entity=note.get('entity_type');category={'task':'task','person':'person','project':'project','journal':'journal'}.get(entity,'record')
   if entity=='view' or note.get('archived') or note.get('excluded_curation') or (kind!='all' and kind!=category):continue
   if project and project!='Tümü' and note.get('project')!=project:continue
   props=note.get('properties',{});note_status=props.get('status') if entity=='task' else props.get('state') if entity=='project' else note.get('status')
   if status and note_status!=status:continue
   event_date=props.get('day') if entity=='journal' else note.get('updatedAt')
   if not date_filter(event_date,after,before):continue
   hay=normalized(' '.join(str(note.get(field,'')) for field in ('title','body','project','kind','tags','properties')))
   if not all(word in hay for word in words):continue
   # Curated records and workspace items outrank raw file hits with the same words.
   score=12+sum(8*int(word in normalized(note['title']))+4*int(word in normalized(note.get('project','')))+1 for word in words)
   items.append({'kind':category,'id':note['id'],'title':note['title'],'preview':preview(note.get('body',''),words),'project':note.get('project'),'status':note_status,'validity':note.get('validity'),'updatedAt':note.get('updatedAt'),'event_date':event_date,'score':score,'why':['Başlık/içerik eşleşmesi',*(['Proje kapsamı'] if project else [])]})
 if kind in ('all','conversation') and not status:
  try:
   with STORE.lock:
    rows=STORE.db.execute('''SELECT h.hash,h.turn_idx,h.agent,h.session_id,h.title,h.text,h.role,c.project,c.created,bm25(history_search) rank FROM history_search h JOIN conversations c ON c.hash=h.hash WHERE history_search MATCH ? AND (?='' OR c.project=?) AND (?='' OR h.agent=?) ORDER BY rank LIMIT 120''',(fts_query(words,native=True),project if project!='Tümü' else '',project,agent,agent)).fetchall()
   grouped={}
   for row in rows:
    if not date_filter(row['created'],after,before):continue
    key=(row['agent'],row['session_id'],row['role'],row['text']);reference={'conversation':row['hash'],'turn':row['turn_idx']}
    if key in grouped:grouped[key]['matching_snapshots']+=1;grouped[key]['references'].append(reference);continue
    item={'kind':'conversation','id':row['hash']+':'+str(row['turn_idx']),'title':row['title'] or 'Konuşma','preview':preview(row['text'],words),'project':row['project'],'agent':row['agent'],'role':row['role'],'created':row['created'],'conversation':row['hash'],'turn':row['turn_idx'],'matching_snapshots':1,'references':[reference],'score':8+abs(row['rank']),'why':['Görünür konuşma içeriği eşleşmesi'],'match_count_meaning':'bounded_search_sample'}
    grouped[key]=item;items.append(item)
   sample['conversation_limit_reached']=len(rows)==120
  except sqlite3.OperationalError as error:sample['conversation_error']=str(error)[:180]
 if kind in ('all','file'):
  catalog=STORE.base/'file-catalog.sqlite'
  if catalog.exists():
   with closing(sqlite3.connect(catalog.resolve().as_uri()+'?mode=ro',uri=True,timeout=30)) as src:
    if DB and DB.exists():
     with closing(sqlite3.connect(DB,timeout=30)) as db:
      db.row_factory=sqlite3.Row
      try:
       rows=db.execute('SELECT r.path,r.chunk,i.version,i.status,bm25(file_text) rank FROM file_text JOIN file_rows r ON r.fts_rowid=file_text.rowid JOIN indexed i ON i.path=r.path WHERE file_text MATCH ? ORDER BY rank LIMIT 60',(fts_query(words),)).fetchall()
       for row in rows:
        metadata=src.execute('SELECT root,status,version,modified FROM files WHERE path=?',(row['path'],)).fetchone()
        if not metadata or not in_scope(row['path'],metadata[0]) or metadata[1] not in ('text_indexed','partial_text') or metadata[2]!=row['version']:continue
        if status and metadata[1]!=status:continue
        if not date_filter(metadata[3],after,before):continue
        if project and project!='Tümü' and normalized(project) not in normalized(row['path']):continue
        chunk=src.execute('SELECT text FROM chunks WHERE path=? AND chunk=?',(row['path'],row['chunk'])).fetchone()
        if not chunk:continue
        try:original=redact(zlib.decompress(chunk[0]).decode('utf-8'))
        except (ValueError,zlib.error,UnicodeError):continue
        items.append({'kind':'file','id':row['path']+':'+str(row['chunk']),'title':PureWindowsPath(row['path']).name,'preview':preview(original,words),'path':row['path'],'chunk':row['chunk'],'file_status':metadata[1],'score':7+abs(row['rank']),'why':['Dosyanın indekslenmiş metninde eşleşme']})
       sample['file_text_limit_reached']=len(rows)==60
      except sqlite3.OperationalError as error:sample['file_error']=str(error)[:180]
    if DB and DB.exists():
     with closing(sqlite3.connect(DB,timeout=30)) as db:
      matches=0
      try:
       named=db.execute('SELECT r.path,r.version FROM file_names JOIN name_rows r ON r.fts_rowid=file_names.rowid WHERE file_names MATCH ? ORDER BY bm25(file_names) LIMIT 120',(fts_query(words),)).fetchall()
       for path,version in named:
        metadata=src.execute('SELECT root,size,status,detail,modified,version FROM files WHERE path=?',(path,)).fetchone()
        if not metadata:continue
        root,size,file_status,detail,modified,current_version=metadata
        if file_status=='excluded_technical' or current_version!=version or not in_scope(path,root) or not date_filter(modified,after,before) or any(item.get('path')==path for item in items):continue
        if status and file_status!=status:continue
        if project and project!='Tümü' and normalized(project) not in normalized(path):continue
        items.append({'kind':'file','id':path,'title':PureWindowsPath(path).name,'preview':detail,'path':path,'size':size,'file_status':file_status,'score':6,'metadata_only':file_status not in ('text_indexed','partial_text'),'why':['Dosya adı/yolu eşleşmesi']})
        matches+=1
        if matches==30:break
       sample['file_name_limit_reached']=matches==30 or len(named)==120
      except sqlite3.OperationalError as error:sample['file_names_error']=str(error)[:180]
 items.sort(key=lambda item:item['score'],reverse=True)
 return {'items':items[offset:offset+limit],'total':len(items),'offset':offset,'limit':limit,'query':q,'terms':words,'file_index':STATE.copy(),'mode':'keywords_and_scope','hasMore':offset+limit<len(items),'bounded':True,'total_meaning':'matches_in_bounded_search_sample','sampling':sample}
@router.get('/api/v2/search-status')
def search_status():return STATE.copy()
