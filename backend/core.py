import json,sqlite3,threading,time,hashlib,re,os,gzip,uuid,logging,zlib,math,unicodedata
from pathlib import Path
from datetime import datetime,timezone
from zoneinfo import ZoneInfo
from .sources import ROOTS,discover,read_source,fingerprint,compact,digest,noise
from .paths import home,workspace,VAULT as _VAULT,WORKSPACE as _WORKSPACE

ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/'data';DATA.mkdir(exist_ok=True)
VAULT=_VAULT
ARCHIVE=VAULT.parent/'archive'/'conversations';ARCHIVE.mkdir(parents=True,exist_ok=True)
LOG=logging.getLogger('gabios')
def _load_aliases():
 """Words that name a project, from data/project-aliases.json:
 {"aliases": [{"match": "gelir gider", "project": "Budget"}], "common_words": ["budget"]}.
 "common_words" are aliases that are also everyday words; in free text they need a path or a project word next to them."""
 try:raw=json.loads((DATA/'project-aliases.json').read_text(encoding='utf-8'))
 except (OSError,ValueError):raw={}
 pairs=[(str(a['match']).lower(),str(a['project'])) for a in raw.get('aliases',[]) if a.get('match') and a.get('project')]
 return pairs,{str(w).lower() for w in raw.get('common_words',[])}
ALIASES,COMMON_WORD_ALIASES=_load_aliases()
PROJECT_GROUPS=set()  # filled by projects_scan from the workspace layout
def now():return datetime.now(timezone.utc).isoformat()
SECRET_PATTERNS=re.compile(r'\b(sk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{30,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{35}|xox[abposr]-[A-Za-z0-9-]{10,}|glpat-[A-Za-z0-9_-]{20,})\b')
SECRET_ASSIGN=re.compile(r'(?i)((?:password|passwd|secret|api[_-]?key|access[_-]?token|auth[_-]?token|client[_-]?secret)\s*["\']?\s*[:=]\s*["\']?)([^\s"\'<>]{8,})')
def redact(text):
 text=SECRET_PATTERNS.sub('[anahtar gizlendi]',str(text))
 text=re.sub(r'(?i)\b(bearer\s+)[A-Za-z0-9._~+/-]{24,}=*',r'\1[anahtar gizlendi]',text)
 return SECRET_ASSIGN.sub(r'\1[anahtar gizlendi]',text)
PROJECT_WORD=r"(?:'?\w{0,4}\s+)?(?:proje|projesi|projesinde|projesine|projesini|app|uygulama|uygulaması|uygulamasında|klasör|klasörü|klasöründe)\b"
def _alias_in(needle,hay,strict):
 word=re.escape(needle)
 if not strict:return re.search(r'(?<!\w)'+word+r'(?!\w)',hay) is not None
 return re.search(r'[\\/]'+word+r'(?=[\\/\s"\']|$)',hay) is not None or re.search(r'(?<!\w)'+word+r'\s*'+PROJECT_WORD,hay) is not None
def project_for(c,text=''):
 """Strongest evidence first: an explicit project, then the working folder, then the title and the first message.
 Aliases match whole words only, so an alias "kalan" never fires on "kalana kadar" or "Plan E'nin kalanı"."""
 if c.get('project') and c['project']!='Tümü':return str(c['project']).strip()[:120]
 cwd=str(c.get('cwd','')).split('; reuse_rule=',1)[0].split(' and C:',1)[0]
 low=cwd.lower()
 for needle,name in ALIASES:
  # A group folder ("Web Siteleri") is a shelf, not a project: the child folder below it decides.
  if name not in PROJECT_GROUPS and _alias_in(needle,low,False):return name
 folder=_workspace_project(cwd)
 if folder and folder not in PROJECT_GROUPS:return folder
 title=c.get('title','')+' '+text[:400]
 hay=title.lower()
 for needle,name in ALIASES:
  if _alias_in(needle,hay,needle in COMMON_WORD_ALIASES):return name
  # The proper name, capitalised as written ("Big Plan?"), is not the everyday phrase ("big plan").
  if needle in COMMON_WORD_ALIASES and needle.count(' ') and re.search(r'(?<!\w)'+re.escape(name)+r'(?!\w)',title):return name
 return folder or 'Genel'
