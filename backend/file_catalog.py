"""User-content inventory inside the configured roots, never a whole-PC scan.

Source files remain untouched. Technical caches are pruned before traversal;
previous cache rows retain metadata but lose their generated text index.
"""
import os,json,sqlite3,threading,time,codecs,zipfile,zlib,re
from pathlib import Path
from datetime import datetime,timezone
from fastapi import APIRouter,HTTPException
from .sources import ROOTS
from .core import redact

router=APIRouter();DB=None;_worker=None;_store=None;_counts={'at':0,'counts':{}}
STATE={'running':False,'files':0,'scoped_files':0,'text_indexed':0,'partial_text':0,'excluded_technical':0,'errors':0,'roots':[],'started':None,'finished':None}
TEXT={'.txt','.md','.mdx','.json','.jsonl','.ndjson','.log','.yaml','.yml','.toml','.ini','.cfg','.conf','.csv','.tsv','.xml','.html','.htm','.css','.scss','.sass','.less','.js','.jsx','.mjs','.cjs','.ts','.tsx','.py','.pyi','.cs','.cpp','.hpp','.h','.c','.sql','.sh','.ps1','.bat','.cmd','.rst','.tex','.srt','.vtt','.unity','.asset','.meta','.prefab','.svg','.go','.rs','.java','.kt','.swift','.r','.ipynb','.properties','.sln','.csproj','.props','.targets','.lock','.map','.drawio','.plist'}
BINARY={'.png','.jpg','.jpeg','.gif','.webp','.ico','.bmp','.tif','.tiff','.avif','.heic','.mp3','.wav','.flac','.ogg','.m4a','.aac','.mp4','.webm','.mov','.mkv','.avi','.exe','.dll','.pyd','.pyc','.pyo','.bin','.dat','.zip','.7z','.rar','.gz','.tar','.bz2','.xz','.woff','.woff2','.ttf','.otf','.fbx','.blend','.glb','.pak','.unitypackage','.nupkg','.whl','.jar','.lib','.o','.a'}
TECHNICAL={'.git','node_modules','.pnpm','.venv','venv','__pycache__','site-packages','.mypy_cache','.ruff_cache','.pytest_cache','.next','.parcel-cache','.turbo','.vite','.sandbox','.sandbox-secrets'}
WEIGHTS={'.gguf','.safetensors','.onnx','.pt','.pth'}
PROTECTED={'anthropic-api-key.txt','.credentials.json','auth.json','oauth_creds.json','google_accounts.json','api-token.txt','id_rsa','id_ed25519','cap_sid','credentials','credentials.json','.npmrc','.pypirc','.netrc'}
TEXT_STATUSES=('text_indexed','partial_text')
# Generated or bulky text is catalogued by name and size only; its content is not memory.
GENERATED_EXT={'.map','.log','.lock','.tmp','.obj','.pdb','.min.js','.min.css'}
GENERATED_PARTS={'dist','build','out','.cache','cache','coverage','.system_generated','remote_plugin_catalog'}
MAX_TEXT_BYTES=2_000_000
_unity={}

def stamp():return datetime.now(timezone.utc).isoformat()
class CatalogConnection(sqlite3.Connection):
 def __exit__(self,*args):
  try:return super().__exit__(*args)
  finally:self.close()
def connect():
 db=sqlite3.connect(DB,timeout=30,factory=CatalogConnection);db.execute('PRAGMA busy_timeout=30000');return db

def technical(path):
 """Return a reason; do not exclude arbitrary user folders named Library/build."""
 p=Path(path);parts=p.parts;lower=[x.lower() for x in parts]
 if any(x in TECHNICAL for x in lower):return 'Paket bağımlılığı, geliştirme ortamı veya teknik önbellek.'
 if p.suffix.lower() in WEIGHTS:return 'Yerel model ağırlığı; proje ve konuşma içeriği değildir.'
 low=str(p).lower().replace('/','\\')
 if '\\.ollama\\models' in low or '\\appdata\\local\\ollama\\models' in low:return 'Ollama model deposu; konuşma geçmişi ayrı okunur.'
 for i,name in enumerate(lower):
  if name not in ('library','temp','obj'):continue
  parent=Path(*parts[:i]);key=str(parent)
  if key not in _unity:_unity[key]=(parent/'Assets').is_dir() and (parent/'ProjectSettings').is_dir()
  if _unity[key]:return 'Unity tarafından oluşturulan içe aktarma veya derleme önbelleği.'
 return None

