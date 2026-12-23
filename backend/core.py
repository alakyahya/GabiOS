import json,sqlite3,threading,time,re,os,gzip,uuid,logging,zlib,math,struct,unicodedata,collections
from bisect import bisect_right
from itertools import groupby
from operator import is_,itemgetter
from pathlib import Path
from datetime import datetime,timezone
from zoneinfo import ZoneInfo
from .readcache import breathe,remember
from . import links
from .sources import asked,bare,discover,read_source,fingerprint,compact,digest,mended,title_of,typed
from .paths import home,VAULT as _VAULT

ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/'data';DATA.mkdir(exist_ok=True)
VAULT=_VAULT
ARCHIVE=VAULT.parent/'archive'/'conversations';ARCHIVE.mkdir(parents=True,exist_ok=True)
LOG=logging.getLogger('gabios')
ISTANBUL=ZoneInfo('Europe/Istanbul')
def now():return datetime.now(timezone.utc).isoformat()
# Each pattern with the beginnings its matches can have. Trying it only there takes microseconds; searching a page for all of it takes milliseconds.
KEYS=re.compile(r'\b(sk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{30,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{35}|xox[abposr]-[A-Za-z0-9-]{10,}|glpat-[A-Za-z0-9_-]{20,})\b')
KEY_MARKS=('sk-','ghp_','gho_','ghu_','ghs_','ghr_','github_pat_','AKIA','AIza','xox','glpat-')
ASSIGNED=re.compile(r'(?:password|passwd|secret|api[_-]?key|access[_-]?token|auth[_-]?token)\s*["\']?\s*[:=]\s*["\']?(?!\[anahtar )([^\s"\'<>]{8,})')
ASSIGN_MARKS=('password','passwd','secret','api_key','api-key','apikey','access_token','access-token','accesstoken','auth_token','auth-token','authtoken')
BEARER=re.compile(r'\bbearer\s+([a-z0-9._~+/-]{24,}=*)')
def _secrets(text,marks,pattern):
 for mark in marks:
  at=text.find(mark)
  while at>=0:
   found=pattern.match(text,at)
   if found:yield found.span(1)
   at=text.find(mark,found.end() if found else at+1)
def redact(text):
 """Hide keys and passwords."""
 text=str(text);low=text.replace('İ','i').casefold()
 if len(low)!=len(text):low=''.join(c.lower() if len(c.lower())==1 else c for c in text)  # a letter like ß became two; places must agree
 spans=sorted([*_secrets(text,KEY_MARKS,KEYS),*_secrets(low,('bearer',),BEARER),*_secrets(low,ASSIGN_MARKS,ASSIGNED)])
 if not spans:return text
 parts=[];done=0
 for start,end in spans:
  if start>=done:parts+=[text[done:start],'[anahtar gizlendi]']
  done=max(done,end)
 return ''.join(parts)+text[done:]
def project_was_named(n):
 """Whether a person or an agent said where this record belongs, rather than the conversation it was read from."""
 return bool(n.get('project_by')) or n.get('origin')=='agent_record'
ACCENTS=re.compile('['+''.join(chr(i) for i in range(0x10000) if unicodedata.combining(chr(i)))+']+')
def fold(text):
 """Case and accent folding that treats Turkish İ/ı, ç, ş, ğ, ö, ü like their plain letters."""
 text=str(text).casefold()
 return text if text.isascii() else ACCENTS.sub('',unicodedata.normalize('NFKD',text)).replace('ı','i')
def terms(text):return re.findall(r'\w+',fold(text))
GENERAL=('Genel','Genel tercihler','Kişisel') # what belongs to no project
FOLDER_BORN=('workspace_folder','derived_project_registry') # origins of the cards from the time when folders and records made projects
def name_key(name):
 """Two spellings of one name are equal in this form: "Night Train!", "night_train", "NightTrain"."""
 return ''.join(terms(str(name).replace('_',' ')))
def field_terms(text):
 """The folded text and the first five letters of its longer words."""
 folded=fold(text);return folded,{w[:5] for w in re.findall(r'\w+',folded) if len(w)>4}
def matches(word,field):
 """A query word matches inside the folded text, or shares its first five letters with a word of five or more,
 so Turkish suffixes ("veritabanını" / "veritabanı") and İ/ı/ç spellings do not hide a match."""
 text,beginnings=field
 return int(word in text or len(word)>4 and word[:5] in beginnings)
def source_time(value):
 """Seconds since 1970. Native providers mix Unix seconds, milliseconds and ISO timestamps."""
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
def began(created,turns):
 """When a conversation began, in seconds; 0 when nothing says it."""
 return next((moment for moment in map(source_time,(created,*(t.get('time') for t in turns))) if moment>0),0)
def last_message(turns):
 """The time of the latest message, as its source wrote it."""
 return max((str(t['time']) for t in turns if t.get('time')),key=source_time,default='')
def slug(text):return re.sub(r'[\\/:*?"<>|#]','-',text).strip()[:100] or 'Genel'
def eligible_candidate(text):
 if re.search(r'bu sefer|uyuyor olacağım|uyuyor olacam|şimdiden onay|işin bitince|kendini kapatma',text,re.I):return False
 if re.search(r'^\s*(?:```|//|<|Ek talimatlar:|ZORUNLU STİL)',text,re.I):return False
 return bool(re.search(r'olmalı|olsun|yap(?:ma|malı|alım|acağız|acaksın|abilirsin)?\b|kullan|kaydet|unutma|koru|istiyorum|istemiyorum|çalış|üret|sor\b|dokunma|çıkma|cevap|sakla|planla|tutmalı|tutalım|gerek',text,re.I))

def source_key(s):
 """Evidence identity across snapshots: agent session and exact quote, not snapshot hash."""
 if s.get('session_id') and s.get('quote'):return ('quote',s.get('agent',''),s['session_id'],s['quote'])
 return ('raw',compact(s))
class Conflict(Exception):pass
def _moment(value):
 if not value:return None
 result=datetime.fromisoformat(str(value).replace('Z','+00:00'))
 return result.replace(tzinfo=timezone.utc) if result.tzinfo is None else result
def validity(n,at=None):
 """An approved record can be historical or scheduled without entering current context."""
 moment=at or datetime.now(timezone.utc)
 try:
  start=_moment(n.get('valid_from'));end=_moment(n.get('valid_until'))
  if start and start>moment:return 'scheduled'
  if end and end<=moment:return 'expired'
 except (ValueError,TypeError):return 'invalid_date'
 return 'current'
def next_validity(n,at):
 """When the validity of a record changes next, or None."""
 try:return min((m.timestamp() for m in (_moment(n.get('valid_from')),_moment(n.get('valid_until'))) if m and m>at),default=None)
 except (ValueError,TypeError):return None

class Connection(sqlite3.Connection):
 """The one connection that writes. The store hears about changes after their commit, so whoever sees a new count also reads the new rows."""
 store=None
 def commit(self):
  super().commit()
  if self.store:self.store._settled()
 def rollback(self):
  super().rollback()
  if self.store:self.store._touched.clear()
 def executescript(self,sql):
  result=super().executescript(sql)
  if self.store:self.store._settled()
  return result
 def __exit__(self,kind,value,trace):
  self.commit() if kind is None else self.rollback()
  return False
class Rows:
 """One table as Python objects that every reader shares. After a commit only the rows it touched are read again."""
 def __init__(self,store,table,key,sql,build):
  self.store=store;self.table=table;self.key=key;self.sql=sql;self.build=build
  self.kept={};self.items=();self.version=None;self.guard=threading.Lock()
  self.stale=None;self._noting=threading.Lock()  # stale: the keys to read again; None means all of them
 def touch(self,keys):
  with self._noting:
   if self.stale is not None:self.stale|=set(keys)
 def get(self):
  if self.store.versions.get(self.table,self.store.born)==self.version:return self.items
  with self.guard:
   # The count is read first: a commit during the read leaves it behind, and the next caller reads those rows.
   version=self.store.versions.get(self.table,self.store.born)
   if version==self.version:return self.items
   with self._noting:stale,self.stale=self.stale,set()
   try:self.read(stale)
   except BaseException:
    with self._noting:self.stale=None
    raise
   self.items=tuple(self.kept.values());self.version=version;return self.items
 def read(self,stale):
  db=self.store.reader()
  if stale is None or len(stale)>400:self.kept={r[self.key]:self.build(r) for r in db.execute(self.sql)};return
  if not stale:return
  found={r[self.key]:self.build(r) for r in db.execute(f"{self.sql} where {self.key} in ({','.join('?'*len(stale))})",tuple(stale))}
  for key in stale-found.keys():self.kept.pop(key,None)
  self.kept.update(found)
class Note(dict):
 """A record as readers share it; `words` holds its search terms once somebody asked for them."""
 __slots__=('words',)
class Records(Rows):
 """The records. A validity window that opens or closes counts as a change of its record."""
 due=None;moments={}
 def read(self,stale):
  super().read(stale);at=datetime.now(timezone.utc)
  moments={key:next_validity(n,at) for key,n in self.kept.items() if n.get('valid_from') or n.get('valid_until')}
  self.moments={key:moment for key,moment in moments.items() if moment};self.due=min(self.moments.values(),default=None)
 def tick(self):
  now=time.time()
  if self.due is None or now<self.due:return
  self.due=None;self.touch(key for key,moment in self.moments.items() if moment<=now);self.store.changed(self.table)