def _dash(name):return re.sub(r'[^0-9A-Za-z]+','-',name).strip('-').lower()
def _workspace_project(cwd):
 ws=_WORKSPACE.name
 if not cwd or ws.lower() not in cwd.lower():return None
 # Background agents run in a temp folder named after the project path ("C--Users-x-Workspace-My-Game").
 slug=re.search(re.escape(_dash(ws))+r'-([0-9A-Za-z-]+)',cwd,re.I)
 if slug and not re.search(re.escape(ws)+r'[\\/]',cwd,re.I):
  wanted=slug.group(1).lower()
  try:folders=[p for p in Path(workspace()).iterdir() if p.is_dir()]
  except OSError:folders=[]
  options=[]
  for top in folders:
   options.append((_dash(top.name),top.name))
   if top.name in PROJECT_GROUPS:options+=[(_dash(top.name+'-'+c.name),c.name) for c in top.iterdir() if c.is_dir()]
  # The longest folder that fits wins, so "Who-Ordered-This-V2" is not read as "Who".
  fits=[(len(key),name) for key,name in options if key and (wanted==key or wanted.startswith(key+'-'))]
  return max(fits)[1] if fits else None
 tail=re.split(re.escape(ws),cwd,flags=re.I)[-1].strip('\\/')
 parts=[p.strip().rstrip('.`\'":,;') for p in re.split(r'[\\/]',tail) if p.strip()]
 if not parts or not parts[0]:return None
 name=parts[0]
 # Group folders ("Sesli Kitaplar", "Web Siteleri") hold several projects; the child is the project.
 if name in PROJECT_GROUPS and len(parts)>1 and Path(workspace(),name,parts[1]).is_dir():return parts[1]
 if Path(workspace(),name).is_dir():return name
 # A project folder that was later renamed or deleted still names the sessions that ran in it; a file or a
 # sentence that leaked into the path does not.
 if re.fullmatch(r'[\w][\w .()-]{0,40}',name) and not re.search(r'\.\w{1,5}$|\s{2}| (and|for|to|ve|ile) ',name):return name
 return None
def fold(text):
 """Case and accent folding that treats Turkish İ/ı, ç, ş, ğ, ö, ü like their plain letters."""
 decomposed=unicodedata.normalize('NFKD',str(text).casefold())
 return ''.join(ch for ch in decomposed if not unicodedata.combining(ch)).replace('ı','i')
def terms(text):return re.findall(r'\w+',fold(text))
def field_terms(text):
 folded=fold(text);return folded,set(re.findall(r'\w+',folded))
def matches(word,field):
 """A query word matches inside the folded text, or shares its first five letters with a word of five or more,
 so Turkish suffixes ("veritabanını" / "veritabanı") and İ/ı/ç spellings do not hide a match."""
 text,tokens=field
 if word in text:return 1
 for t in tokens:
  size=min(len(word),len(t),5)
  if size==5 and word[:5]==t[:5]:return 1
 return 0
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
def validity(n,at=None):
 """An approved record can be historical or scheduled without entering current context."""
 moment=at or datetime.now(timezone.utc)
 def date(value):
  if not value:return None
  result=datetime.fromisoformat(str(value).replace('Z','+00:00'))
  return result.replace(tzinfo=timezone.utc) if result.tzinfo is None else result
 try:
  start=date(n.get('valid_from'));end=date(n.get('valid_until'))
  if start and start>moment:return 'scheduled'
  if end and end<=moment:return 'expired'
 except (ValueError,TypeError):return 'invalid_date'
 return 'current'