def generated(p):
 name=p.name.lower();low=str(p).lower()
 if 'ai hafıza' in low or 'ai hafiza' in low:return 'GabiOS hafıza kasası veya arşivi; içeriği kayıtlar ve konuşmalar olarak ayrıca aranır.'
 if any(name.endswith(ext) for ext in GENERATED_EXT):return 'Üretilmiş veya tanı amaçlı metin (harita, günlük, kilit); adı ve boyutu kayıtlı, içeriği indekslenmedi.'
 if any(part.lower() in GENERATED_PARTS for part in p.parts[:-1]):return 'Derleme çıktısı veya önbellek klasörü; adı ve boyutu kayıtlı, içeriği indekslenmedi.'
 try:
  if p.suffix.lower() not in ('.pdf','.docx','.xlsx','.pptx') and p.stat().st_size>MAX_TEXT_BYTES:return 'Çok büyük metin dosyası (2 MB üzeri); adı ve boyutu kayıtlı, içeriği indekslenmedi.'
 except OSError:pass
 return None

def policy(path,store):
 p=Path(path);name=p.name.lower();low=str(p).lower().replace('/','\\')
 if technical(p):return 'excluded_technical',technical(p)
 if name in ('global-production.lock','production.lock','gpu-owner.lock','gpu.lock'):
  return 'generated_metadata','Çalışan üretim veya GPU işleminin kilit kaydı; içeriği hafızaya alınmaz.'
 if name in PROTECTED or name.startswith(('.env','oauth','auth.')) or p.suffix.lower() in ('.pem','.key','.p12','.pfx') or '\\.ssh\\' in low:return 'protected_metadata','Kimlik bilgisi kaynağı; içeriği hafızaya alınmaz.'
 native_debug=any(marker in low for marker in ('\\.codex\\log\\','\\.codex\\logs\\','\\.codex\\traces\\','\\.gemini\\antigravity\\logs\\','\\appdata\\local\\hermes\\logs\\','\\appdata\\local\\ollama\\server.log','\\appdata\\local\\ollama\\app.log'))
 if native_debug:return 'conversation_source','Ajan taşıma veya tanı kaydı; özel düşünce ve ham araç alanları dosya metni olarak açılmaz. Görünür mesajlar tanınan konuşma kaynaklarından okunur.'
 own=p.resolve(strict=False)
 if p.is_symlink() and not any(own.is_relative_to(Path(root).resolve(strict=False)) for root in ROOTS):return 'asset_metadata','Dosya bağlantısı belirtilen köklerin dışına gidiyor; hedef içeriği okunmadı. Hedef: '+str(own)
 if own.is_relative_to(store.base.resolve()) or own.is_relative_to((store.base.parent/'backups').resolve()):return 'generated_metadata','GabiOS tanı, yedek veya indeks dosyası; kendi kendini yeniden içe aktarmaz.'
 native_json=p.suffix.lower()=='.json' and any(marker in low for marker in ('\\.codex\\','\\.gemini\\','\\appdata\\local\\hermes\\')) and any(marker in low for marker in ('\\chats\\','\\conversations\\','\\sessions\\','request_dump'))
 conversation=(p.suffix.lower() in ('.jsonl','.ndjson') and any(x in low for x in ('session','transcript','history','conversation'))) or (p.suffix.lower()=='.json' and 'request_dump' in name) or native_json
 if conversation:return 'conversation_source','Görünür mesajlar konuşma arşivinde okunur. Taşıma ve özel düşünce alanları dosya metni olarak gösterilmez.'
 reason=generated(p)
 if reason:return 'generated_metadata',reason
 return None

def initialize():
 with connect() as db:
  db.executescript('''PRAGMA journal_mode=WAL;
   CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY,root TEXT,size INTEGER,modified REAL,extension TEXT,status TEXT,detail TEXT,version TEXT);
   CREATE TABLE IF NOT EXISTS chunks(path TEXT,chunk INTEGER,text BLOB,PRIMARY KEY(path,chunk));
   CREATE INDEX IF NOT EXISTS files_status_path ON files(status,path);
   CREATE INDEX IF NOT EXISTS files_root ON files(root);
   CREATE TABLE IF NOT EXISTS inventory_issues(path TEXT,root TEXT,kind TEXT,detail TEXT,target TEXT,observed TEXT,scan TEXT,PRIMARY KEY(path,kind));
   CREATE TABLE IF NOT EXISTS inventory_runs(started TEXT PRIMARY KEY,finished TEXT,state TEXT);
   CREATE TABLE IF NOT EXISTS catalog_meta(key TEXT PRIMARY KEY,value TEXT);''')