PIECE=32_000
def pack(turns,stored=b'',same=0):
 """The messages of a conversation as they are stored. They are compressed in pieces, so that one message can be read without the others:
 the number of pieces, for each piece the turn it ends before and its length, then the pieces. When a conversation grew, the pieces of
 its earlier state (`stored`, whose first `same` messages did not change) go on as they are; only the last one was not full yet."""
 pieces=[(end,data) for end,data in list(_pieces(stored))[:-1] if end<=same] if same and isinstance(stored,bytes) else []
 first=pieces[-1][0] if pieces else 0;size=0
 for end,t in enumerate(turns[first:],first+1):
  size+=len(t.get('text') or '')+150
  if size>=PIECE or end==len(turns):
   pieces.append((end,zlib.compress(compact(turns[first:end]).encode('utf-8'),6)));first,size=end,0
 return struct.pack(f'<I{2*len(pieces)}I',len(pieces),*(n for end,data in pieces for n in (end,len(data))))+b''.join(data for _,data in pieces)
def _pieces(stored):
 count,=struct.unpack_from('<I',stored);numbers=struct.unpack_from(f'<{2*count}I',stored,4);at=4+8*count
 for end,length in zip(numbers[::2],numbers[1::2]):yield end,stored[at:at+length];at+=length
def unpack(stored):
 """Every message of a conversation. Older rows hold them as JSON text."""
 if not isinstance(stored,bytes):return json.loads(stored or '[]')
 return [t for _,data in _pieces(stored) for t in json.loads(zlib.decompress(data))]
def unpack_some(stored,wanted):
 """The messages with these numbers, each with its number. Only the pieces they are in are opened."""
 if not isinstance(stored,bytes):yield from ((i,t) for i,t in enumerate(unpack(stored)) if i in wanted);return
 first=0
 for end,data in _pieces(stored):
  here=[i for i in wanted if first<=i<end]
  if here:turns=json.loads(zlib.decompress(data));yield from ((i,turns[i-first]) for i in here)
  first=end
def unpack_one(stored,index):
 """One message, or None when there is none with this number."""
 return next((t for _,t in unpack_some(stored,(index,))),None)
MESSAGES='pieces '+digest(compact([PIECE,*(p.pattern for p in (KEYS,ASSIGNED,BEARER))]))[:16]  # the form messages are stored in, and what is hidden in them
# The messages come last: whatever stands behind them could only be read by walking through all their pages.
CONVERSATION_COLUMNS="""hash TEXT PRIMARY KEY,agent TEXT,session_id TEXT,title TEXT,cwd TEXT,created TEXT,archive_path TEXT,project TEXT DEFAULT '',complete INTEGER DEFAULT 1,
 turn_count INTEGER DEFAULT 0,capture_id TEXT DEFAULT '',updated TEXT DEFAULT '',last_at TEXT DEFAULT '',messages TEXT,UNIQUE(agent,session_id)"""
# Large provenance arrays stay in SQLite; readers get the counts and the first two sources.
LEAN_NOTE="""select id,json_remove(data,'$.sources','$.history','$.quote','$.content_key') as data,
 coalesce(json_array_length(data,'$.sources'),0) sources_total,coalesce(json_array_length(data,'$.history'),0) history_total,
 json_extract(data,'$.sources[0]') s0,json_extract(data,'$.sources[1]') s1 from notes"""
def lean_note(row):
 n=Note(json.loads(row['data']));n['sources_total']=row['sources_total'];n['history_total']=row['history_total']
 n['sources']=[{k:v for k,v in json.loads(row[key]).items() if k not in ('quote','text')} for key in ('s0','s1') if row[key]]
 n['history']=[];n['validity']=validity(n);return n
# Titles can be whole prompts; lists need only their beginning.
SESSION_ROW=f'''select hash,c.agent,c.session_id,c.project,substr(title,1,160) title,created,last_at,turn_count,updated,complete,{links.HELD}
 from conversations c left join conversation_links l on l.agent=c.agent and l.session_id=c.session_id'''
def session_row(row):
 item=dict(row);item['started_at']=iso(item.pop('created'));item['last_at']=iso(item['last_at']) or item['started_at'];return item
def _copy(value):
 if isinstance(value,dict):return {k:_copy(v) for k,v in value.items()}
 return [_copy(v) for v in value] if isinstance(value,list) else value