class Store:
 def __init__(self,base=DATA,vault=VAULT):
  self.base=Path(base);self.base.mkdir(parents=True,exist_ok=True);self.vault=Path(vault);self.vault.mkdir(parents=True,exist_ok=True)
  self.lock=threading.RLock();self.revision=0;self.status={'phase':'hazırlanıyor','running':False,'sources_total':0,'sources_done':0,'conversations':0,'duplicates':0,'errors':0,'last_scan':None,'agent_counts':{},'roots':[]}
  self.archive=ARCHIVE if self.base==DATA else self.base/'source-archive';self.archive.mkdir(parents=True,exist_ok=True);self.candidate_map=None
  self.db=sqlite3.connect(self.base/'gabios.sqlite',check_same_thread=False,timeout=30);self.db.row_factory=sqlite3.Row
  legacy=self.db.execute("select 1 from pragma_table_info('conversations') where name='canonical'").fetchone()
  if legacy:raise RuntimeError('gabios.sqlite eski anlık görüntü şemasında. Servis kapalıyken scripts/compact_conversations.py çalıştırın.')
  self.db.executescript('''PRAGMA journal_mode=WAL;PRAGMA journal_size_limit=67108864;PRAGMA synchronous=NORMAL;
  CREATE TABLE IF NOT EXISTS conversations(hash TEXT PRIMARY KEY,agent TEXT,session_id TEXT,title TEXT,cwd TEXT,created TEXT,messages TEXT,archive_path TEXT,project TEXT DEFAULT '',complete INTEGER DEFAULT 1,turn_count INTEGER DEFAULT 0,capture_id TEXT DEFAULT '',updated TEXT DEFAULT '',UNIQUE(agent,session_id));
  CREATE TABLE IF NOT EXISTS conversation_aliases(hash TEXT PRIMARY KEY,target TEXT NOT NULL);
  CREATE INDEX IF NOT EXISTS conversation_aliases_target ON conversation_aliases(target);
  CREATE TABLE IF NOT EXISTS captures(id TEXT PRIMARY KEY,path TEXT,selector TEXT,hash TEXT,duplicate_of TEXT,proof TEXT,updated TEXT,UNIQUE(path,selector));
  CREATE TABLE IF NOT EXISTS source_files(path TEXT PRIMARY KEY,fingerprint TEXT,status TEXT,error TEXT,conversations INTEGER,updated TEXT);
  CREATE TABLE IF NOT EXISTS notes(id TEXT PRIMARY KEY,data TEXT,content_key TEXT UNIQUE);
  CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY,hash TEXT);
  CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY,at TEXT,type TEXT,details TEXT);
  CREATE TABLE IF NOT EXISTS usage(id INTEGER PRIMARY KEY,at TEXT,agent TEXT,query TEXT,project TEXT,budget INTEGER,returned_tokens INTEGER,note_ids TEXT);
  CREATE VIRTUAL TABLE IF NOT EXISTS note_search USING fts5(id UNINDEXED,title,body,project,tags,tokenize='unicode61');
  CREATE VIRTUAL TABLE IF NOT EXISTS history_search USING fts5(hash UNINDEXED,turn_idx UNINDEXED,agent UNINDEXED,session_id UNINDEXED,title,text,role UNINDEXED,tokenize='unicode61');
  CREATE TABLE IF NOT EXISTS history_indexed(hash TEXT PRIMARY KEY);
  CREATE TABLE IF NOT EXISTS note_revisions(note_id TEXT,revision INTEGER,data BLOB,at TEXT,actor TEXT,title TEXT,status TEXT,PRIMARY KEY(note_id,revision));
  CREATE TABLE IF NOT EXISTS relationships(id TEXT PRIMARY KEY,from_id TEXT,to_id TEXT,type TEXT,explanation TEXT,created TEXT,updated TEXT,UNIQUE(from_id,to_id,type));
  CREATE INDEX IF NOT EXISTS relationships_from ON relationships(from_id);
  CREATE INDEX IF NOT EXISTS relationships_to ON relationships(to_id);
  CREATE INDEX IF NOT EXISTS events_type ON events(type);
  CREATE TABLE IF NOT EXISTS conversation_metadata(hash TEXT PRIMARY KEY,turn_count INTEGER NOT NULL,last_at TEXT,indexed_at TEXT);
  ''')
  self.db.commit()
  # Group folders are known from the last folder scan, so sessions captured before the next scan land right too.
  try:PROJECT_GROUPS.update(r[0] for r in self.db.execute("select distinct group_name from project_folders where coalesce(group_name,'')!='' and missing=0"))
  except sqlite3.Error:pass
  self.backfill_projects()
  self._paths=set();self._dirty=False;self._vault_seen={};self._last_maintenance=0;self._triaged=False
 def backfill_projects(self):
  rows=self.db.execute("select hash,cwd,title,messages from conversations where coalesce(project,'')=''").fetchall()
  for r in rows:
   try:first=next((t.get('text','') for t in json.loads(r['messages'] or '[]') if t.get('role')=='user'),'')
   except ValueError:first=''
   guess=project_for({'cwd':r['cwd'] or '','title':r['title'] or ''},first)
   if guess!='Genel':self.db.execute('update conversations set project=? where hash=?',(guess,r['hash']))
  self.db.commit()
 def event(self,type,details):
  with self.lock:self.db.execute('insert into events(at,type,details) values(?,?,?)',(now(),type,compact(details)));self.db.commit();self.revision+=1
 def maintenance(self,keep_revisions=40,keep_scan_events=300,keep_events=2000,keep_usage=5000,keep_note_revisions=100):
  """Bounded growth: prune generated history, then return WAL pages to the OS.
  Every table that grows with use has a ceiling; the newest rows always stay, and the ceilings sit well above
  what restore and undo read (notes keep their newest 100 revisions; steward decisions are never pruned)."""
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
   self.db.execute('pragma wal_checkpoint(TRUNCATE)');self.db.execute('pragma optimize')
   self._last_maintenance=time.monotonic()
   return {'revisions_removed':removed}
 def all_notes(self):
  with self.lock:return [json.loads(r[0]) for r in self.db.execute('select data from notes')]
 def reader(self):
  """Per-thread read-only connection: interface reads never wait for the scanner's lock."""
  local=self.__dict__.setdefault('_local',threading.local())
  if getattr(local,'db',None) is None:
   local.db=sqlite3.connect((self.base/'gabios.sqlite').resolve().as_uri()+'?mode=ro',uri=True,check_same_thread=False,timeout=30);local.db.row_factory=sqlite3.Row
   self.__dict__.setdefault('_readers',[]).append(local.db)
  return local.db
 def close(self):
  for db in self.__dict__.get('_readers',[]):db.close()
  self.db.close()
 def summary_notes(self,include_archived=True,reader=False):
  """SQLite projects lean rows; large provenance arrays are never decoded by bootstrap."""
  sql="""select json_remove(data,'$.sources','$.history','$.quote','$.content_key') as data,
   coalesce(json_array_length(data,'$.sources'),0) sources_total,
   coalesce(json_array_length(data,'$.history'),0) history_total,
   json_extract(data,'$.sources[0]') s0,json_extract(data,'$.sources[1]') s1 from notes"""
  if not include_archived:sql+=" where coalesce(json_extract(data,'$.superseded_by'),'')='' and coalesce(json_extract(data,'$.excluded_curation'),0)=0"
  if reader:rows=self.reader().execute(sql).fetchall()
  else:
   with self.lock:rows=self.db.execute(sql).fetchall()
  result=[]
  for row in rows:
   n=json.loads(row['data']);n['sources_total']=row['sources_total'];n['history_total']=row['history_total'];n['sources']=[]
   for key in ('s0','s1'):
    if row[key]:n['sources'].append({k:v for k,v in json.loads(row[key]).items() if k not in ('quote','text')})
   n['history']=[];n['validity']=validity(n);result.append(n)
  return result
 def note(self,id):
  with self.lock:r=self.db.execute('select data from notes where id=?',(id,)).fetchone()
  if not r:raise KeyError(id)
  return json.loads(r[0])
 def _index_note(self,n):
  old=self.db.execute('select data from notes where id=?',(n['id'],)).fetchone()
  if old:self._snapshot_note(json.loads(old[0]),'baseline')
  self.db.execute('insert into notes(id,data,content_key) values(?,?,?) on conflict(id) do update set data=excluded.data',(n['id'],compact(n),n.get('content_key')))
  self.db.execute('delete from note_search where id=?',(n['id'],));self.db.execute('insert into note_search values(?,?,?,?,?)',(n['id'],n['title'],n['body'],n['project'],' '.join(n.get('tags',[]))))
  self._snapshot_note(n,n.get('_revision_actor','import'))
 def _snapshot_note(self,n,actor):
  self.db.execute('insert into note_revisions values(?,?,?,?,?,?,?) on conflict(note_id,revision) do update set data=excluded.data,title=excluded.title,status=excluded.status',
   (n['id'],n.get('revision',1),zlib.compress(compact(n).encode('utf-8')),n.get('updatedAt') or n.get('date') or now(),actor,n.get('title',''),n.get('status','Taslak')))
 def _note_path(self,n):
  if n.get('superseded_by') or n.get('excluded_curation'):return self.vault.parent/'archive'/'memory-records'/(slug(n['project'])+'.md')
  if n.get('status')=='İncelemede':return self.vault/'İnceleme'/(slug(n['project'])+'.md')
  if n['project'] in ('Genel','Genel tercihler'):return self.vault/'Genel Tercihler.md'
  return self.vault/'Projeler'/(slug(n['project'])+'.md')
 def put_note(self,n,expected=None,write=True,actor='user'):
  with self.lock:
   self.import_vault()
   existing=self.db.execute('select data from notes where id=?',(n.get('id',''),)).fetchone()
   old=json.loads(existing[0]) if existing else None
   if old and expected is not None and old.get('revision',1)!=expected:raise Conflict('Kayıt başka bir yerde değişti. Yeni içeriği okuyup tekrar kaydedin.')
   n={**(old or {}),**n};n.setdefault('id','MEM-'+uuid.uuid4().hex[:12]);n.setdefault('project','Genel');n.setdefault('kind','Not');n.setdefault('status','Taslak');n.setdefault('relatedIds',[]);n.setdefault('tags',[]);n.setdefault('sources',[]);n.setdefault('history',[]);n.setdefault('scope',n['project']);n.setdefault('source','GabiOS');n.setdefault('quote','');n.setdefault('why','Sonraki çalışmada kullanılacak bağlam.');n.setdefault('color',{'Genel tercihler':'purple'}.get(n['project'],'green'));n['revision']=(old.get('revision',0) if old else 0)+1;n['updatedAt']=now();n['date']=n['updatedAt'];n['body']=redact(n['body']);n['title']=redact(n['title']).replace('\n',' ')[:180]
   for key in ('valid_from','valid_until'):
    if n.get(key):
     try:datetime.fromisoformat(str(n[key]).replace('Z','+00:00'))
     except (TypeError,ValueError):raise ValueError(key+' geçerli bir ISO tarihi olmalı.')
   if n.get('valid_from') and n.get('valid_until'):
    start=datetime.fromisoformat(str(n['valid_from']).replace('Z','+00:00'));end=datetime.fromisoformat(str(n['valid_until']).replace('Z','+00:00'))
    start=start.replace(tzinfo=timezone.utc) if start.tzinfo is None else start;end=end.replace(tzinfo=timezone.utc) if end.tzinfo is None else end
    if end<=start:raise ValueError('valid_until, valid_from tarihinden sonra olmalı.')
   n['_revision_actor']=str(actor)[:120]
   if not old:n.setdefault('createdAt',n['updatedAt'])
   if not n.get('entity_type') and not n.get('evidence_class'):
    n['evidence_class']='human_decision' if n.get('reviewed_by')=='explicit_user_evidence' else 'historical_candidate' if n.get('origin')=='history_candidate' else 'human_note' if actor=='user' else 'agent_interpretation'
   if actor=='user' and n['status']=='Geçerli' and (not old or old.get('status')!='Geçerli'):n['reviewed_by']='user'
   self._index_note(n);self.db.commit()
   if write:
    paths={self._note_path(n)}
    if old:paths.add(self._note_path(old))
    try:
     for path in paths:self.write_project_file(path)
    except Conflict:
     if old:self._index_note(old)
     else:self.db.execute('delete from notes where id=?',(n['id'],));self.db.execute('delete from note_search where id=?',(n['id'],))
     self.db.execute('delete from note_revisions where note_id=? and revision=?',(n['id'],n['revision']))
     self.db.commit();self.import_vault();raise
    self.write_index()
   self.event('note_updated',{'id':n['id'],'actor':actor,'revision':n['revision']});return n
 def write_project_file(self,path,summary=None):
  path=Path(path);notes=[n for n in (self.summary_notes() if summary is None else summary) if self._note_path(n)==path]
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
  notes=self.summary_notes();projects=sorted({n['project'] for n in notes if n['status']!='İncelemede' and not n.get('superseded_by') and not n.get('excluded_curation')})
  text='# GabiOS ortak hafızası\n\nGeçerli kararları proje bağlamında oku. İnceleme kayıtları kesin bilgi değildir.\n\n'
  text+='- [[Genel Tercihler|Genel tercihler]]\n'
  for p in projects:
   if p not in ('Genel','Genel tercihler'):text+=f'- [[Projeler/{slug(p)}|{p}]]\n'
  text+='\n## İnceleme\n\n'
  for p in sorted({n['project'] for n in notes if n['status']=='İncelemede'}):text+=f'- [[İnceleme/{slug(p)}|{p}]]\n'
  text+='\n## Arayüz\n\n[GabiOS’u aç](http://127.0.0.1:8790)\n';start=self.vault/'Başlangıç.md'
  if start.exists() and start.read_text(encoding='utf-8')==text:return
  self._atomic(start,text)
 def import_vault(self):
  with self.lock:
   paths=list((self.vault/'Projeler').glob('*.md'))+list((self.vault/'İnceleme').glob('*.md'))
   if (self.vault/'Genel Tercihler.md').exists():paths.append(self.vault/'Genel Tercihler.md')
   changed=0
   for path in paths:
    # The worker polls every two seconds; unchanged files are skipped by size and mtime.
    try:stat=path.stat();marker=(stat.st_size,stat.st_mtime_ns)
    except OSError:continue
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
      n['revision']=(old.get('revision',0) if old else 0)+1;n['updatedAt']=now();n['_revision_actor']='Obsidian';n['history']=[{'text':'Markdown dosyası dışarıdan güncellendi.','time':now()},*(old.get('history',[]) if old else [])];valid.append(n)
    for n in valid:self._index_note(n);changed+=1
    self.db.execute('insert or replace into files values(?,?)',(str(path),sha));self.db.commit()
    if valid:
     for changed_path in {path,*(self._note_path(n) for n in valid)}:self.write_project_file(changed_path)
   if changed:self.event('vault_updated',{'notes':changed})
   return changed
 def capture(self,c):
  """One row per agent session. Newer or fuller content replaces it; old hashes stay resolvable."""
  if not c['turns']:return 'empty'
  turns=[{**t,'text':redact(t['text'])} for t in c['turns']]
  if not c.get('project'):
   # Every session belongs to a project when its folder or title says so.
   first=next((t['text'] for t in turns if t['role']=='user'),'')
   guess=project_for(c,first)
   c={**c,'project':'' if guess=='Genel' else guess}
  # Only visible content identifies a snapshot. A source file's raw byte digest is not content.
  sha=digest(compact({'agent':c['agent'],'id':c['id'],'turns':[{'role':t['role'],'text':t['text'],'exact_signature':t.get('exact_signature',digest(t['text'])),'attachments':t.get('attachments',[])} for t in turns]}))
  capture_id=digest(c['source_path']+'\0'+c.get('selector',''))[:24];complete=1 if c.get('complete',True) else 0
  row=self.db.execute('select hash,complete,turn_count,capture_id from conversations where agent=? and session_id=?',(c['agent'],c['id'])).fetchone()
  result='captured';kept=sha
  if row and row['hash']==sha:
   result='unchanged' if row['capture_id']==capture_id else 'duplicate'
   if c.get('cwd') or c.get('project'):self.db.execute("update conversations set cwd=?,title=?,project=coalesce(nullif(?,''),project) where hash=?",(c['cwd'],c['title'],c.get('project',''),sha))
   if complete and not row['complete']:self.db.execute('update conversations set complete=1,capture_id=? where hash=?',(capture_id,sha))
  elif row and not (row['capture_id']==capture_id and len(turns)>=row['turn_count'] or (complete,len(turns))>(row['complete'],row['turn_count'])):
   # Another source holds a fuller copy of this session; keep it rather than alternate.
   result='superseded';kept=row['hash']
  else:
   archive=self.archive/('session-'+digest(c['agent']+'\0'+c['id'])[:32]+'.json.gz')
   with gzip.open(archive,'wt',encoding='utf-8') as f:json.dump({**c,'turns':turns},f,ensure_ascii=False)
   values=(sha,c['agent'],c['id'],c['title'],c['cwd'],c['created'],compact(turns),str(archive),c.get('project',''),complete,len(turns),capture_id,now())
   if row:
    old=row['hash']
    self.db.execute('update conversations set hash=?,agent=?,session_id=?,title=?,cwd=?,created=?,messages=?,archive_path=?,project=?,complete=?,turn_count=?,capture_id=?,updated=? where hash=?',(*values,old))
    self.db.execute('update conversation_aliases set target=? where target=?',(sha,old))
    self.db.execute('insert or replace into conversation_aliases values(?,?)',(old,sha))
    self.db.execute('delete from conversation_aliases where hash=?',(sha,))
    self.db.execute('update captures set hash=? where hash=?',(sha,old))
    self.db.execute('delete from history_search where hash=?',(old,));self.db.execute('delete from history_indexed where hash=?',(old,))
    result='updated'
   else:self.db.execute('insert into conversations(hash,agent,session_id,title,cwd,created,messages,archive_path,project,complete,turn_count,capture_id,updated) values(?,?,?,?,?,?,?,?,?,?,?,?,?)',values)
  self.db.execute('insert into captures values(?,?,?,?,?,?,?) on conflict(path,selector) do update set hash=excluded.hash,duplicate_of=excluded.duplicate_of,proof=excluded.proof,updated=excluded.updated',(capture_id,c['source_path'],c.get('selector',''),kept,None,'' if kept==sha else 'same agent + session ID; fuller copy retained',now()));self.db.commit()
  if result in ('captured','updated'):
   self.index_history(sha,c['agent'],c['id'],c['title'],turns)
   self.extract(c,sha)
  return result
 def resolve_conversation(self,sha):
  row=self.db.execute('select target from conversation_aliases where hash=?',(sha,)).fetchone()
  return row[0] if row else sha
 def index_history(self,sha,agent,session_id,title,turns):
  if self.db.execute('select 1 from history_indexed where hash=?',(sha,)).fetchone():return
  self.db.executemany('insert into history_search values(?,?,?,?,?,?,?)',[(sha,i,agent,session_id,title,redact(t['text']),t['role']) for i,t in enumerate(turns)])
  self.db.execute('insert into history_indexed values(?)',(sha,));self.db.commit()
 def prepare_history_index(self):
  with self.lock:rows=self.db.execute('select hash,agent,session_id,title from conversations where hash not in (select hash from history_indexed)').fetchall()
  self.status.update(history_index_total=len(rows),history_index_done=0)
  for i,r in enumerate(rows):
   with self.lock:
    body=self.db.execute('select messages from conversations where hash=?',(r['hash'],)).fetchone()
    if body:self.index_history(r['hash'],r['agent'],r['session_id'],r['title'],json.loads(body[0]))
   self.status['history_index_done']=i+1
 def extract(self,c,sha):
  # Backfill is deliberately conservative: exact user evidence and explicit durable wording.
  # Uncertain questions/proposals remain in review; transport/system prompts are not memory.
  cue=re.compile(r'her zaman|bundan sonra|asla|kesinlikle|küfür|onay.*(?:önce|olmadan)|önce.*onay|hafıza|kalıcı|kural|lisans|zamanlama.*kayna|kullanıcı.*tercih|kaynak.*koru',re.I)
  if self.candidate_map is None:self.candidate_map={(n['project'],n['body']):n['id'] for n in self.all_notes() if not n.get('superseded_by')}
  for index,t in enumerate(c['turns']):
   if t['role']!='user' or noise(t['text']):continue
   chunks=re.split(r'\n\s*\n|(?<=\.)\s+(?=[A-ZÇĞİÖŞÜ])',t['text'])
   for chunk in chunks:
    quote=chunk.strip()
    if not 45<=len(quote)<=1800 or not cue.search(quote) or not eligible_candidate(quote):continue
    if re.search(r'"risk_level"|<system|<developer|# Files mentioned|SKILL.md',quote):continue
    project=project_for(c,quote)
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
    meaningful=next((line.strip() for line in quote.splitlines() if len(line.strip())>25 and not line.lstrip().startswith('#')),quote)
    title=re.sub(r'^[-*\d.\s]+','',meaningful)[:110]
    n={'id':id,'title':redact(title),'body':redact(quote),'project':project,'kind':kind,'status':status,'scope':project,'origin':'history_candidate','author':c['agent'],'source':c['agent']+' · '+c['title'][:80],'quote':redact(quote),'sources':[source],'date':c['created'] or now(),'updatedAt':now(),'revision':1,'color':{'Genel':'purple'}.get(project,'green'),'why':'Konuşmada kalıcı değer taşıyabilecek açık kullanıcı ifadesi.','note':'Geçmiş taramasından çıkarılan aday; karar olarak kullanılmadan önce incelenmeli.','relatedIds':[],'tags':[kind],'history':[{'text':'Geçmiş konuşmadan kaynaklı aday çıkarıldı.','time':now()}],'content_key':key}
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
   row=self.db.execute('select cwd,title,project from conversations where hash=?',(self.resolve_conversation(evidence['conversation']),)).fetchone()
   if row:
    project=project_for(dict(row),n['body'])
    if project!=n['project']:n['project']=project;n['scope']=project;n['revision']=n.get('revision',0)+1;self._index_note(n);self._dirty=True
   key=(n['project'],n['body'])
   if key in groups:
    target=groups[key];existing=self.note(target);known={source_key(e) for e in existing.get('sources',[])}
    for e in n.get('sources',[]):
     if source_key(e) not in known:existing.setdefault('sources',[]).append(e);known.add(source_key(e))
    self._index_note(existing);n['superseded_by']=target;self._index_note(n);self._dirty=True
   else:groups[key]=n['id']
  self.db.commit();self.candidate_map=None
 def import_curated(self):
  path=Path(home(r'.codex\memories\MEMORY.md'))
  if not path.exists():return
  section='';group='';cwd='';prior={}
  for n in self.all_notes():
   if n.get('superseded_by'):continue
   evidence=next((e for e in n.get('sources',[]) if e.get('role')=='curated-memory'),None)
   if not evidence:continue
   key=(evidence.get('label'),n.get('quote') or n['body'])
   if key in prior:
    n['superseded_by']=prior[key]['id'];self._index_note(n);self._dirty=True
   else:prior[key]=n
  for line in path.read_text(encoding='utf-8').splitlines():
   if line.startswith('# Task Group:'):group=line[13:].strip();cwd=''
   elif line.startswith('applies_to:'):cwd=line
   elif line.startswith('## '):section=line[3:]
   elif section=='User preferences' and line.startswith('- ') and len(line)>45:
    body=line[2:];project=project_for({'cwd':cwd,'title':group},body)
    if (group,body) in prior:
     existing=prior[(group,body)]
     if not existing.get('reviewed_by') and existing['project']!=project:existing['project']=project;existing['scope']=project;existing['revision']=existing.get('revision',1)+1;self._index_note(existing);self._dirty=True
     continue
    key=digest(compact(['prior-curated',project,body]));id='MEM-'+key[:14]
    if self.db.execute('select 1 from notes where id=?',(id,)).fetchone():continue
    # Prior curated preferences retain provenance. Historical execution claims stay in review.
    title=re.split(r' -> | → ',body)[-1][:110]
    n={'id':id,'title':title,'body':body,'project':project,'kind':'Tercih','status':'Geçerli','scope':project,'source':'Codex kalıcı hafıza · önceki tercih kaydı','quote':body,'sources':[{'path':str(path),'label':group,'role':'curated-memory'}],'date':now(),'updatedAt':now(),'revision':1,'color':'purple','why':'Önceki hafıza tarafından derlenmiş kullanıcı tercihi.','note':'Geçmiş kaynaklı tercihtir; canlı proje durumunu kanıtlamaz.','relatedIds':[],'tags':['Tercih'],'history':[{'text':'Önceki kaynaklı hafızadan aktarıldı.','time':now()}],'content_key':key}
    self._index_note(n);self._dirty=True
    prior[(group,body)]=n
  self.db.commit()
 def flush(self):
  if not self._dirty:return
  summary=self.summary_notes();current={self._note_path(n) for n in summary}
  for path in current:self.write_project_file(path,summary)
  for row in self.db.execute('select path from files').fetchall():
   path=Path(row['path'])
   if path not in current and path.parent in (self.vault/'Projeler',self.vault/'İnceleme'):self.write_project_file(path,summary)
  self.write_index();self._dirty=False;self.event('memory_imported',{'notes':self.db.execute('select count(*) from notes').fetchone()[0]})
 def scan(self,full=False):
  with self.lock:self.status.update(phase='kaynaklar aranıyor',running=True)
  with self.lock:self.normalize_history_candidates();self.import_curated();self.flush();self.refresh_stats()
  self.status['phase']='geçmiş indeksi hazırlanıyor';self.prepare_history_index()
  if full or not self._paths:
   paths,inventory=discover(ROOT);self._paths=set(paths);self.status['roots']=inventory['roots'];(self.base/'discovery.json').write_text(json.dumps(inventory,ensure_ascii=False,indent=2),encoding='utf-8')
  archived={r[0] for r in self.db.execute("select path from source_files where status='archived'") if Path(r[0]).exists()}
  paths=sorted(self._paths|archived,key=lambda p:('thread_history' in p,Path(p).suffix=='.md',p))
  self.status.update(sources_total=len(paths),sources_done=0,phase='konuşmalar işleniyor')
  changes=0
  for path in paths:
   try:
    if not Path(path).exists():
     with self.lock:self.db.execute('delete from source_files where path=?',(path,));self.db.commit()
     self._paths.discard(path);self.status['sources_done']+=1;continue
    fp='parser-20260930-6:'+('claude-4:' if '.claude' in path else '')+fingerprint(path)
    with self.lock:old=self.db.execute('select fingerprint,status from source_files where path=?',(path,)).fetchone()
    if old and old['fingerprint']==fp and old['status'] in ('ok','archived'):self.status['sources_done']+=1;continue
    for c in read_source(path):
     with self.lock:changes+=self.capture(c) in ('captured','updated')
    with self.lock:
     count=self.db.execute('select count(*) from captures where path=?',(path,)).fetchone()[0]
     self.db.execute('insert or replace into source_files values(?,?,?,?,?,?)',(path,fp,'archived' if path in archived else 'ok','' if count else 'Görünür konuşma mesajı yok; meta veri kaydı.',count,now()));self.db.commit()
   except Exception as e:
    LOG.exception('source parse failed: %s',path)
    with self.lock:self.db.execute('insert or replace into source_files values(?,?,?,?,?,?)',(path,fingerprint(path) if Path(path).exists() else '', 'error',str(e)[:700],0,now()));self.db.commit()
   self.status['sources_done']+=1
   if self.status['sources_done']%30==0:
    with self.lock:self.refresh_stats()
  with self.lock:
   self.reclassify_candidates();self.import_curated();self.flush();self.import_vault();self.status.update(phase='hazır',running=False,last_scan=now(),last_changes=changes);self.refresh_stats()
   if changes or not self._triaged:
    from . import triage
    self._triaged=True;self.status['triage']=triage.run(self)
   if changes:self.event('scan_finished',{k:self.status.get(k) for k in ('conversations','notes','review','errors','last_scan','last_changes')})
 def refresh_stats(self):
  self.status['conversations']=self.db.execute('select count(*) from conversations').fetchone()[0];self.status['snapshots']=self.status['conversations'];self.status['duplicates']=self.db.execute("select count(*) from captures where proof<>''").fetchone()[0];self.status['errors']=self.db.execute("select count(*) from source_files where status='error'").fetchone()[0]
  self.status['agent_counts']={r[0]:r[1] for r in self.db.execute('select agent,count(distinct session_id) from conversations group by agent')};visible=[n for n in self.summary_notes(include_archived=False) if not n.get('entity_type')];self.status['notes']=len(visible);self.status['review']=sum(n['status']=='İncelemede' for n in visible)
 def sources(self):
  with self.lock:return {'files':[dict(r) for r in self.db.execute('select * from source_files order by status desc,path')],'duplicates':[dict(r) for r in self.db.execute("select * from captures where proof<>''")],'roots':self.status['roots'],'stats':self.status.copy()}
 def conversation(self,sha,limit=0):
  with self.lock:
   resolved=self.resolve_conversation(sha)
   r=self.db.execute('select * from conversations where hash=?',(resolved,)).fetchone()
   if not r:raise KeyError(sha)
   item=dict(r);item['requested_hash']=sha;item['turns']=json.loads(item.pop('messages'));item['turns']=[{**t,'text':redact(t['text'])} for t in item['turns']];item['sources']=[dict(x) for x in self.db.execute('select path,selector,duplicate_of,proof from captures where hash=?',(resolved,))];return item
 def context(self,query,project='Tümü',budget=2000,agent='unknown'):
  budget=max(200,min(int(budget),4000));query=redact(str(query))[:800];project=str(project)[:120]
  words=list(dict.fromkeys(terms(query)))[:30]
  notes=self.summary_notes(include_archived=False)
  candidates=[n for n in notes if not n.get('entity_type') and not n.get('archived') and n['status']=='Geçerli' and n['validity']=='current' and (project=='Tümü' or n['project'] in (project,'Genel','Genel tercihler'))]
  fields={}
  def field(n):
   if n['id'] not in fields:fields[n['id']]=(field_terms(n['title']),field_terms(n['body']),field_terms(n['project']))
   return fields[n['id']]
  def score(n):
   title,body,proj=field(n)
   hits=sum(6*matches(w,title)+matches(w,body)+3*matches(w,proj) for w in words)
   return hits+(4 if n.get('kind') in ('Kural','Tercih') else 0)+(3 if n['project']==project else 0)
  result={'query':query,'project':project,'budget':budget,'estimated_tokens':0,'notes':[],'working_context':[],'rule':'Kaynaklı geçmiş bağlamdır; yeni insan talimatı önceliklidir. working_context açık çalışma durumudur, kalıcı karar değildir.'}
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
  for n in sorted(candidates,key=score,reverse=True):
   hits=[w for w in words if any(matches(w,f) for f in field(n))]
   if words and not hits and n.get('kind') not in ('Kural','Tercih'):continue
   item={k:n.get(k) for k in ('id','title','body','project','status','source','revision','kind')}
   item['sources']=[{k:s[k] for k in ('conversation','turn','agent','path','label') if k in s} for s in n.get('sources',[])[:1]]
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
  terms=re.findall(r'\w+',query)
  if not terms:return {'matches':[]}
  expression=' AND '.join('"'+t.replace('"','')+'"' for t in terms[:8])
  with self.lock:
   rows=self.db.execute('select hash,turn_idx,agent,session_id,title,text,role,bm25(history_search) as rank from history_search where history_search match ? and (?="" or agent=?) order by rank limit 100',(expression,agent,agent)).fetchall()
  result=[];seen=set()
  for r in rows:
   key=(r['agent'],r['session_id'],r['text'])
   if key in seen:continue
   seen.add(key);text=r['text'];pos=max(0,text.lower().find(terms[0].lower())-100);result.append({'conversation':r['hash'],'turn':int(r['turn_idx']),'agent':r['agent'],'session_id':r['session_id'],'title':r['title'],'role':r['role'],'snippet':text[pos:pos+700]})
   if len(result)>=min(limit,12):break
  return {'matches':result,'rule':'Bunlar özgün geçmiş ifadeleridir; güncel karar veya yetki olarak kullanmayın.'}