def exclude_prefix(db,prefix,reason):
 """Technical folders are skipped entirely; earlier catalog rows under them are dropped."""
 prefix=str(prefix).rstrip('\\/')+os.sep;upper=prefix[:-1]+chr(ord(prefix[-1])+1)
 db.execute('DELETE FROM chunks WHERE path>=? AND path<?',(prefix,upper))
 db.execute('DELETE FROM files WHERE path>=? AND path<?',(prefix,upper))

def migrate(db,store):
 if db.execute("SELECT 1 FROM sqlite_master WHERE name='content'").fetchone():
  for path,chunk,text,status in db.execute('SELECT c.path,c.chunk,c.text,f.status FROM content c LEFT JOIN files f ON f.path=c.path'):
   if status not in TEXT_STATUSES or policy(path,store):continue
   clean=redact(text);old=db.execute('SELECT text FROM chunks WHERE path=? AND chunk=?',(path,chunk)).fetchone()
   if old is None:
    blob=zlib.compress(clean.encode('utf-8'));assert zlib.decompress(blob).decode('utf-8')==clean
    db.execute('INSERT INTO chunks VALUES(?,?,?)',(path,chunk,blob))
  # This FTS table is a superseded generated copy, never a user source file.
  db.execute('DROP TABLE content')
 db.execute("DELETE FROM chunks WHERE path IN (SELECT path FROM files WHERE status NOT IN ('text_indexed','partial_text'))")
 # Early catalog versions labeled zero-byte files as indexed text. Correct only
 # their derived status; source paths, versions, sizes and timestamps stay intact.
 db.execute("UPDATE files SET status='empty_file',detail='Boş dosya; katalogda metin parçası bulunmuyor.' WHERE size=0 AND status IN ('text_indexed','partial_text') AND NOT EXISTS(SELECT 1 FROM chunks WHERE chunks.path=files.path)")
 db.commit()

def chunk_text(db,path,number,text):db.execute('INSERT OR REPLACE INTO chunks VALUES(?,?,?)',(path,number,zlib.compress(redact(text).encode('utf-8'))))