class Store:
 def __init__(self,base=DATA,vault=VAULT):
  self.base=Path(base);self.base.mkdir(parents=True,exist_ok=True);self.vault=Path(vault);self.vault.mkdir(parents=True,exist_ok=True)
  self.lock=threading.RLock();self.status={'phase':'hazırlanıyor','running':False,'sources_total':0,'sources_done':0,'conversations':0,'duplicates':0,'errors':0,'last_scan':None,'agent_counts':{},'roots':[]}
  self.archive=ARCHIVE if self.base==DATA else self.base/'source-archive';self.archive.mkdir(parents=True,exist_ok=True);self.candidate_map=None;self.evidence=None
  # Change counts start at the clock: they keep growing over a restart, so an open page can go on comparing them.
  self.born=int(time.time()*1000);self.revision=0;self.versions={};self.listeners=set();self._mine=threading.local();self._readers=[];self._touched={};self._counting=threading.Lock()
  self.views={'notes':Records(self,'notes','id',LEAN_NOTE,lean_note),'conversations':Rows(self,'conversations','hash',SESSION_ROW,session_row)}
  self.db=sqlite3.connect(self.base/'gabios.sqlite',check_same_thread=False,timeout=30,factory=Connection);self.db.row_factory=sqlite3.Row;self.db.store=self
  legacy=self.db.execute("select 1 from pragma_table_info('conversations') where name='canonical'").fetchone()
  if legacy:raise RuntimeError('gabios.sqlite eski anlık görüntü şemasında. Servis kapalıyken scripts/compact_storage.py çalıştırın.')
  self.db.executescript('''PRAGMA journal_mode=WAL;PRAGMA journal_size_limit=67108864;PRAGMA synchronous=NORMAL;PRAGMA recursive_triggers=ON;
  CREATE TABLE IF NOT EXISTS conversations('''+CONVERSATION_COLUMNS+''');
  CREATE TABLE IF NOT EXISTS conversation_aliases(hash TEXT PRIMARY KEY,target TEXT NOT NULL);
  CREATE INDEX IF NOT EXISTS conversation_aliases_target ON conversation_aliases(target);
  CREATE TABLE IF NOT EXISTS captures(id TEXT PRIMARY KEY,path TEXT,selector TEXT,hash TEXT,duplicate_of TEXT,proof TEXT,updated TEXT,UNIQUE(path,selector));
  CREATE TABLE IF NOT EXISTS source_files(path TEXT PRIMARY KEY,fingerprint TEXT,status TEXT,error TEXT,conversations INTEGER,updated TEXT);
  CREATE TABLE IF NOT EXISTS notes(id TEXT PRIMARY KEY,data TEXT,content_key TEXT UNIQUE);
  CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT);
  CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY,hash TEXT);
  CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY,at TEXT,type TEXT,details TEXT);
  CREATE TABLE IF NOT EXISTS usage(id INTEGER PRIMARY KEY,at TEXT,agent TEXT,query TEXT,project TEXT,budget INTEGER,returned_tokens INTEGER,note_ids TEXT);
  '''+links.TABLE+''';
  DROP TABLE IF EXISTS note_search;DROP TABLE IF EXISTS history_search;DROP TABLE IF EXISTS history_indexed;DROP TABLE IF EXISTS project_folders;
  CREATE VIRTUAL TABLE IF NOT EXISTS history USING fts5(title,text,content='',contentless_delete=1,tokenize="unicode61 categories 'L* N*'");
  CREATE TABLE IF NOT EXISTS history_blocks(first INTEGER PRIMARY KEY,hash TEXT NOT NULL,turn INTEGER NOT NULL,count INTEGER NOT NULL);
  CREATE INDEX IF NOT EXISTS history_blocks_hash ON history_blocks(hash);
  CREATE TABLE IF NOT EXISTS note_revisions(note_id TEXT,revision INTEGER,data BLOB,at TEXT,actor TEXT,title TEXT,status TEXT,PRIMARY KEY(note_id,revision));
  CREATE TABLE IF NOT EXISTS relationships(id TEXT PRIMARY KEY,from_id TEXT,to_id TEXT,type TEXT,explanation TEXT,created TEXT,updated TEXT,UNIQUE(from_id,to_id,type));
  CREATE INDEX IF NOT EXISTS relationships_from ON relationships(from_id);
  CREATE INDEX IF NOT EXISTS relationships_to ON relationships(to_id);
  CREATE INDEX IF NOT EXISTS events_type ON events(type);
  CREATE INDEX IF NOT EXISTS captures_hash_meta ON captures(hash);
  ''')
  self.db.commit()
  if 'last_at' not in {r[1] for r in self.db.execute('pragma table_info(conversations)')}:self._move_messages_last()
  if self.meta('messages')!=MESSAGES:self._store_messages()
  if not self.meta('archived'):self.meta('archived',now())
  self.db.create_function('gabios_changed',-1,self._changed)
  for table,view in self.views.items():self.watch(table,view.key)
  for table in ('relationships','events','usage','source_files'):self.watch(table)
  # Who held a conversation belongs to its row for the readers, but stands in another table.
  for op in ('insert','update of held,said,name,opening'):
   self.db.execute(f"create temp trigger if not exists watch_links_{op[:6]} after {op} on main.conversation_links begin select gabios_changed('conversations',(select hash from main.conversations where agent=new.agent and session_id=new.session_id)); end")
  self._paths=set();self._dirty=True;self._vault_seen={};self._last_maintenance=0;self.tended=None;self._pages_known={};self._written={}
 def _move_messages_last(self):
  """Older databases had the messages in the middle of the row, and the time of the last one in a table of its own."""
  dated=self.db.execute("select 1 from sqlite_master where name='conversation_metadata'").fetchone()
  last="coalesce((select m.last_at from conversation_metadata m where m.hash=c.hash),'?')" if dated else "'?'"
  columns='hash,agent,session_id,title,cwd,created,archive_path,project,complete,turn_count,capture_id,updated,messages'
  self.db.execute('begin');self.db.execute('create table conversations_new('+CONVERSATION_COLUMNS+')')
  self.db.execute(f'insert into conversations_new({columns},last_at) select {columns},{last} from conversations c order by rowid')
  for (sha,) in self.db.execute("select hash from conversations_new where last_at='?'").fetchall():
   turns=json.loads(self.db.execute('select messages from conversations_new where hash=?',(sha,)).fetchone()[0] or '[]')
   self.db.execute('update conversations_new set last_at=? where hash=?',(last_message(turns),sha))
  self.db.execute('drop table conversations');self.db.execute('alter table conversations_new rename to conversations');self.db.execute('drop table if exists conversation_metadata');self.db.commit()
 def _store_messages(self):
  """Bring every conversation to the form of MESSAGES. Whoever reads one can then rely on it: secrets are hidden already."""
  for (sha,) in self.db.execute('select hash from conversations').fetchall():
   turns=unpack(self.db.execute('select messages from conversations where hash=?',(sha,)).fetchone()[0])
   self.db.execute('update conversations set messages=? where hash=?',(pack([{**t,'text':redact(t['text'])} for t in turns]),sha))
  self.db.commit();self.meta('messages',MESSAGES)
 def _changed(self,table,*keys):self._touched.setdefault(table,set()).update(keys)
 def _settled(self):
  """After a commit: tell the views which rows moved, then count the change."""
  if not self._touched:return
  touched,self._touched=self._touched,{}
  for table,keys in touched.items():
   if table in self.views:self.views[table].touch(keys)
  self.changed(*touched)
 def changed(self,*names):
  """Count a change. Names are tables, or what a part of GabiOS keeps outside them ('calendar', 'catalog', 'films' ...)."""
  with self._counting:
   for name in names:self.versions[name]=self.versions.get(name,self.born)+1
   self.revision+=1
  self.wake()
 def wake(self):
  """Something may have changed: whoever listens (open pages, the calendar) looks for itself."""
  for listener in tuple(self.listeners):listener()
 def version(self,name):
  """An answer is current as long as the counts behind it stay the same. '@day' moves at midnight."""
  if name=='@day':return datetime.now(ISTANBUL).toordinal()
  if name=='notes':self.views['notes'].tick()
  return self.versions.get(name,self.born)
 def watch(self,table,key=None):
  """Count the commits that change a table; with its key column, a view also learns which rows moved. Every write uses this connection."""
  for op,rows in (('insert',('new',)),('update',('old','new')),('delete',('old',))):
   keys=''.join(f',{row}.{key}' for row in rows) if key else ''
   self.db.execute(f"create temp trigger if not exists watch_{table}_{op} after {op} on main.{table} begin select gabios_changed('{table}'{keys}); end")
 def meta(self,key,value=None):
  """A small fact that outlives a restart; with a value, it is written."""
  if value is None:
   row=self.db.execute('select value from meta where key=?',(key,)).fetchone();return row[0] if row else None
  with self.lock:self.db.execute('insert or replace into meta values(?,?)',(key,value));self.db.commit()
 def project_name(self,name):
  """What the project of this name is called now, or None when there is none. Cards answer to their id and to the names their project
  had before, too; one that only a folder made is no project as long as nobody has spoken of it."""
  def names():
   cards=[(n['id'],n['title'],n.get('properties') or {}) for n in self.records() if n.get('entity_type')=='project']
   cards=[(id,title,card.get('aliases') or ()) for id,title,card in cards if not card.get('dismissed') and card.get('origin') not in FOLDER_BORN]
   return {**{name_key(alias):title for _,title,aliases in cards for alias in aliases},**{name_key(name):title for id,title,_ in cards for name in (id,title)}}
  return remember(self,'project-names',('notes',),names).get(name_key(name))
 def project_called(self,name):
  """The project somebody means by this name: what it is called, what it was called, or the folder it is worked on in."""
  name=str(name).strip()[:120]
  return name if name in ('','Tümü',*GENERAL) else self.project_name(name) or links.evidence(self).called(name) or name
 def follow_conversations(self,only=''):
  """What was read out of a conversation belongs where the conversation belongs. Where a person or an agent filed it, it stays, as long as
  there is a project of that name. A name from before gives way to the present one."""
  # A conversation nobody could place yet says nothing.
  projects=dict(self.db.execute('select c.hash,l.project from conversations c join conversation_links l using(agent,session_id) where l.project is not null').fetchall())
  cited=collections.defaultdict(list)
  for id,sha in self.db.execute("select n.id,e.value->>'$.conversation' from notes n,json_each(n.data,'$.sources') e"):
   if sha:cited[id].append(sha)
  before=list({sha for found in cited.values() for sha in found if sha not in projects});now_={}
  for i in range(0,len(before),900):now_.update(self.db.execute(f"select hash,target from conversation_aliases where hash in ({','.join('?'*len(before[i:i+900]))})",before[i:i+900]).fetchall())
  called={}
  for n in self.records():
   found=[now_.get(sha,sha) for sha in cited.get(n['id'],())]
   if n.get('entity_type')=='project' or only and only not in found:continue
   known=self.project_name(n['project']);votes=collections.Counter(projects[sha] or 'Genel' for sha in found if sha in projects);filed=project_was_named(n) and (known or n['project'] in GENERAL)
   if n['project'] not in called:called[n['project']]=self.project_called(n['project'])
   home=called[n['project']] if filed or not votes or n.get('entity_type') else max(votes,key=lambda name:(name!='Genel',votes[name],name==known))
   if home!=n['project']:self.refile(self.note(n['id']),home)
  self.db.commit();self.candidate_map=None
 def refile(self,n,project):
  """Keep a record under another name because its project or its conversation is called differently now, not because somebody filed it there."""
  if n.get('scope')==n['project']:n['scope']=project
  n['project']=project;n['revision']=n.get('revision',1)+1;n['_revision_actor']='GabiOS proje düzeltmesi';self._index_note(n);self._dirty=True
 def event(self,type,details):
  with self.lock:self.db.execute('insert into events(at,type,details) values(?,?,?)',(now(),type,compact(details)));self.db.commit()
  if type.startswith('workspace_'):self.changed('workspace_events')
 def maintenance(self,keep_revisions=40,keep_scan_events=300,keep_events=2000,keep_usage=5000,keep_note_revisions=100):
  """Bounded growth: prune generated history, then return WAL pages to the OS.
  Every table that grows with use has a ceiling; the newest rows always stay, and the ceilings sit well above
  what restore and undo read (notes keep their newest 100 revisions; steward decisions are never pruned)."""
  self._write_archives()
  with self.lock:
   for kind in ('scan_finished','memory_imported','ollama_turn'):
    self.db.execute('delete from events where type=? and id not in (select id from events where type=? order by id desc limit ?)',(kind,kind,keep_scan_events))
   for (kind,) in self.db.execute('select type from events group by type having count(*)>?',(keep_events,)).fetchall():
    self.db.execute('delete from events where type=? and id not in (select id from events where type=? order by id desc limit ?)',(kind,kind,keep_events))
   self.db.execute('delete from usage where id not in (select id from usage order by id desc limit ?)',(keep_usage,))
   for (note_id,) in self.db.execute('select note_id from note_revisions group by note_id having count(*)>?',(keep_note_revisions,)).fetchall():
    self.db.execute('delete from note_revisions where note_id=? and revision not in (select revision from note_revisions where note_id=? order by revision desc limit ?)',(note_id,note_id,keep_note_revisions))
   self.db.commit()
   backup=self.base/'vault-revisions';removed=0
   if backup.is_dir():
    groups={}
    for f in backup.glob('*.md.gz'):groups.setdefault(f.name.rsplit('-',1)[0],[]).append(f)
    for files in groups.values():
     files.sort(key=lambda f:f.stat().st_mtime,reverse=True)
     for f in files[keep_revisions:]:f.unlink(missing_ok=True);removed+=1
   self.db.execute("insert into history(history,rank) values('merge',500)");self.db.commit()
   pages,free,size=(self.db.execute('pragma '+name).fetchone()[0] for name in ('page_count','freelist_count','page_size'))
   if free*4>pages and free*size>20_000_000:self.db.execute('vacuum')  # SQLite keeps the space of deleted rows
   self.db.execute('pragma wal_checkpoint(TRUNCATE)');self.db.execute('pragma optimize')
   self._last_maintenance=time.monotonic()
   return {'revisions_removed':removed}
 def _write_archives(self):
  """A copy outside the database of every conversation that changed since the last time, and of those whose copy is gone. Nobody waits for it."""
  with self.lock:
   self.archive.mkdir(parents=True,exist_ok=True);until=now();since=self.meta('archived');there=set(os.listdir(self.archive))
   due=[r['hash'] for r in self.db.execute('select hash,updated,archive_path from conversations') if r['updated']>since or os.path.basename(r['archive_path']) not in there]
  db=self.reader();part=self.archive/'part'
  for sha in due:
   r=db.execute('select c.*,p.path,p.selector from conversations c left join captures p on p.id=c.capture_id where c.hash=?',(sha,)).fetchone()
   if not r:continue  # it went on meanwhile, and is due the next time
   with gzip.open(part,'wt',encoding='utf-8',compresslevel=6) as f:
    f.write(json.dumps({**{k:r[k] for k in ('agent','title','cwd','created','project')},'id':r['session_id'],'complete':bool(r['complete']),'source_path':r['path'],'selector':r['selector'],'turns':unpack(r['messages'])},ensure_ascii=False))
   os.replace(part,self.archive/os.path.basename(r['archive_path']));breathe()
  self.meta('archived',until)
 def all_notes(self):
  with self.lock:return [json.loads(r[0]) for r in self.db.execute('select data from notes')]
 def reader(self,name='gabios.sqlite'):
  """This thread's read-only connection to one of the databases: interface reads never wait for whoever writes."""
  mine=self._mine.__dict__;db=mine.get(name)
  if db is None:
   db=mine[name]=sqlite3.connect((self.base/name).resolve().as_uri()+'?mode=ro',uri=True,check_same_thread=False,timeout=30);db.row_factory=sqlite3.Row
   db.execute('pragma cache_size=-400')  # KB for each of up to 25 connections: Windows keeps the file in memory anyway
   self._readers.append(db)
  return db
 def close(self):
  for db in self._readers:db.close()
  self.db.close()
 def records(self,archived=True):
  """Every record without its heavy evidence, shared by all readers: never change what this returns."""
  self.version('notes');items=self.views['notes'].get()
  return items if archived else [n for n in items if not n.get('superseded_by') and not n.get('excluded_curation')]
 def sessions(self):
  """One small shared row per conversation; the messages stay in the database."""
  return self.views['conversations'].get()
 def summary_notes(self,include_archived=True):
  """The records as copies a caller may change."""
  return [_copy(n) for n in self.records(include_archived)]
 def note(self,id):
  with self.lock:r=self.db.execute('select data from notes where id=?',(id,)).fetchone()
  if not r:raise KeyError(id)
  return json.loads(r[0])
 def _index_note(self,n):
  old=self.db.execute('select data from notes where id=?',(n['id'],)).fetchone()
  if old:self._snapshot_note(json.loads(old[0]),'baseline')
  self.db.execute('insert into notes(id,data,content_key) values(?,?,?) on conflict(id) do update set data=excluded.data',(n['id'],compact(n),n.get('content_key')))
  self._snapshot_note(n,n.get('_revision_actor','import'))
 def _snapshot_note(self,n,actor):
  self.db.execute('insert into note_revisions values(?,?,?,?,?,?,?) on conflict(note_id,revision) do update set data=excluded.data,title=excluded.title,status=excluded.status',
   (n['id'],n.get('revision',1),zlib.compress(compact(n).encode('utf-8')),n.get('updatedAt') or n.get('date') or now(),actor,n.get('title',''),n.get('status','Taslak')))
 def _shelf(self,n):
  # A card that is no project any more must not look like one in the vault either.
  if n.get('superseded_by') or n.get('excluded_curation') or n.get('entity_type')=='project' and (n.get('properties') or {}).get('dismissed'):return 'archive'
  return 'review' if n.get('status')=='İncelemede' else 'project'
 def _note_path(self,n):
  shelf=self._shelf(n)
  known=self._pages_known.get((shelf,n['project']))
  if known:return known
  name=slug(n['project'])+'.md'
  if shelf=='archive':path=self.vault.parent/'archive'/'memory-records'/name
  elif shelf=='review':path=self.vault/'İnceleme'/name
  else:path=self.vault/'Genel Tercihler.md' if n['project'] in ('Genel','Genel tercihler') else self.vault/'Projeler'/name
  self._pages_known[(shelf,n['project'])]=path;return path
 def _pages(self):
  """The records of every Markdown page."""
  pages={}
  for n in self.records():pages.setdefault(self._note_path(n),[]).append(n)
  return pages
 def put_note(self,n,expected=None,write=True,actor='user'):
  """Keep a record. With `write` off its page waits for the next flush(), so that many changes write every page once."""
  with self.lock:
   self.import_vault()
   existing=self.db.execute('select data from notes where id=?',(n.get('id',''),)).fetchone()
   old=json.loads(existing[0]) if existing else None
   if old and expected is not None and old.get('revision',1)!=expected:raise Conflict('Kayıt başka bir yerde değişti. Yeni içeriği okuyup tekrar kaydedin.')
   n={**(old or {}),**n};n.setdefault('id','MEM-'+uuid.uuid4().hex[:12]);n.setdefault('project','Genel');n['project']=n['project'] if n.get('entity_type')=='project' else self.project_called(n['project']);n.setdefault('kind','Not');n.setdefault('status','Taslak');n.setdefault('relatedIds',[]);n.setdefault('tags',[]);n.setdefault('sources',[]);n.setdefault('history',[]);n.setdefault('scope',n['project']);n.setdefault('source','GabiOS');n.setdefault('quote','');n.setdefault('why','Sonraki çalışmada kullanılacak bağlam.');n.setdefault('color',{'Genel tercihler':'purple'}.get(n['project'],'green'));n['revision']=(old.get('revision',0) if old else 0)+1;n['updatedAt']=now();n['date']=n['updatedAt'];n['body']=redact(n['body']);n['title']=redact(n['title']).replace('\n',' ')[:180]
   for key in ('valid_from','valid_until'):
    if n.get(key):
     try:datetime.fromisoformat(str(n[key]).replace('Z','+00:00'))
     except (TypeError,ValueError):raise ValueError(key+' geçerli bir ISO tarihi olmalı.')
   if n.get('valid_from') and n.get('valid_until'):
    start=datetime.fromisoformat(str(n['valid_from']).replace('Z','+00:00'));end=datetime.fromisoformat(str(n['valid_until']).replace('Z','+00:00'))
    start=start.replace(tzinfo=timezone.utc) if start.tzinfo is None else start;end=end.replace(tzinfo=timezone.utc) if end.tzinfo is None else end
    if end<=start:raise ValueError('valid_until, valid_from tarihinden sonra olmalı.')
   n['_revision_actor']=str(actor)[:120]
   if old and n['project']!=old['project']:
    n['project_by']=n['_revision_actor']
    if n.get('scope')==old['project']:n['scope']=n['project']
   if not old:n.setdefault('createdAt',n['updatedAt'])
   if not n.get('entity_type') and not n.get('evidence_class'):
    n['evidence_class']='human_decision' if n.get('reviewed_by')=='explicit_user_evidence' else 'historical_candidate' if n.get('origin')=='history_candidate' else 'human_note' if actor=='user' else 'agent_interpretation'
   if actor=='user' and n['status']=='Geçerli' and (not old or old.get('status')!='Geçerli'):n['reviewed_by']='user'
   self._index_note(n);self.db.commit()
   if write:
    paths={self._note_path(n)}
    if old:paths.add(self._note_path(old))
    try:
     pages=self._pages()
     for path in paths:self.write_project_file(path,pages.get(path,[]))
    except Conflict:
     if old:self._index_note(old)
     else:self.db.execute('delete from notes where id=?',(n['id'],))
     self.db.execute('delete from note_revisions where note_id=? and revision=?',(n['id'],n['revision']))
     self.db.commit();self.import_vault();raise
    self.write_index()
   else:self._dirty=True
   self.event('note_updated',{'id':n['id'],'actor':actor,'revision':n['revision']});return n
 def write_project_file(self,path,notes):
  if not notes and path.exists() and self.vault.resolve() in path.resolve().parents:
   original=path.read_text(encoding='utf-8')
   if original.startswith('---\ngabios_managed: true'):
    import shutil
    archive=self.vault.parent/'archive'/'retired-generated-project-pages';archive.mkdir(parents=True,exist_ok=True);target=archive/(path.stem+'-'+digest(original)[:10]+'.md')
    if archive.resolve() not in target.resolve().parents:raise RuntimeError('Invalid managed page archive target')
    if target.exists():target=archive/(path.stem+'-'+uuid.uuid4().hex[:10]+'.md')
    shutil.move(path,target);self.db.execute('delete from files where path=?',(str(path),));self.db.commit();return
  title=path.stem;text=f'---\ngabios_managed: true\nproject: {json.dumps(title,ensure_ascii=False)}\n---\n\n# {title}\n\n'
  if path.parent.name=='İnceleme':text+='Bu kayıtlar geçmişten çıkarılan adaylardır; geçerli karar olarak kullanılmaz.\n\n'
  else:text+='Kaynaklı çalışma hafızası. Bir kaydın metnini aşağıdaki içerik bölümünde düzenleyebilirsin.\n\n'
  for n in sorted(notes,key=lambda n:(n.get('status')!='Geçerli',n['title'])):
   # Derived counters stay out of Markdown; otherwise every new source rewrites the page.
   meta={k:v for k,v in n.items() if k not in ('body','title','content_key','sources','history','quote','validity','_revision_actor','sources_total','history_total')};meta['omitted_fields']=['sources','history','quote']
   text+='<!-- gabios:record '+compact(meta).replace('-->','--\\u003e')+' -->\n## '+n['title']+'\n\n'
   text+=f'**Durum:** {n["status"]} · **Tür:** {n["kind"]} · **Kapsam:** {n.get("scope",title)}\n\n'
   text+='<!-- gabios:body -->\n'+n['body']+'\n<!-- /gabios:body -->\n\n'
   text+='**Kaynak:** '+n.get('source','GabiOS')+'\n\n<!-- /gabios:record -->\n\n'
  known=self.db.execute('select hash from files where path=?',(str(path),)).fetchone()
  if known and known[0]==digest(text) and path.exists():return
  self._atomic(path,text,expected=known[0] if known else None);self.db.execute('insert or replace into files values(?,?)',(str(path),digest(text)));self.db.commit()
 def _atomic(self,path,text,expected=None):
  path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
  existed=path.exists();baseline=expected
  if path.exists():
   original=path.read_text(encoding='utf-8');sha=digest(original)
   if expected is not None and expected!=sha:raise Conflict('Markdown dosyası yazma sırasında değişti; yeni içerik korunuyor.')
   if baseline is None:baseline=sha
   backup=self.base/'vault-revisions';backup.mkdir(exist_ok=True);snapshot=backup/(slug(path.stem)+'-'+sha[:16]+'.md.gz')
   if not snapshot.exists():
    with gzip.open(snapshot,'wt',encoding='utf-8') as f:f.write(original)
  temp=path.with_suffix(path.suffix+'.'+uuid.uuid4().hex[:8]+'.tmp');temp.write_text(text,encoding='utf-8')
  delays=(.04,.08,.16,.24)
  try:
   for attempt in range(len(delays)+1):
    # Windows readers can briefly deny rename/delete sharing. Recheck content on
    # every attempt so a concurrent Obsidian edit can never be overwritten.
    try:
     exists=path.exists()
     if exists!=existed or exists and baseline is not None and digest(path.read_text(encoding='utf-8'))!=baseline:raise Conflict('Eş zamanlı Markdown değişikliği korundu.')
     os.replace(temp,path);return
    except PermissionError as error:
     if attempt==len(delays):raise Conflict('Markdown dosyası kısa denemelerden sonra hâlâ kilitli; mevcut içerik korunuyor.') from error
     time.sleep(delays[attempt])
  finally:
   # Only this operation's generated temporary file is eligible for cleanup.
   if temp.exists():temp.unlink()
 def write_index(self):
  on={shelf:sorted({n['project'] for n in self.records() if self._shelf(n)==shelf}) for shelf in ('project','review')}
  text='# GabiOS ortak hafızası\n\nGeçerli kararları proje bağlamında oku. İnceleme kayıtları kesin bilgi değildir.\n\n'
  text+='- [[Genel Tercihler|Genel tercihler]]\n'
  for p in on['project']:
   if p not in ('Genel','Genel tercihler'):text+=f'- [[Projeler/{slug(p)}|{p}]]\n'
  text+='\n## İnceleme\n\n'
  for p in on['review']:text+=f'- [[İnceleme/{slug(p)}|{p}]]\n'
  text+='\n## Arayüz\n\n[GabiOS’u aç](http://127.0.0.1:8790)\n';start=self.vault/'Başlangıç.md'
  if start.exists() and start.read_text(encoding='utf-8')==text:return
  self._atomic(start,text)
 def import_vault(self):
  with self.lock:
   # The worker looks every two seconds, and so does every change before it is made. Unchanged files are skipped by size and mtime,
   # which the listing of a folder brings along.
   changed=0;pages=[]
   for folder in (self.vault/'Projeler',self.vault/'İnceleme',self.vault):
    try:
     with os.scandir(folder) as listed:pages+=[(Path(e.path),(e.stat().st_size,e.stat().st_mtime_ns)) for e in listed if e.name.endswith('.md') and (folder!=self.vault or e.name=='Genel Tercihler.md')]
    except OSError:continue
   for path,marker in pages:
    if self._vault_seen.get(str(path))==marker:continue
    text=path.read_text(encoding='utf-8');sha=digest(text);prev=self.db.execute('select hash from files where path=?',(str(path),)).fetchone()
    self._vault_seen[str(path)]=marker
    if prev and prev[0]==sha:continue
    blocks=re.findall(r'<!-- gabios:record (.*?) -->\s*## ([^\n]+)\n([\s\S]*?)<!-- /gabios:record -->',text)
    if not blocks:
     if 'gabios_managed:' in text:self.event('vault_error',{'path':str(path),'error':'Kayıt blokları okunamadı; dosya korunuyor.'});continue
     continue
    valid=[]
    for meta,title,content in blocks:
     try:n=json.loads(meta);body=re.search(r'<!-- gabios:body -->\n([\s\S]*?)\n<!-- /gabios:body -->',content);assert body and n.get('id')
     except Exception:self.event('vault_error',{'path':str(path),'error':'Kayıt biçimi bozuk; dosya korunuyor.'});valid=[];break
     n['title']=title;n['body']=body[1]
     props=re.search(r'\*\*Durum:\*\* ([^\n·]+) · \*\*Tür:\*\* ([^\n·]+) · \*\*Kapsam:\*\* ([^\n]+)',content)
     if props and props[1].strip() in ('Geçerli','Taslak','İncelemede'):
      n['status']=props[1].strip();n['kind']=props[2].strip();n['scope']=props[3].strip()
     old=self.db.execute('select data from notes where id=?',(n['id'],)).fetchone();old=json.loads(old[0]) if old else None
     # Lean Markdown intentionally omits heavy provenance; an external edit cannot erase it.
     if old:n={**old,**{k:v for k,v in n.items() if k not in ('omitted_fields','sources_total','history_total')}}
     else:
      n.pop('omitted_fields',None);n.pop('sources_total',None);n.pop('history_total',None);n.setdefault('sources',[]);n.setdefault('history',[])
     editable=('title','body','status','kind','scope','project','tags','relatedIds','valid_from','valid_until','superseded_by','entity_type','properties','archived')
     if not old or any(old.get(k)!=n.get(k) for k in editable):
      if old and old.get('status')!=n.get('status') and n['status']=='Geçerli':n['reviewed_by']='Obsidian kullanıcı düzenlemesi'
      if old and old.get('project')!=n.get('project'):n['project_by']='Obsidian'
      n['revision']=(old.get('revision',0) if old else 0)+1;n['updatedAt']=now();n['_revision_actor']='Obsidian';n['history']=[{'text':'Markdown dosyası dışarıdan güncellendi.','time':now()},*(old.get('history',[]) if old else [])];valid.append(n)
    for n in valid:self._index_note(n);changed+=1
    self.db.execute('insert or replace into files values(?,?)',(str(path),sha));self.db.commit()
    if valid:
     pages=self._pages()
     for changed_path in {path,*(self._note_path(n) for n in valid)}:self.write_project_file(changed_path,pages.get(changed_path,[]))
   if changed:self.event('vault_updated',{'notes':changed})
   return changed
 def capture(self,c):
  """One row per agent session. Newer or fuller content replaces it; old hashes stay resolvable."""
  if not c['turns']:return 'empty'
  turns=[{**t,'text':redact(t['text'])} for t in c['turns']]
  # Only visible content identifies a snapshot. A source file's raw byte digest is not content.
  sha=digest(compact({'agent':c['agent'],'id':c['id'],'turns':[{'role':t['role'],'text':t['text'],'exact_signature':t.get('exact_signature',digest(t['text'])),'attachments':t.get('attachments',[])} for t in turns]}))
  capture_id=digest(c['source_path']+'\0'+c.get('selector',''))[:24];complete=1 if c.get('complete',True) else 0
  row=self.db.execute('select hash,complete,turn_count,capture_id,title,cwd,project from conversations where agent=? and session_id=?',(c['agent'],c['id'])).fetchone()
  place=links.attach(self,c,turns,began(c['created'],turns));project=place['project'] or '';title=self.called(place,turns,row['title'] if row else '')
  c={**c,'project':project,'title':title};result='captured';kept=sha
  if row and row['hash']==sha:
   result='unchanged' if row['capture_id']==capture_id else 'duplicate'
   # Written only when something differs: a rewrite would count as a change and send every open page back for the same list.
   facts=(c['cwd'] or row['cwd'],title,project)
   if facts!=(row['cwd'],row['title'],row['project']):self.db.execute('update conversations set cwd=?,title=?,project=? where hash=?',(*facts,sha))
   if title!=row['title']:self._index_turns(sha,title,turns)
   if complete and not row['complete']:self.db.execute('update conversations set complete=1,capture_id=? where hash=?',(capture_id,sha))
  elif row and not (row['capture_id']==capture_id and len(turns)>=row['turn_count'] or (complete,len(turns))>(row['complete'],row['turn_count'])):
   # Another source holds a fuller copy of this session; keep it rather than alternate.
   result='superseded';kept=row['hash']
   if project!=row['project']:self.db.execute('update conversations set project=? where hash=?',(project,kept))
  else:
   archive=self.archive/('session-'+digest(c['agent']+'\0'+c['id'])[:32]+'.json.gz')  # written by the hourly upkeep
   old=row['hash'] if row else '';stored=self.db.execute('select messages from conversations where hash=?',(old,)).fetchone()[0] if row else b'';same=0
   for known,t in zip(unpack(stored) if row else (),turns):
    if known!=t:break
    same+=1
   values=(sha,c['agent'],c['id'],title,c['cwd'],c['created'],pack(turns,stored,same),str(archive),project,complete,len(turns),capture_id,now(),last_message(turns))
   if row:
    self.db.execute('update conversations set hash=?,agent=?,session_id=?,title=?,cwd=?,created=?,messages=?,archive_path=?,project=?,complete=?,turn_count=?,capture_id=?,updated=?,last_at=? where hash=?',(*values,old))
    self.db.execute('update conversation_aliases set target=? where target=?',(sha,old))
    self.db.execute('insert or replace into conversation_aliases values(?,?)',(old,sha))
    self.db.execute('delete from conversation_aliases where hash=?',(sha,))
    self.db.execute('update captures set hash=? where hash=?',(sha,old))
    result='updated'
   else:self.db.execute('insert into conversations(hash,agent,session_id,title,cwd,created,messages,archive_path,project,complete,turn_count,capture_id,updated,last_at) values(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',values)
   self._index_turns(sha,title,turns,old,same if row and row['title']==title else 0)
  self.db.execute('insert into captures values(?,?,?,?,?,?,?) on conflict(path,selector) do update set hash=excluded.hash,duplicate_of=excluded.duplicate_of,proof=excluded.proof,updated=excluded.updated',(capture_id,c['source_path'],c.get('selector',''),kept,None,'' if kept==sha else 'same agent + session ID; fuller copy retained',now()));self.db.commit()
  if result in ('captured','updated'):self.extract(c,sha,same)
  if row and project!=row['project']:self.follow_conversations(kept)
  return result
 def called(self,place,turns,before=''):
  """The title of a conversation: the name it was given, or else what it is about. That is found once; only a greeting (`before`) is given up for more."""
  if place['name'] or not bare(before):return redact(place['name'] or before)
  alike=()
  if len(place['opening'])>40 and (place['held']=='program' or place['said']==1):  # scripts give the same kind of order again and again
   rows=self.db.execute('select c.messages from conversation_links l join conversations c using(agent,session_id) where l.agent=? and l.opening=? and l.session_id<>? and l.at<=? order by l.at desc limit 2',
    (place['agent'],place['opening'],place['session_id'],place['at'])).fetchall()
   alike=[next(asked(t for _,t in unpack_some(r[0],range(4))),'') for r in rows]
  return title_of(turns,alike)
 def resolve_conversation(self,sha):
  row=self.db.execute('select target from conversation_aliases where hash=?',(sha,)).fetchone()
  return row[0] if row else sha
 def _index_turns(self,sha,title,turns,old='',same=0):
  """The words of a conversation. Nothing but words: each turn is a row of `history`, and history_blocks says which rows are whose.
  After an update (`old` is the previous hash) the rows of the first `same` turns, which did not change, go on under the new hash."""
  for first,turn,count in self.db.execute('select first,turn,count from history_blocks where hash=?',(old or sha,)).fetchall():
   keep=max(0,min(count,same-turn))
   if keep<count:self.db.execute('delete from history where rowid between ? and ?',(first+keep,first+count-1))
   if keep:self.db.execute('update history_blocks set hash=?,count=? where first=?',(sha,keep,first))
   else:self.db.execute('delete from history_blocks where first=?',(first,))
  if same==len(turns):return
  last=self.db.execute('select * from history_blocks order by first desc limit 1').fetchone()
  row=last['first']+last['count'] if last else 1
  opening=fold((title or '')[:160])
  self.db.executemany('insert into history(rowid,title,text) values(?,?,?)',((row+i,opening,fold(t['text'])) for i,t in enumerate(turns[same:])))
  if last and last['hash']==sha and last['turn']+last['count']==same:self.db.execute('update history_blocks set count=? where first=?',(last['count']+len(turns)-same,last['first']))
  else:self.db.execute('insert into history_blocks values(?,?,?,?)',(row,sha,same,len(turns)-same))
 def prepare_history_index(self):
  """Index the conversations that are not yet; after an update of GabiOS that may be all of them."""
  with self.lock:rows=self.db.execute('select hash,title from conversations where hash not in (select hash from history_blocks)').fetchall()
  self.status.update(history_index_total=len(rows),history_index_done=0)
  for done in range(0,len(rows),50):
   with self.lock:
    for r in rows[done:done+50]:
     body=self.db.execute('select messages from conversations where hash=? and hash not in (select hash from history_blocks)',(r['hash'],)).fetchone()
     if body:self._index_turns(r['hash'],r['title'],unpack(body[0]))
    self.db.commit()
   self.status['history_index_done']=min(done+50,len(rows));breathe()
  if len(rows)>500:
   with self.lock:self.db.execute("insert into history(history) values('optimize')");self.db.commit()
  if rows:self.changed('conversations')
 def turns_using(self,words,whole=False,ranked=True):
  """Every turn that has all these words as (conversation, turn, rank), best first. The title counts as part of each turn; without a rank only the text does."""
  match=' AND '.join('"'+word+('"' if whole or len(word)<3 else '"*') for word in words)  # two letters begin too many words
  return self._turns(match,'bm25(history,2.0,1.0)','order by 2') if ranked else self._turns('{text} : ('+match+')')
 def quoted(self,quote,agent=''):
  """Every message that has this quote letter for letter, as (conversation, turn, message). The word index names the messages that can have it:
  its first word may be cut at the beginning and its last at the end. A quote of one word may be cut at both, so that needs every message."""
  words=re.findall(r'[^\W_]+',fold(quote))[1:];db=self.reader()
  found=groupby(self._turns('{text} : "'+' '.join(words)+'" *'),itemgetter(0)) if words else ((s['hash'],None) for s in self.sessions())
  for sha,turns in found:
   turns=turns and [i for _,i,_ in turns]
   row=db.execute("select hash,agent,session_id,title,cwd,messages from conversations where hash=? and (?='' or agent=?)",(sha,agent,agent)).fetchone()
   for i,t in () if not row else unpack_some(row['messages'],turns) if turns else enumerate(unpack(row['messages'])):
    if quote in t['text']:yield row,i,t
 def _turns(self,match,rank='0',order=''):
  def blocks():
   rows=[tuple(r) for r in self.reader().execute('select first,hash,turn,count from history_blocks order by first')];return [r[0] for r in rows],rows
  firsts,rows=remember(self,'history-blocks',('conversations',),blocks)
  for row,rank in self.reader().execute(f'select rowid,{rank} from history where history match ? {order}',(match,)):
   at=bisect_right(firsts,row)-1
   if at>=0 and row<firsts[at]+rows[at][3]:yield rows[at][1],rows[at][2]+row-firsts[at],rank
 def turn(self,sha,index):
  """One message of a conversation as (text, role)."""
  row=self.reader().execute('select messages from conversations where hash=?',(sha,)).fetchone();found=row and unpack_one(row[0],index)
  return (found['text'],found['role']) if found else ('','')
 def extract(self,c,sha,first=0):
  # Backfill is deliberately conservative: exact user evidence and explicit durable wording.
  # Uncertain questions/proposals remain in review; transport/system prompts are not memory.
  cue=re.compile(r'her zaman|bundan sonra|asla|kesinlikle|küfür|onay.*(?:önce|olmadan)|önce.*onay|hafıza|kalıcı|kural|lisans|zamanlama.*kayna|kullanıcı.*tercih|kaynak.*koru',re.I)
  if self.candidate_map is None:self.candidate_map={(n['project'],n['body']):n['id'] for n in self.records() if not n.get('superseded_by')}
  for index,t in enumerate(c['turns'][first:],first):
   if t['role']!='user':continue
   chunks=re.split(r'\n\s*\n|(?<=\.)\s+(?=[A-ZÇĞİÖŞÜ])',typed(t))
   for chunk in chunks:
    quote=chunk.strip()
    if not 45<=len(quote)<=1800 or not cue.search(quote) or not eligible_candidate(quote):continue
    if re.search(r'"risk_level"|<system|<developer|# Files mentioned|SKILL.md',quote):continue
    project=c['project'] or 'Genel'
    status='İncelemede'
    kind='Tercih' if re.search(r'her zaman|istemiyorum|küfür|seviyorum',quote,re.I) else 'Kural' if status=='Geçerli' else 'Plan'
    key=digest(compact([project,quote]));id='MEM-'+key[:14]
    source={'conversation':sha,'turn':index,'quote':redact(quote),'role':'user','path':c['source_path'],'session_id':c['id'],'agent':c['agent']}
    previous=self.candidate_map.get((project,quote))
    existing=self.db.execute('select data from notes where id=?',(previous,)).fetchone() if previous else self.db.execute('select data from notes where content_key=?',(key,)).fetchone()
    if existing:
     n=json.loads(existing[0]);sources=n.get('sources',[])
     # The same quote in a later snapshot of the same session is the same evidence.
     if source_key(source) not in {source_key(s) for s in sources}:sources.append(source);n['sources']=sources;self._index_note(n);self._dirty=True
     continue
    n={'id':id,'title':redact(title_of([{'role':'user','text':quote}])),'body':redact(quote),'project':project,'kind':kind,'status':status,'scope':project,'origin':'history_candidate','author':c['agent'],'source':c['agent']+' · '+c['title'][:80],'quote':redact(quote),'sources':[source],'date':c['created'] or now(),'updatedAt':now(),'revision':1,'color':{'Genel':'purple'}.get(project,'green'),'why':'Konuşmada kalıcı değer taşıyabilecek açık kullanıcı ifadesi.','note':'Geçmiş taramasından çıkarılan aday; karar olarak kullanılmadan önce incelenmeli.','relatedIds':[],'tags':[kind],'history':[{'text':'Geçmiş konuşmadan kaynaklı aday çıkarıldı.','time':now()}],'content_key':key}
    self._index_note(n);self._dirty=True
    self.candidate_map[(project,quote)]=id
  self.db.commit()
 def normalize_history_candidates(self):
  for n in self.all_notes():
   if n.get('reviewed_by'):continue
   raw=any(s.get('role')=='user' and s.get('conversation') for s in n.get('sources',[]))
   if raw and n['status']=='Geçerli':
    n['status']='İncelemede';n['origin']='history_candidate';n['revision']=n.get('revision',0)+1;n['note']='Geçmiş ifadesi; kapsamı ve geçerliliği incelemede doğrulanacak.';self._index_note(n);self._dirty=True
  self.db.commit()
 def reclassify_candidates(self):
  groups={}
  for n in self.all_notes():
   if n.get('reviewed_by') or n.get('superseded_by') or n.get('excluded_curation'):continue
   evidence=next((e for e in n.get('sources',[]) if e.get('conversation') and e.get('role')=='user'),None)
   if not evidence:continue
   if not eligible_candidate(n['body']):n['excluded_curation']=True;n['exclude_reason']='Geçmişteki tek seferlik veya karar niteliği taşımayan ifade; özgün kaynak korunuyor.';self._index_note(n);self._dirty=True;continue
   key=(n['project'],n['body'])
   if key in groups:
    target=groups[key];existing=self.note(target);known={source_key(e) for e in existing.get('sources',[])}
    for e in n.get('sources',[]):
     if source_key(e) not in known:existing.setdefault('sources',[]).append(e);known.add(source_key(e))
    self._index_note(existing);n['superseded_by']=target;self._index_note(n);self._dirty=True
   else:groups[key]=n['id']
  self.db.commit();self.candidate_map=None
 def import_curated(self):
  """What Codex wrote down about the person in its own memory file, for the projects it was said in. Without a project it stays out: what
  goes for every project the person says. Codex rewrites that file again and again, so a sentence is known by its words alone: under another
  heading or task number it is not a new one, nor after its record was removed or merged. A record that somebody filed stays there."""
  path=Path(home(r'.codex\memories\MEMORY.md'))
  if not path.exists():return
  said=lambda text:re.sub(r'(?:\s*\[[^\[\]]*\])+\s*$','',mended(text))  # it ends with the numbers of its tasks
  section='';group='';cwd='';prior={};known=set()
  for n in self.all_notes():
   evidence=next((e for e in n.get('sources',[]) if e.get('role')=='curated-memory'),None)
   if not evidence:continue
   words=said(n.get('quote') or n['body']);known.add(words);key=(mended(evidence.get('label') or ''),words)
   if n.get('superseded_by') or n.get('excluded_curation'):continue
   if key in prior:
    n['superseded_by']=prior[key]['id'];self._index_note(n);self._dirty=True
   else:prior[key]=n
  for line in mended(path.read_text(encoding='utf-8')).splitlines():
   if line.startswith('# Task Group:'):group=line[13:].strip();cwd=''
   elif line.startswith('applies_to:'):cwd=links.clean(line.partition('cwd=')[2])
   elif line.startswith('## '):section=line[3:]
   elif section=='User preferences' and line.startswith('- ') and len(line)>45:
    body=line[2:];words=said(body);project=self.project_name(cwd.rpartition('\\')[2]) or links.evidence(self).place({'place':cwd,'at':time.time()})
    if not project:continue
    if words in known:
     existing=prior.get((group,words))
     if existing and existing['project']!=project and not existing.get('reviewed_by') and not project_was_named(existing):existing['project']=project;existing['scope']=project;existing['revision']=existing.get('revision',1)+1;self._index_note(existing);self._dirty=True
     continue
    key=digest(compact(['prior-curated',project,body]));id='MEM-'+key[:14]
    if self.db.execute('select 1 from notes where id=?',(id,)).fetchone():continue
    # Prior curated preferences retain provenance. Historical execution claims stay in review.
    title=re.split(r' -> | → ',body)[-1][:110]
    n={'id':id,'title':title,'body':body,'project':project,'kind':'Tercih','status':'Geçerli','scope':project,'source':'Codex kalıcı hafıza · önceki tercih kaydı','quote':body,'sources':[{'path':str(path),'label':group,'role':'curated-memory'}],'date':now(),'updatedAt':now(),'revision':1,'color':'purple','why':'Önceki hafıza tarafından derlenmiş kullanıcı tercihi.','note':'Geçmiş kaynaklı tercihtir; canlı proje durumunu kanıtlamaz.','relatedIds':[],'tags':['Tercih'],'history':[{'text':'Önceki kaynaklı hafızadan aktarıldı.','time':now()}],'content_key':key}
    self._index_note(n);self._dirty=True;known.add(words)
  self.db.commit()
 def flush(self):
  if not self._dirty:return
  current=self._pages()
  for path,notes in current.items():
   # A record that did not change is still the same object.
   kept=self._written.get(path,());same=len(kept)==len(notes) and all(map(is_,kept,notes)) and path.exists()
   if not same:self.write_project_file(path,notes)
  self._written=current
  for row in self.db.execute('select path from files').fetchall():
   path=Path(row['path'])
   if path not in current and path.parent in (self.vault/'Projeler',self.vault/'İnceleme'):self.write_project_file(path,[])
  self.write_index();self._dirty=False;self.event('memory_imported',{'notes':self.db.execute('select count(*) from notes').fetchone()[0]})
 def scan(self,paths=None):
  """Read the transcripts that have something new: of these, or of all there are. The paths it looked at."""
  everything=paths is None
  if everything:
   from .file_catalog import listed
   self.status.update(phase='kaynaklar aranıyor',running=True);self.wake()
   self.prepare_history_index();paths,self.status['roots'],errors=discover(lambda root:listed(self,root));self._paths=set(paths)
   if errors:LOG.warning('%d folders could not be read; the first: %s',len(errors),errors[0])
   with self.lock:
    # Failed sources that are gone or no longer scanned are not errors any more.
    self.db.executemany("delete from source_files where path=? and status='error'",[(r[0],) for r in self.db.execute("select path from source_files where status='error'") if r[0] not in self._paths]);self.db.commit()
    paths+=[r[0] for r in self.db.execute("select path from source_files where status='archived'") if r[0] not in self._paths and os.path.exists(r[0])]
   self.status.update(sources_total=len(paths),sources_done=0,phase='konuşmalar işleniyor')
  changes=0
  for path in sorted(paths,key=lambda p:('thread_history' in p,p.endswith('.md'),p)):
   changes+=self._read_source(path)
   if everything:
    self.status['sources_done']+=1;breathe()
    if self.status['sources_done']%300==0:self.refresh_stats()
  with self.lock:
   if everything or self.tended!=self.version('notes'):self._tend()
   if changes or everything:
    from . import triage
    self.status['triage']=triage.run(self)
   self.tended=self.version('notes')
   self.status.update(phase='hazır',running=False,last_scan=now(),last_changes=changes);self.refresh_stats()
   if changes:self.event('scan_finished',{k:self.status.get(k) for k in ('conversations','notes','review','errors','last_scan','last_changes')})
  self.wake();return paths
 def _read_source(self,path):
  """Take over what is new in one transcript; how many conversations changed."""
  with self.lock:known=self.db.execute('select fingerprint,status from source_files where path=?',(path,)).fetchone()
  changes=0;mark='';archived=known and known[1]=='archived'
  def note(status,error,count,mark):
   self.db.execute('insert or replace into source_files values(?,?,?,?,?,?)',(path,mark,status,error,count,now()));self.db.commit()
  try:
   stat=fingerprint(path)
   if stat=='[]':
    with self.lock:self.db.execute('delete from source_files where path=?',(path,));self.db.commit()
    self._paths.discard(path);return 0
   mark='parser-20260930-6:'+('claude-4:' if '.claude' in path else '')+stat
   # An unreadable file is tried again only after it changes.
   if known and known[0]==mark and known[1] in ('ok','archived','error'):return 0
   self._paths.add(path)
   for c in read_source(path):
    with self.lock:changes+=self.capture(c) in ('captured','updated')
   with self.lock:
    count=self.db.execute('select count(*) from captures where path=?',(path,)).fetchone()[0]
    note('archived' if archived else 'ok','' if count else 'Görünür konuşma mesajı yok; meta veri kaydı.',count,mark)
  except Exception as e:
   LOG.exception('source parse failed: %s',path)
   with self.lock:note('error',str(e)[:700],0,mark if isinstance(e,ValueError) else '')
  return changes
 def _tend(self):
  """Keep the candidates in order after records changed: evidence decides their state and project, and the same words become one record."""
  self.normalize_history_candidates();self.import_curated();self.reclassify_candidates();self.flush()
 def refresh_stats(self):
  sessions=self.sessions();visible=[n for n in self.records(archived=False) if not n.get('entity_type')];agents={}
  for row in sessions:agents[row['agent']]=agents.get(row['agent'],0)+1
  self.status.update(conversations=len(sessions),snapshots=len(sessions),agent_counts=dict(sorted(agents.items())),notes=len(visible),review=sum(n['status']=='İncelemede' for n in visible),
   duplicates=self.db.execute("select count(*) from captures where proof<>''").fetchone()[0],errors=self.db.execute("select count(*) from source_files where status='error'").fetchone()[0])
 def sources(self):
  db=self.reader();return {'files':[dict(r) for r in db.execute('select * from source_files order by status desc,path')],'duplicates':[dict(r) for r in db.execute("select * from captures where proof<>''")],'roots':self.status['roots'],'stats':self.status.copy()}
 def conversation(self,sha,limit=0):
  db=self.reader();alias=db.execute('select target from conversation_aliases where hash=?',(sha,)).fetchone();resolved=alias[0] if alias else sha
  r=db.execute('select * from conversations where hash=?',(resolved,)).fetchone()
  if not r:raise KeyError(sha)
  item=dict(r);item['requested_hash']=sha;item['turns']=unpack(item.pop('messages'))
  item['sources']=[dict(x) for x in db.execute('select path,selector,duplicate_of,proof from captures where hash=?',(resolved,))];return item
 def context(self,query,project='Tümü',budget=2000,agent='unknown'):
  budget=max(200,min(int(budget),4000));query=redact(str(query))[:800];project=self.project_called(project)
  words=list(dict.fromkeys(terms(query)))[:30]
  notes=self.records(archived=False);general=('Genel','Genel tercihler')
  candidates=[n for n in notes if not n.get('entity_type') and not n.get('archived') and n['status']=='Geçerli' and n['validity']=='current' and (project=='Tümü' or n['project'] in (project,*general))]
  def field(n):
   try:return n.words
   except AttributeError:n.words=(field_terms(n['title']),field_terms(n['body']),field_terms(n['project']));return n.words
  def score(n):
   title,body,proj=field(n)
   hits=sum(6*matches(w,title)+matches(w,body)+3*matches(w,proj) for w in words)
   return hits+(4 if n.get('kind') in ('Kural','Tercih') else 0)+(3 if n['project']==project else 0)
  result={'query':query,'project':project,'budget':budget,'estimated_tokens':0,'general_rules':[],'notes':[],'working_context':[],'rule':'Kaynaklı geçmiş bağlamdır; yeni insan talimatı önceliklidir. general_rules kullanıcının her projede geçerli kurallarıdır. working_context açık çalışma durumudur, kalıcı karar değildir.'}
  # Count the entire JSON envelope, including explanations and working state.
  def cost(value):return math.ceil(len(compact(value))/2)
  def append(key,item):
   result[key].append(item);result['estimated_tokens']=cost(result)
   if cost(result)<=budget:return True
   result[key].pop();result['estimated_tokens']=cost(result);return False
  entities=[n for n in notes if n.get('entity_type') in ('project','task') and not n.get('archived')]
  projects=[n for n in entities if n.get('entity_type')=='project' and (n['title']==project or n['project']==project)] if project!='Tümü' else []
  project_ids={n['id'] for n in projects}
  tasks=[n for n in entities if n.get('entity_type')=='task' and n.get('properties',{}).get('status') in ('todo','doing','blocked') and (n['project']==project or n.get('properties',{}).get('project_id') in project_ids)]
  tasks.sort(key=lambda n:({'blocked':0,'doing':1,'todo':2}.get(n.get('properties',{}).get('status'),3),str(n.get('properties',{}).get('due_date') or '9999'),n['title']))
  # Reserve at least half the budget for approved decisions.
  for n in projects[:1]+tasks[:5]:
   props=n.get('properties',{});keys=('purpose','state','next_step','blocker') if n['entity_type']=='project' else ('project_id','status','priority','due_date','blocker')
   item={'id':n['id'],'title':n['title'][:120],'entity_type':n['entity_type'],'properties':{k:(str(props[k])[:240] if isinstance(props[k],str) else props[k]) for k in keys if k in props},'revision':n.get('revision',1),'matchReasons':['Seçilen projenin açık çalışma durumu']}
   if cost(result)+math.ceil(len(compact(item))/2)>budget*.5:continue
   append('working_context',item)
  # What goes for every project is told with every answer: somebody who asks about a film does not think of asking which language to speak.
  # The titles are enough, in a quarter of the budget at most; the whole rule comes when the question is about it.
  told=set()
  for n in candidates:
   if n['project'] not in general or n.get('kind') not in ('Kural','Tercih'):continue
   title=n['title'][:120]
   if cost(result['general_rules']+[title])<=budget/4 and append('general_rules',title):told.add(n['id'])
  for n in sorted(candidates,key=score,reverse=True):
   hits=[w for w in words if any(matches(w,f) for f in field(n))]
   if words and not hits and (n['id'] in told or n.get('kind') not in ('Kural','Tercih')):continue
   item={k:n.get(k) for k in ('id','title','body','project','status','source','revision','kind')}
   item['sources']=[{k:s[k] for k in (('conversation','turn','agent') if s.get('conversation') else ('path','label')) if k in s} for s in n.get('sources',[])[:1]]
   item['sources_total']=n.get('sources_total',0);item['matchReasons']=(['Sorgu eşleşmesi: '+', '.join(hits[:6])] if hits else [])+(['Proje kuralı / tercih'] if n.get('kind') in ('Kural','Tercih') else [])
   if append('notes',item):continue
   # Long records stay available on demand; a clearly marked excerpt can fit now.
   if len(item.get('body',''))>240:
    item['body']=item['body'][:240];item['body_truncated']=True;append('notes',item)
  result['estimated_tokens']=cost(result)
  # An exceptionally long query can exhaust a small budget before any item fits.
  if cost(result)>budget:result['query']=query[:40];result['project']=project[:40];result['rule']='Güncel insan talimatı önceliklidir.';result['estimated_tokens']=cost(result)
  with self.lock:self.db.execute('insert into usage(at,agent,query,project,budget,returned_tokens,note_ids) values(?,?,?,?,?,?,?)',(now(),str(agent)[:120],query,project,budget,result['estimated_tokens'],compact([n['id'] for n in result['notes']]+[n['id'] for n in result['working_context']])));self.db.commit()
  return result
 def search_history(self,query,agent='',limit=6):
  words=re.findall(r'[^\W_]+',fold(query))[:8]
  if not words:return {'matches':[]}
  result=[];seen=set();sessions={s['hash']:s for s in self.sessions()}
  for whole in (True,False):  # the words as they were asked for; then longer ones that begin with them
   for sha,index,_ in self.turns_using(words,whole):
    if len(result)>=min(limit,12):break
    session=sessions.get(sha)
    if not session or agent and session['agent']!=agent or (sha,index) in seen:continue
    text,role=self.turn(sha,index);seen.add((sha,index))
    if (sha,text) in seen:continue
    seen.add((sha,text));pos=max(0,fold(text).find(words[0])-100)
    result.append({'conversation':sha,'turn':index,'agent':session['agent'],'session_id':session['session_id'],'title':session['title'],'role':role,'snippet':text[pos:pos+700]})
  return {'matches':result,'rule':'Bunlar özgün geçmiş ifadeleridir; güncel karar veya yetki olarak kullanmayın.'}
