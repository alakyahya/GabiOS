"""Small metadata views for the personal workspace; transcript bodies stay on demand."""
import json
import threading
from datetime import datetime, timezone
from fastapi import APIRouter

router=APIRouter();STORE=None
def setup(store,start_index=True):
 global STORE
 STORE=store
 with store.lock:
  store.db.executescript('''CREATE TABLE IF NOT EXISTS conversation_metadata(hash TEXT PRIMARY KEY,turn_count INTEGER NOT NULL,last_at TEXT,indexed_at TEXT);
  CREATE INDEX IF NOT EXISTS captures_hash_meta ON captures(hash);''')
  # Metadata of replaced snapshots is no longer reachable.
  store.db.execute('delete from conversation_metadata where hash not in (select hash from conversations)')
  store.db.commit()
 if start_index:threading.Thread(target=index_metadata,args=(store,),daemon=True,name='conversation-metadata').start()

def index_metadata(store,once=False):
 """Read only uncached snapshots one at a time; listing never parses bodies."""
 while True:
  try:
   with store.lock:
    rows=store.db.execute('select hash from conversations where hash not in (select hash from conversation_metadata) limit 40').fetchall()
   for row in rows:
    with store.lock:
     captured=store.db.execute('select messages from conversations where hash=?',(row['hash'],)).fetchone()
    if not captured:continue
    turns=json.loads(captured[0]);dated=[str(t.get('time','')) for t in turns if t.get('time')]
    last=max(dated,key=source_time) if dated else ''
    with store.lock:
     store.db.execute('insert or replace into conversation_metadata values(?,?,?,?)',(row['hash'],len(turns),last,datetime.now(timezone.utc).isoformat()))
     store.db.execute('delete from conversation_metadata where hash not in (select hash from conversations)');store.db.commit()
   if once:return
   if not rows:threading.Event().wait(30)
  except (ValueError,TypeError,RuntimeError):
   threading.Event().wait(30)
  except Exception:
   # Closed isolated stores and process shutdown must not resurrect the indexer.
   return

def source_time(value):
 try:
  numeric=float(value)
  return numeric/1000 if abs(numeric)>100_000_000_000 else numeric
 except (TypeError,ValueError):
  try:
   stamp=datetime.fromisoformat(str(value).replace('Z','+00:00'))
   if stamp.tzinfo is None:stamp=stamp.replace(tzinfo=timezone.utc)
   return stamp.timestamp()
  except (TypeError,ValueError,OverflowError):return float('-inf')

def iso(value):
 moment=source_time(value)
 if moment==float('-inf'):return ''
 try:return datetime.fromtimestamp(moment,tz=timezone.utc).isoformat()
 except (OverflowError,OSError,ValueError):return ''

@router.get('/api/conversation-list')
def conversation_list(query:str='',agent:str='',project:str='',offset:int=0,limit:int=30):
 from .day_summary import clean_title
 limit=max(1,min(limit,100));offset=max(0,offset)
 clause=' where (?="" or c.agent=?) and (?="" or c.project=?) and (?="" or c.title like ? or c.project like ? or c.cwd like ?)'
 like='%'+query+'%'
 params=(agent,agent,project,project,query,like,like,like)
 db=STORE.reader() if hasattr(STORE,'reader') else STORE.db
 rows=[dict(r) for r in db.execute('select c.hash,c.agent,c.session_id,c.title,c.cwd,c.created,c.project,c.turn_count,c.updated,c.complete,m.last_at from conversations c left join conversation_metadata m on m.hash=c.hash'+clause,params)]
 agents=[dict(r) for r in db.execute('select agent,count(*) count from conversations group by agent order by count desc')]
 # Native providers mix Unix seconds, milliseconds and ISO timestamps; normalize for the client.
 for row in rows:
  row['display_title']=clean_title(row['title']);row['started_at']=iso(row['created']);row['last_at']=iso(row['last_at']) or row['started_at']
 rows.sort(key=lambda row:row['last_at'] or '',reverse=True)
 return {'items':rows[offset:offset+limit],'total':len(rows),'offset':offset,'limit':limit,'agents':agents,'date_meaning':'last_message','selection':'one_current_snapshot_per_session'}

def conversation_captures(agent:str,session_id:str):
 with STORE.lock:
  rows=[dict(r) for r in STORE.db.execute('select hash,agent,session_id,title,created,project,turn_count,updated from conversations where agent=? and session_id=?',(agent,session_id))]
  for row in rows:
   row['captures']=[dict(r) for r in STORE.db.execute('select id,path,selector,duplicate_of,proof,updated from captures where hash=? order by updated desc',(row['hash'],))]
   row['previous_snapshots']=STORE.db.execute('select count(*) from conversation_aliases where target=?',(row['hash'],)).fetchone()[0]
 return {'items':rows,'total':len(rows),'selection':'one_current_snapshot_per_session','originals_preserved':True}

@router.get('/api/workspace')
def workspace():
 with STORE.lock:
  counts=[dict(r) for r in STORE.db.execute('select agent,count(*) conversations from conversations group by agent')]
  usage=[dict(r) for r in STORE.db.execute('select at,agent,project,budget,returned_tokens,note_ids from usage order by id desc limit 12')]
  events=[dict(r) for r in STORE.db.execute('select at,type,details from events order by id desc limit 35')]
 return {'agent_counts':counts,'usage':usage,'events':events,'personal_source_connections':[],'conversation_count':sum(r['conversations'] for r in counts)}