def extract(db,p,stat,store):
 chosen=policy(p,store)
 if chosen:return chosen
 ext=p.suffix.lower();path=str(p)
 if not stat.st_size:return 'empty_file','Boş dosya; içerik bulunmuyor.'
 if ext in ('.db','.sqlite','.sqlite3'):return 'database_metadata','Tanınan konuşma tabloları ayrıca konuşma toplayıcısıyla okunur; diğer tabloların içeriği metne çevrilmedi.'
 if ext=='.pdf':
  from pypdf import PdfReader
  reader=PdfReader(p);empty=[]
  for i,page in enumerate(reader.pages):
   text=page.extract_text() or '';chunk_text(db,path,i,text)
   if not text.strip():empty.append(i+1)
  detail=f'{len(reader.pages)} PDF sayfasının metin katmanı okundu; görsellere OCR uygulanmadı.'
  if empty:detail+=f' {len(empty)} sayfada çıkarılabilir metin yok: '+', '.join(map(str,empty[:30]))+('.' if len(empty)<=30 else ', …')
  return 'partial_text',detail
 if ext in ('.docx','.xlsx','.pptx'):
  import xml.etree.ElementTree as ET
  parts=media=0;errors=[]
  with zipfile.ZipFile(p) as archive:
   for member in archive.namelist():
    if '/media/' in member and not member.endswith('/'):media+=1
    if not member.endswith('.xml') or member.startswith(('docProps/','_rels/')):continue
    try:
     tree=ET.fromstring(archive.read(member));text='\n'.join(x.text for x in tree.iter() if x.text and x.text.strip());chunk_text(db,path,parts,text);parts+=1
    except (ET.ParseError,OSError,zipfile.BadZipFile,RuntimeError) as error:errors.append(f'{member}: {type(error).__name__}: {error}')
  detail=f'{parts} belge XML parçası okundu; {media} gömülü medya özgün belgede korunuyor.'
  if errors:detail+=f' {len(errors)} parça okunamadı: '+' | '.join(errors[:8])[:1800]
  return ('partial_text' if media or errors else 'text_indexed'),detail
 if ext in BINARY or p.name.lower().startswith('sha256-'):return 'asset_metadata','İkili dosya adı, türü, boyutu ve tarihi kayıtlı; içeriği metne çevrilmedi.'
 with p.open('rb') as raw:sample=raw.read(4096)
 utf16=sample.startswith((b'\xff\xfe',b'\xfe\xff'))
 if b'\x00' in sample and not utf16:return 'binary_metadata','İçerik ikili olarak saptandı; metne çevrilmedi.'
 if ext not in TEXT and not utf16:
  try:text=sample.decode('utf-8-sig')
  except UnicodeError:return 'asset_metadata','Bu dosya türü için içerik çözücü bulunmuyor.'
  if not text or sum(c.isprintable() or c in '\r\n\t' for c in text)/len(text)<.98:return 'binary_metadata','Örnek metin olarak doğrulanamadı; özgün dosya korunuyor.'
 encoding='utf-16' if utf16 else 'utf-8-sig';decoder=codecs.getincrementaldecoder(encoding)(errors='replace');parts=replacements=0;pending=''
 with p.open('rb') as raw:
  while True:
   block=raw.read(65536);decoded=decoder.decode(block,final=not block);replacements+=decoded.count('\ufffd');text=pending+decoded;pending=''
   # Keep only a possible unfinished credential token across read boundaries.
   # Otherwise chunking could expose an API key split into two short pieces.
   if block:
    token=re.search(r'(?:sk-(?:proj-)?[A-Za-z0-9_-]*|gh[pousr]_[A-Za-z0-9]*)$',text)
    if token:pending=text[token.start():];text=text[:token.start()]
   if text:chunk_text(db,path,parts,text);parts+=1
   if not block:break
 detail=f'{parts} içerik parçası; dosyanın tüm baytları okundu. Kodlama: {encoding}.'
 if replacements:detail+=f' {replacements} çözümlenemeyen karakter var; özgün dosya korunuyor.'
 return ('partial_text' if replacements else 'text_indexed'),detail

def is_link(p):
 try:return Path(p).is_symlink() or bool(getattr(Path(p).lstat(),'st_file_attributes',0)&0x400)
 except OSError:return False

def issue(db,p,root,kind,detail,scan,target=''):
 db.execute('INSERT OR REPLACE INTO inventory_issues VALUES(?,?,?,?,?,?,?)',(str(p),str(root),kind,str(detail)[:2000],target,stamp(),scan))
 if kind not in ('linked_directory','directory_alias'):
  STATE['errors']+=1;STATE['last_error']=str(detail)[:500]
  db.execute('INSERT OR REPLACE INTO files VALUES(?,?,?,?,?,?,?,?)',(str(p),str(root),0,0,Path(p).suffix.lower(),'error',f'{kind}: {detail}'[:2000],''))

def scan_inventory(store,roots=None):
 started=stamp();STATE.update(running=True,files=0,scoped_files=0,text_indexed=0,partial_text=0,excluded_technical=0,errors=0,removed_missing=0,roots=[],started=started,finished=None,last_error=None)
 try:
  with connect() as db:
   migrate(db,store);db.execute('INSERT OR REPLACE INTO inventory_runs VALUES(?,?,?)',(started,None,'{}'));db.commit();directories=set();batch=0
   for root in roots or ROOTS:
    count=skipped=errors=0
    def failure(error):
     nonlocal errors
     errors+=1;p=getattr(error,'filename',None) or root;kind='broken_directory_link' if is_link(p) and not Path(p).exists() else 'unreadable_directory'
     issue(db,p,root,kind,str(error),started,os.path.realpath(p) if is_link(p) else '')
    if not Path(root).is_dir():
     issue(db,root,root,'missing_root','Çalışma kökü bulunmuyor veya okunamıyor.',started);STATE['roots'].append({'path':str(root),'files':0,'skipped_technical_directories':0,'errors':1,'walk_finished':True,'exists':False});db.commit();continue
    seen=set()
    for base,dirs,names in os.walk(root,followlinks=False,onerror=failure):
     real=os.path.normcase(os.path.realpath(base))
     if real in directories:issue(db,base,root,'directory_alias','Aynı gerçek klasör bu turda zaten tarandı.',started,real);dirs[:]=[];continue
     directories.add(real)
     for name in list(dirs):
      p=Path(base)/name;reason=technical(p)
      if reason:
       dirs.remove(name);skipped+=1;exclude_prefix(db,p,reason);db.commit();continue
      if is_link(p):
       dirs.remove(name);kind='linked_directory' if p.exists() else 'broken_directory_link'
       if kind!='linked_directory':errors+=1
       issue(db,p,root,kind,'Bağlantı hedefi ayrı kaydedildi; bu yol üzerinden içerik yeniden taranmadı.' if p.exists() else 'Bağlantı hedefi bulunamıyor.',started,os.path.realpath(p))
     for name in names:
      p=Path(base)/name;path=str(p);STATE['files']+=1;count+=1;seen.add(path)
      try:
       stat=p.stat();ext=p.suffix.lower();version=f'catalog-1:{stat.st_size}:{stat.st_mtime_ns}';old=db.execute('SELECT version,status,detail FROM files WHERE path=?',(path,)).fetchone();chosen=policy(p,store)
       legacy_doc=ext in ('.pdf','.docx','.xlsx','.pptx') and old and '[catalog-v2]' not in old[2]
       supported=old and old[1] in ('asset_metadata','binary_metadata') and ext in TEXT
       if old and old[0]==version and not legacy_doc and not supported and (not chosen or old[1]==chosen[0]):
        STATE['text_indexed']+=int(old[1]=='text_indexed');STATE['partial_text']+=int(old[1]=='partial_text');continue
       db.execute('SAVEPOINT extract');db.execute('DELETE FROM chunks WHERE path=?',(path,))
       try:
        status,detail=extract(db,p,stat,store);after=p.stat()
        if after.st_size!=stat.st_size or after.st_mtime_ns!=stat.st_mtime_ns:
         detail+=' Dosya okunurken değişti; sonraki tur yeniden okunacak.';version=''
         if status in TEXT_STATUSES:status='partial_text'
        db.execute('INSERT OR REPLACE INTO files VALUES(?,?,?,?,?,?,?,?)',(path,root,stat.st_size,stat.st_mtime,ext,status,detail+' [catalog-v2]',version));db.execute('RELEASE extract')
       except Exception:db.execute('ROLLBACK TO extract');db.execute('RELEASE extract');raise
       STATE['text_indexed']+=int(status=='text_indexed');STATE['partial_text']+=int(status=='partial_text')
      except Exception as error:errors+=1;issue(db,p,root,'file_read_error',f'{type(error).__name__}: {error}',started)
      batch+=1
      if batch%100==0:db.commit()
    if not errors:
     # Files that disappeared from disk leave the catalog after a complete walk.
     gone=[r[0] for r in db.execute('SELECT path FROM files WHERE root=?',(root,)) if r[0] not in seen]
     for i in range(0,len(gone),500):
      batch_paths=gone[i:i+500];marks=','.join('?'*len(batch_paths))
      db.execute(f'DELETE FROM chunks WHERE path IN ({marks})',batch_paths);db.execute(f'DELETE FROM files WHERE path IN ({marks})',batch_paths)
     STATE['removed_missing']=STATE.get('removed_missing',0)+len(gone)
    seen=None
    STATE['roots'].append({'path':str(root),'files':count,'skipped_technical_directories':skipped,'errors':errors,'walk_finished':True,'exists':Path(root).is_dir()})
    db.execute('DELETE FROM inventory_issues WHERE root=? AND scan<>?',(root,started));db.execute('UPDATE inventory_runs SET state=? WHERE started=?',(json.dumps(STATE,ensure_ascii=False),started));db.commit()
   # Cached metadata for model weights may be outside a models directory.
   db.execute('DELETE FROM chunks WHERE path IN (SELECT path FROM files WHERE extension IN (?,?,?,?,?) OR status=?)',(*WEIGHTS,'excluded_technical'));db.execute('DELETE FROM files WHERE extension IN (?,?,?,?,?) OR status=?',(*WEIGHTS,'excluded_technical'))
   # Unreadable/missing files retain their original cache metadata. Re-check
   # native debug/protected policies before they can remain active text.
   for path,status in db.execute("SELECT path,status FROM files WHERE status IN ('text_indexed','partial_text')"):
    chosen=policy(path,store)
    if chosen:
     db.execute('DELETE FROM chunks WHERE path=?',(path,));db.execute('UPDATE files SET status=?,detail=? WHERE path=?',(*chosen,path))
   counts={r[0]:r[1] for r in db.execute('SELECT status,count(*) FROM files GROUP BY status')};STATE['excluded_technical']=sum(r.get('skipped_technical_directories',0) for r in STATE['roots']);STATE['scoped_files']=sum(counts.values());db.commit()
 except Exception as error:STATE['last_error']=f'{type(error).__name__}: {error}'[:500];STATE['errors']+=1
 finally:
  STATE.update(running=False,finished=stamp())
  with connect() as db:db.execute('INSERT OR REPLACE INTO inventory_runs VALUES(?,?,?)',(started,STATE['finished'],json.dumps(STATE,ensure_ascii=False)));db.execute("INSERT OR REPLACE INTO catalog_meta VALUES('latest_state',?)",(json.dumps(STATE,ensure_ascii=False),))
  _counts['at']=0

def setup(store):
 global DB,_worker,_store
 _store=store;DB=store.base/'file-catalog.sqlite';initialize()
 with connect() as db:
  old=db.execute("SELECT value FROM catalog_meta WHERE key='latest_state'").fetchone()
  if old:STATE.update(json.loads(old[0]));STATE['running']=False
 if _worker and _worker.is_alive():return
 def worker():
  while True:scan_inventory(store);time.sleep(1800)
 _worker=threading.Thread(target=worker,name='scoped-file-catalog',daemon=True);_worker.start()

@router.get('/api/file-catalog')
def catalog(query:str='',status:str='',offset:int=0,limit:int=40):
 limit=max(1,min(100,limit));offset=max(0,offset)
 with connect() as db:
  db.row_factory=sqlite3.Row
  if time.monotonic()-_counts['at']>10:_counts['counts']={r[0]:r[1] for r in db.execute('SELECT status,count(*) FROM files GROUP BY status')};_counts['at']=time.monotonic()
  counts=_counts['counts'].copy();clauses=[];args=[]
  if query:clauses.append('path LIKE ?');args.append('%'+query+'%')
  if status:clauses.append('status=?');args.append(status)
  else:clauses.append("status<>'excluded_technical'")
  where=' WHERE '+' AND '.join(clauses)
  total=db.execute('SELECT count(*) FROM files'+where,args).fetchone()[0] if query else (counts.get(status,0) if status else sum(counts.values())-counts.get('excluded_technical',0))
  items=[dict(r) for r in db.execute('SELECT path,root,size,modified,extension,status,detail FROM files'+where+' ORDER BY path LIMIT ? OFFSET ?',(*args,limit,offset))]
  issues=[dict(r) for r in db.execute("SELECT path,root,kind,detail,target,observed FROM inventory_issues WHERE kind NOT IN ('linked_directory','directory_alias') ORDER BY path")]
 return {'state':STATE.copy(),'counts':counts,'total':total,'retained_metadata_total':sum(counts.values()),'items':items,'issues':issues,'offset':offset,'limit':limit,'scope':'AI geçmişleri ve belirtilen çalışma köklerindeki kullanıcı içerikleri; teknik bağımlılık ve önbellekler hariç.','refresh_interval_seconds':1800}

@router.get('/api/file-content')
def file_content(path:str,chunk:int=0):
 with connect() as db:
  record=db.execute('SELECT status,detail FROM files WHERE path=?',(path,)).fetchone()
  if not record or record[0] not in TEXT_STATUSES or technical(path) or (_store and policy(path,_store)):raise HTTPException(404,'Bu dosyada gösterilebilir metin içeriği yok; işleme durumu envanterde görünür.')
  row=db.execute('SELECT text FROM chunks WHERE path=? AND chunk=?',(path,max(0,chunk))).fetchone();total=db.execute('SELECT count(*) FROM chunks WHERE path=?',(path,)).fetchone()[0]
 if not row:raise HTTPException(404,'Bu dosyada indekslenmiş metin parçası yok.')
 return {'path':path,'chunk':max(0,chunk),'chunks':total,'status':record[0],'detail':record[1],'text':zlib.decompress(row[0]).decode('utf-8')}
