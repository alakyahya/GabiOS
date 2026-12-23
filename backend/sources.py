"""Read local agent transcripts. Source files are never modified."""
import os,json,re,sqlite3,hashlib,collections,time
from pathlib import Path
from contextlib import closing
from html import unescape
from urllib.parse import unquote
from .paths import home,workspace

ROOTS=[home(r'.claude'),home(r'.codex'),home(r'.gemini'),home(r'.ollama'),home(r'Documents\antigravity'),home(r'Documents\Codex'),workspace(),home(r'AppData\Local\hermes'),home(r'AppData\Local\Ollama')]
OWN=str(Path(__file__).resolve().parents[1])
EXCLUDED={'file-history','shell-snapshots','session-env','telemetry','plugins','subagents','.git','node_modules','.pnpm','.venv','venv','__pycache__','site-packages','Library','Temp','obj','dist','.next','models','blobs','torch','.sandbox','.sandbox-secrets','browser_recordings','generated_images','image_cache','audio_cache','archived-interface-demos'}
SECRET={'.credentials.json','credentials.json','auth.json','oauth_creds.json','.env','id_ed25519','id_ed25519.pub','cap_sid','google_accounts.json'}
def digest(value):return hashlib.sha256(value.encode('utf-8') if isinstance(value,str) else value).hexdigest()
def compact(value):return json.dumps(value,ensure_ascii=False,separators=(',',':'),sort_keys=True)
def clean_user(text):
 for tag in ('environment_context','ADDITIONAL_METADATA','USER_SETTINGS_CHANGE','recommended_plugins','permissions','appshot'):
  text=re.sub(r'<'+tag+r'\b[^>]*>[\s\S]*?</'+tag+r'>','',text)
 text=re.sub(r'</?USER_REQUEST>','',text)
 return text.replace('\r\n','\n').strip()
def text_parts(content):
 if isinstance(content,str):return content,[]
 if not isinstance(content,list):return '',[]
 texts=[];attachments=[]
 for part in content:
  if not isinstance(part,dict):continue
  if part.get('text') is not None:texts.append(str(part['text']))
  elif part.get('type') in ('image','input_image','image_url','localImage','imageUrl','file','input_file','audio','input_audio','video','input_video'):
   attachments.append(digest(compact(part)))
 return '\n'.join(texts),attachments
def turn(role,text,time=None,attachments=None):
 if role not in ('user','assistant') or (not str(text or '').strip() and not attachments):return None
 text=str(text or '');exact_signature=digest(text.replace('\r\n','\n'))
 text=clean_user(text) if role=='user' else text.replace('\r\n','\n').strip()
 return {'role':role,'text':text,'time':str(time or ''),'attachments':attachments or [],'exact_signature':exact_signature} if text or attachments else None
# What an agent puts in front of a message: the rules of the folder, a skill, the page that is open.
WRAPPER=re.compile(r'\s*(?:# AGENTS\.md instructions[^\n<]*\s*)?<(?!pasted_content)([A-Za-z]+(?:[_-][A-Za-z]+)+|INSTRUCTIONS|skill|heartbeat|wake)\b[^>]*>[\s\S]*?</\1>')
BRIEF=re.compile(r'(?:Background|Task) \(from the session that started this one\)')  # what Claude writes for a session that it starts
GOAL=re.compile(r'\s*<codex_internal_context source="goal">[\s\S]*?<((?:untrusted_)?objective)>\s*([\s\S]*?)\s*</\1>')  # Codex goes on with a goal
REQUEST=re.compile(r'^#+ *My request\b[^\n]*?:',re.M|re.I)
def spoken(wrapper):
 """What the person said inside such a wrapper: in a thread, in a voice call, in answer to a question."""
 tag,text=wrapper[1],wrapper[0]
 if tag=='wake':found=re.findall(r'<message\b[^>]*\bfrom="human"[^>]*>([\s\S]*?)</message>',text)
 elif tag=='realtime_delegation':found=re.findall(r'<input>([\s\S]*?)</input>',text)
 elif tag=='send_user_message_question_reply':found=[json.loads(answer,strict=False) for answer in re.findall(r'"answer":("(?:[^"\\]|\\.)*")',text)]
 else:return ''
 return unescape('\n'.join(found))
def unwrapped(text):
 while (wrapper:=WRAPPER.match(text)):text=spoken(wrapper)+text[wrapper.end():]
 return text.strip()
def typed(t):
 """What the person wrote in this message: nothing where another session, a schedule or a program wrote it.
 A goal stands only in the orders with which Codex goes on with it, so it is taken from there."""
 text=t.get('text') or ''
 if (t.get('source_origin') or {}).get('kind')=='agent_task' or BRIEF.match(text):return ''
 goal=GOAL.match(text);own=unwrapped(text) or (goal[2] if goal else '');return '' if noise(own) else own
def automatic(t):
 """Whether a message has the role of the person and nothing that the person wrote."""
 return bool(t.get('text')) and not typed(t)
def opening(turns):
 """The first message in which somebody says something, without what the agent put in front of it."""
 return next((text for text in (unwrapped(t['text']) for t in turns if t['role']=='user') if text),'')
LINK=re.compile(r'\[([^\]\n]+)\]\((?:[A-Za-z]:[\\/][^()\n]*|[^()\s]+)\)')
def said(text):
 """What somebody wrote, without what the agent put around it; a link reads as its name."""
 text=unwrapped(text);request=REQUEST.search(text)
 return LINK.sub(r'\1',text[request.end():] if request else text).strip()
def asked(turns):
 for t in turns:
  if t['role']=='user' and not noise(unwrapped(t['text'])):
   text=said(t['text'])
   if text:yield text
def words(turns):
 """What the person wrote in a conversation, message by message."""
 return list(asked(turns))
UNNAMED='Konuşma'
GREETING=re.compile(r'(?:(?:selam\w*|slm|merhaba\w*|mrb|hey|hi|hello|sa|naber|nasılsın|günaydın|iyi (?:günler|geceler|akşamlar)|kank\w*|knk|aga|dostum|bro)(?![\w\'’-])(?:[\s"]|[,.!?:;)😄👋]+(?=\s|$))*)+',re.I)
SENTENCE=re.compile(r'\n|(?<=[:;])\s+|(?<=[.!?])\s+(?![a-zçğıöşü])')
ATTACHED=re.compile(r'@"[A-Za-z]:[\\/][^"\n]+"')  # a file that was handed over with a message
LABEL=re.compile(r'(?:\S+ ){0,3}\S+:|(?:[\w./\\-]+\.\w{2,5}[\s,.;]*)+')  # announces what follows, or only names files
PARENTS=re.compile(r'(?<![A-Za-z])[A-Za-z]:[\\/]+(?:[^\\/\n"\'<>|*?:]{1,80}[\\/]+)+(?=[\w.(])')
def flat(text):
 """Text on one line: links as their names, without the marks of Markdown and HTML."""
 return ' '.join(re.sub(r'^(?:[#>*+•\s–—-]|\d+[.)]\s)+|<[^<>]+>|\*\*|`','',unescape(LINK.sub(r'\1',text))).split())
def plain(text,limit=110):
 """Text as a title: short, and a file by its name alone."""
 text=PARENTS.sub('',flat(text)).rstrip(' ,;:')
 return text if len(text)<=limit else text[:limit].rsplit(' ',1)[0].rstrip(' ,;:-')+'…'
def bare(title):
 """Whether this says nothing about what a conversation is about."""
 return title in ('',UNNAMED) or bool(GREETING.fullmatch(title))
def title_of(turns,before=()):
 """A title for a conversation that nobody gave a name: the first line that says what it is about, or that its agent answered.
 `before` are earlier orders that begin with the same words; then the title begins where this one is no longer like them."""
 greeting=label=''
 for text in asked(turns):
  alike=max((len(os.path.commonprefix((text,other))) for other in before if other!=text),default=0)
  start=max((m.end() for m in SENTENCE.finditer(text) if m.end()<=alike),default=0)
  for line in map(flat,ATTACHED.sub('',text[start:]).splitlines()):
   met=GREETING.match(line);rest=line[met.end():] if met else line
   if len(re.findall(r'\w\w',rest))>(1 if met else 0):
    if not LABEL.fullmatch(rest):return plain(rest)
    label=label or plain(rest)
   greeting=greeting or met and line or ''
  if label:return label
 return greeting or next((plain(line) for t in turns if t['role']=='assistant' for line in t['text'].splitlines() if re.search(r'\w\w',line) and line[0] not in '{['),UNNAMED)
GARBLED=re.compile('(?:[\u00c2-\u00c5\u00e2\u00f0][\u0080-\u00bf\u0152\u0153\u0160\u0161\u0178\u017d\u017e\u0192\u02c6\u02dc\u2013-\u2122\u20ac]{1,3})+')
def mended(text):
 """UTF-8 that some program read as Windows-1252 and saved like that, once or twice, in its own letters again."""
 def letters(found):
  try:return b''.join(bytes([ord(ch)]) if ord(ch)<256 else ch.encode('cp1252') for ch in found[0]).decode('utf-8')
  except UnicodeError:return found[0]
 for _ in range(3):
  before,text=text,GARBLED.sub(letters,text)
  if text==before:break
 return text
def noise(text):return text.startswith(('Side conversation boundary.','[Continuing toward your standing goal]','[Your active task list was preserved','The following is the Codex agent history','You are tasked','Resume work at','You are `/root`','Continue working toward the active thread goal','<multi_agent','Treat the transcript delta'))
def conversation(agent,id,turns,path,title='',cwd='',created='',selector='',complete=True,parent='',program=None):
 """`title` is the name that the agent or the person gave it, '' when it has none. `parent` is the conversation that started this
 one; `program` says whether a script or another agent held it, None when the source does not know."""
 turns=[t for t in turns if t]
 if not cwd:
  for t in turns[:12]:
   if t['role']!='user':continue
   m=re.search(r'[A-Za-z]:[\\/][^\n"<>]+',t['text'])
   if m:cwd=m.group(0);break
 return {'agent':agent,'id':str(id),'title':plain(title or ''),'cwd':cwd or '', 'created':str(created or ''),'turns':turns,'source_path':str(path),'selector':selector,'complete':complete,'parent':parent or '','program':program}
def fingerprint(path):
 parts=[];path=str(path)
 # Only databases have a write-ahead log beside them.
 for f in (path,path+'-wal') if path.lower().endswith(('.sqlite','.db')) else (path,):
  try:s=os.stat(f)
  except OSError:continue
  parts.append([s.st_size,s.st_mtime_ns])
 return compact(parts)

def history_root(root):
 parts=[x.lower() for x in Path(root).parts]
 return any(x in ('.claude','.codex','.gemini','.ollama','hermes','ollama') for x in parts)
def left_out(folder,name):
 """Folders without conversations. Antigravity also stores each transcript cut into byte-sized pieces; the whole file sits beside them."""
 return name in EXCLUDED or name=='chunks' and folder.endswith('\\logs') or name in ('data','runtime','backups','tests') and folder==OWN
def transcript(path):
 """Whether a file holds conversations, by its place and name alone."""
 name=path.rpartition('\\')[2].lower();ext=os.path.splitext(name)[1]
 if ext not in ('.jsonl','.json','.db','.sqlite','.md'):return path.endswith('\\.ollama\\history')  # what was typed in its command line; there are no answers in it
 if name in SECRET or name.startswith(('auth.json','oauth')) or 'source-inventory' in name:return False
 low=path.lower()
 if ext=='.jsonl':return '\\.claude\\projects\\' in low or any(w in low for w in ('session','transcript','history','conversation'))
 if ext=='.json':return 'request_dump' in name or 'conversation' in name or name.startswith('session-') and '\\.gemini\\' in low
 if ext=='.md':return '\\ai hafıza\\gabi\\' in low and any(f'\\{a}\\' in low for a in ('codex','antigravity','hermes','ollama','gemini'))
 return name in ('state.db','db.sqlite','thread_history_1.sqlite') or '\\antigravity\\conversations\\' in low or 'hermes' in low and ('state' in name or 'snapshot' in low)
def source(path):
 """The transcript this file belongs to, or None. What is new in a database stands in the log beside it at first."""
 path=path.removesuffix('-wal');folder=next((root for root in ROOTS if path.startswith(root+'\\')),None)
 if not folder or not transcript(path):return None
 for name in path[len(folder)+1:].split('\\')[:-1]:
  if left_out(folder,name):return None
  folder+='\\'+name
 return path
def discover(listed):
 """Every transcript below the roots. The agents' own folders are walked. A work folder holds hundreds of thousands of files and
 hardly ever a transcript; the file catalog knows them, and listed(root) gives their number and those that may be one."""
 found=set();roots=[];errors=[]
 for root in ROOTS:
  if history_root(root):
   files=[folder+'\\'+name for folder,names in walked(root,errors) for name in names];count=len(files);found.update(filter(transcript,files))
  else:count,files=listed(root);found.update(filter(source,files))
  roots.append({'path':root,'exists':os.path.isdir(root),'files_considered':count})
 return sorted(found),roots,errors
def walked(root,errors):
 """Like os.walk, which asks the disk once more about each folder."""
 waiting=[root] if os.path.isdir(root) else []
 while waiting:
  folder=waiting.pop();names=[]
  try:
   with os.scandir(folder) as entries:
    for e in entries:
     if not e.is_dir():names.append(e.name)
     elif e.is_dir(follow_symlinks=False) and not left_out(folder,e.name):waiting.append(e.path)
  except OSError as error:errors.append(str(error))
  yield folder,names

_growing=collections.OrderedDict()  # path -> (what was read, how far, the last bytes before that, when): large transcripts that are being written
def read_log(path,Log):
 """A transcript that grows by lines. What a large one said so far is kept while it is being written, and only its new lines are read."""
 key=str(path);log,end,tail,_=_growing.pop(key,None) or (Log(),0,b'',0);cut=False
 with open(path,'rb') as f:
  f.seek(end-len(tail))
  if f.read(len(tail))!=tail:log,end=Log(),0;f.seek(0)  # it was written anew
  for line in f:
   try:j=json.loads(line.decode('utf-8')) if line.strip() else None
   except ValueError:
    if not line.endswith(b'\n'):cut=True;break  # the line is still being written, or never was finished
    log.malformed=True;j=None
   end+=len(line)
   if isinstance(j,dict):log.add(j)
  if end>1_000_000 and time.time()-os.path.getmtime(path)<1800:f.seek(end-256);_growing[key]=(log,end,f.read(256),time.monotonic())
 result=log.result(path,not (log.malformed or cut))
 if log.malformed or cut:
  for item in result:item['parser_warning']='Malformed JSONL record; preserved as an incomplete source.'
 return result
def forget_logs(quiet=1800):
 """Let go of transcripts nobody has written to for a while."""
 for key in [k for k,kept in _growing.items() if time.monotonic()-kept[3]>quiet]:del _growing[key]

class CodexLog:
 """event_msg is the visible message stream; response_item is its fallback, not a second conversation."""
 def __init__(self):self.events=[];self.responses=[];self.meta={};self.prompts={};self.malformed=False
 def add(self,j):
  p=j.get('payload') or {};kind=j.get('type');stamp=j.get('timestamp','')
  if (j.get('display') or j.get('text')) and j.get('session_id'):self.prompts.setdefault(j['session_id'],[]).append(turn('user',j.get('display') or j.get('text'),j.get('ts')))
  if kind=='session_meta':self.meta=p
  elif kind=='event_msg':
   role={'user_message':'user','agent_message':'assistant'}.get(p.get('type'))
   if role:self.events.append(turn(role,p.get('message',''),stamp))
  elif kind=='response_item' and p.get('type')=='message' and p.get('role') in ('user','assistant') and p.get('channel')!='analysis':
   text,files=text_parts(p.get('content'));self.responses.append(turn(p['role'],text,stamp,files))
 def result(self,path,complete):
  has_attachments=any(t and t.get('attachments') for t in self.responses)
  turns=[t for t in self.responses if t] if has_attachments else [t for t in self.events if t] or [t for t in self.responses if t]
  if not turns and self.prompts:return [conversation('Codex',id,items,path,selector='cli:'+id,complete=False) for id,items in self.prompts.items()]
  id=self.meta.get('id') or Path(path).stem
  return [annotate_codex_origin(conversation('Codex',id,turns,path,title=codex_name(id),cwd=self.meta.get('cwd'),created=self.meta.get('timestamp'),complete=complete and not has_attachments),self.meta)]
def read_codex_jsonl(path):return read_log(path,CodexLog)
CLAUDE_NOISE=re.compile(r'<(agent-message|system-reminder|command-name|command-message|command-args|local-command-stdout|local-command-stderr|local-command-caveat|task-notification|bash-input|bash-stdout|bash-stderr)\b[^>]*>[\s\S]*?</\1>')
class ClaudeLog:
 """Claude Code: visible user prompts and assistant text; tools and thinking are skipped."""
 def __init__(self):self.turns=[];self.meta={};self.title='';self.queued=[];self.malformed=False
 def add(self,j):
  kind=j.get('type')
  if kind in ('custom-title','agent-name'):self.title=j.get('customTitle') or j.get('agentName') or self.title;return
  if kind=='queue-operation' and j.get('operation')=='enqueue' and isinstance(j.get('content'),str):
   # Messages typed while Claude was working are queued; they are the person's own words too.
   text=CLAUDE_NOISE.sub('',j['content']).strip()
   if text and not text.startswith('<'):self.queued.append((j.get('timestamp') or '',text))
   return
  # Compaction summaries are written by Claude in the user role; they are not the user's words.
  if kind not in ('user','assistant') or j.get('isMeta') or j.get('isSidechain') or j.get('isCompactSummary') or j.get('isVisibleInTranscriptOnly'):return
  for key,field in (('id','sessionId'),('cwd','cwd'),('created','timestamp')):self.meta.setdefault(key,j.get(field))
  content=(j.get('message') or {}).get('content')
  if kind=='user':
   if isinstance(content,list) and any(isinstance(x,dict) and x.get('type')=='tool_result' for x in content):return
   origin=j.get('origin') or {}
   # Background task completions are system notices; scheduled triggers are automated prompts.
   if origin.get('kind')=='task-notification' and origin.get('subkind')!='scheduled-trigger':return
   text,files=text_parts(content);text=CLAUDE_NOISE.sub('',text).strip()
   if origin.get('subkind')=='scheduled-trigger':text=re.sub(r'^<scheduled-task\b[^>]*>\s*','',text).replace('</scheduled-task>','').strip()
   t=turn('user',text,j.get('timestamp'),files)
   if t:t['source_origin']={'kind':'agent_task' if origin.get('kind')=='task-notification' else origin.get('kind') or 'user_role','thread_source':'scheduled' if origin.get('subkind')=='scheduled-trigger' else j.get('promptSource') or ''}
  else:
   parts=[x.get('text','') for x in content if isinstance(x,dict) and x.get('type')=='text'] if isinstance(content,list) else [content or '']
   t=turn('assistant','\n'.join(p for p in parts if p),j.get('timestamp'))
  if t:self.turns.append(t)
 def result(self,path,complete):
  # Sessions started in a temporary folder are scratch or tool runs (claude -p), not the person's work.
  if 'appdata/local/temp' in str(self.meta.get('cwd') or '').lower().replace(chr(92),'/'):return []
  # A queued message usually reappears as a normal prompt; keep only the ones that never did.
  norm=lambda value:' '.join(str(value).split())[:400]
  turns=self.turns[:];said={norm(t['text']) for t in turns if t['role']=='user'};long={k for k in said if len(k)>40};seen=set()
  for stamp,text in self.queued:
   key=norm(text)
   if key in said or key in seen or len(key)>40 and any(k.startswith(key) or key.startswith(k) for k in long):continue
   seen.add(key);t=turn('user',text,stamp)
   if t:turns.append({**t,'source_origin':{'kind':'human','thread_source':'queued'}})
  turns.sort(key=lambda t:str(t.get('time') or ''))
  # Consecutive assistant text blocks of one reply are a single visible message.
  merged=[]
  for t in turns:
   if merged and t['role']=='assistant' and merged[-1]['role']=='assistant':
    merged[-1]={**merged[-1],'text':merged[-1]['text']+'\n\n'+t['text'],'exact_signature':digest(merged[-1]['exact_signature']+t['exact_signature'])}
   else:merged.append(t)
  return [conversation('Claude',self.meta.get('id') or Path(path).stem,merged,path,title=self.title,cwd=self.meta.get('cwd') or '',created=self.meta.get('created') or '',complete=complete)]
def read_claude_jsonl(path):return read_log(path,ClaudeLog)
class AgyLog:
 def __init__(self):self.turns=[];self.created='';self.malformed=False
 def add(self,j):
  role='user' if j.get('source')=='USER_EXPLICIT' and j.get('type')=='USER_INPUT' else 'assistant' if j.get('source')=='MODEL' and j.get('type')=='PLANNER_RESPONSE' else None
  if not role:return
  text,attachments=text_parts(j.get('content',''));t=turn(role,text,j.get('created_at'),attachments)
  if t:t['exact_signature']=digest(compact(j));self.turns.append(t)
  self.created=self.created or j.get('created_at','')
 def result(self,path,complete):
  id=next((p for p in Path(path).parts if re.fullmatch(r'[0-9a-f-]{36}',p)),Path(path).stem)
  return [conversation('Antigravity',id,self.turns,path,**agy_metadata().get(id,{}),created=self.created,complete=complete and '\\chunks\\' not in str(path))]
def read_agy_jsonl(path):return read_log(path,AgyLog)
def ro_db(path):return sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True,timeout=30)
def codex_metadata(ids=None):
 """Codex's own table of its sessions: of these ids, or of all."""
 p=Path(home(r'.codex\state_5.sqlite'))
 if not p.exists():return {}
 with closing(ro_db(p)) as c:
  columns={r[1] for r in c.execute('pragma table_info(threads)')}
  fields=['id','title','cwd','created_at']+[name for name in ('source','thread_source','agent_path','agent_nickname') if name in columns]
  # A thread that nobody named has its whole first message for a title.
  title='name' if 'name' in columns else "case when title=first_user_message then '' else title end" if 'first_user_message' in columns else 'title'
  result={};chosen=() if ids is None else tuple(ids)[:900]
  for row in c.execute(f"select id,{title},{','.join(fields[2:])} from threads"+('' if ids is None else f" where id in ({','.join('?'*len(chosen))})"),chosen):
   meta=dict(zip(fields,row));meta['created']=meta.pop('created_at');result[meta.pop('id')]=meta
  return result

def codex_name(id):
 try:return codex_metadata([id]).get(id,{}).get('title') or ''
 except sqlite3.Error:return ''
WRITTEN_IN=('user','realtime_voice','agent_created_thread')  # by the person; an agent can open a thread for them
def codex_origin(meta):
 """Native origin, independent of a transport message's role='user'."""
 source=meta.get('source');thread_source=meta.get('thread_source') or ''
 if isinstance(source,str) and source.startswith('{'):
  try:source=json.loads(source)
  except ValueError:pass
 subagent=source.get('subagent') if isinstance(source,dict) else None
 spawn=subagent.get('thread_spawn') or {} if isinstance(subagent,dict) else {}
 generated=bool(spawn or isinstance(source,dict) and 'subagent' in source or meta.get('parent_thread_id') or meta.get('agent_path') or thread_source not in ('',*WRITTEN_IN))
 kind='agent_task' if generated else 'human' if thread_source in WRITTEN_IN or source in ('vscode','cli','exec') else 'unknown'
 return {'kind':kind,'thread_source':thread_source or ('subagent' if generated else ''),'agent_path':meta.get('agent_path') or spawn.get('agent_path') or '', 'parent_thread_id':meta.get('parent_thread_id') or spawn.get('parent_thread_id') or ''}

def codex_kin(meta):
 origin=codex_origin(meta)
 return {'parent':origin['parent_thread_id'],'program':None if origin['kind']=='unknown' else origin['kind']=='agent_task' or meta.get('source')=='exec'}
def annotate_codex_origin(item,meta):
 origin=codex_origin(meta);item.update(codex_kin(meta),source_origin=origin)
 for t in item['turns']:
  if t['role']=='user':t['source_origin']=origin.copy()
 return item

def source_origin(item,source_turn=None,metadata=None):
 """Resolve old snapshots from native metadata without rewriting originals."""
 if source_turn and source_turn.get('role')=='user' and automatic(source_turn):return {'thread_source':'',**(source_turn.get('source_origin') or {}),'kind':'agent_task'}
 if item.get('agent')!='Codex':return (source_turn or {}).get('source_origin') or {'kind':'user_role','thread_source':''}
 stored=(source_turn or {}).get('source_origin') or item.get('source_origin')
 if stored and stored.get('kind')=='agent_task':return stored
 try:known=(codex_metadata([item.get('session_id') or item.get('id')]) if metadata is None else metadata).get(item.get('session_id') or item.get('id'),{})
 except (OSError,sqlite3.Error):known={}
 if known:
  native=codex_origin(known)
  if native['kind']!='unknown':return native
 if stored and stored.get('kind')!='unknown':return stored
 for source in item.get('sources',[]):
  path=Path(source.get('path',''))
  if path.suffix!='.jsonl' or not path.is_file():continue
  try:
   with path.open(encoding='utf-8') as handle:first=json.loads(handle.readline())
   if first.get('type')=='session_meta' and first.get('payload',{}).get('id')==(item.get('session_id') or item.get('id')):
    return codex_origin(first['payload'])
  except (OSError,ValueError):continue
 return {'kind':'unknown','thread_source':''}
_DB_SEEN={}
def read_codex_db(path):
 metadata=codex_metadata()
 with ro_db(path) as c:
  ids=c.execute('select thread_id,next_rollout_ordinal from thread_history_projection_state').fetchall()
  seen=_DB_SEEN.setdefault(str(path),{})
  for id,ordinal in ids:
   if seen.get(id)==ordinal:continue
   turns=[];malformed=False
   for ts,kind,data in c.execute("select created_at_ms,item_type,item_json from thread_items where thread_id=? and item_type in ('userMessage','agentMessage') order by rollout_ordinal",(id,)):
    try:j=json.loads(data)
    except ValueError:malformed=True;continue
    if kind=='userMessage':
     txt,files=text_parts(j.get('content'));t=turn('user',txt,ts,files)
     if t:t['exact_signature']=digest(compact(j.get('content')))
    else:t=turn('assistant',j.get('text',''),ts)
    if t:turns.append(t)
   m=metadata.get(id,{})
   result=conversation('Codex',id,turns,path,title=m.get('title',''),cwd=m.get('cwd',''),created=m.get('created',''),selector='thread:'+id)
   annotate_codex_origin(result,m)
   if malformed:result.update(complete=False,parser_warning='Malformed visible item; preserved as an incomplete source.')
   yield result
   seen[id]=ordinal
def columns(db,table,*names):
 """These columns for a select; one that an older version of the agent does not have reads as empty."""
 have={r[1] for r in db.execute(f'pragma table_info({table})')};return ','.join(name if name in have else "''" for name in names)
HERMES_HELD={'tool':True,'telegram':False,'tui':False}  # by a program; 'cli' and 'acp' can be either
def read_hermes_db(path):
 with ro_db(path) as c:
  for id,title,created,cwd,parent,source in c.execute('select '+columns(c,'sessions','id','title','started_at','cwd','parent_session_id','source')+' from sessions'):
   turns=[]
   for role,text,ts in c.execute("select role,content,timestamp from messages where session_id=? and role in ('user','assistant') order by id",(id,)):
    t=turn(role,text,ts)
    if t:turns.append(t)
   yield conversation('Hermes',id,turns,path,title=title or '',cwd=cwd or '',created=created,selector='session:'+id,parent=parent,program=HERMES_HELD.get(source))
def read_ollama_db(path):
 with ro_db(path) as c:
  tables={r[0] for r in c.execute("select name from sqlite_master where type='table'")}
  for id,title,created in c.execute('select id,title,created_at from chats'):
   turns=[]
   for message_id,role,text,ts in c.execute("select id,role,content,created_at from messages where chat_id=? and role in ('user','assistant') order by id",(id,)):
    attachments=[digest(compact([name,digest(data or b'')])) for name,data in c.execute('select filename,data from attachments where message_id=? order by id',(message_id,))] if 'attachments' in tables else []
    t=turn(role,text,ts,attachments)
    if t:turns.append(t)
   yield conversation('Ollama',id,turns,path,title=title,created=created,selector='chat:'+id)

def pb_varint(b,i):
 value=0;shift=0
 while i<len(b):
  q=b[i];i+=1;value|=(q&127)<<shift
  if q<128:return value,i
  shift+=7
  if shift>63:raise ValueError('invalid protobuf varint')
 raise ValueError('truncated protobuf')
def pb_fields(b):
 out=[];i=0
 while i<len(b):
  tag,i=pb_varint(b,i);n,w=tag>>3,tag&7
  if n==0:raise ValueError('invalid protobuf field')
  if w==0:v,i=pb_varint(b,i)
  elif w==2:
   length,i=pb_varint(b,i)
   if i+length>len(b):raise ValueError('truncated protobuf field')
   v=b[i:i+length];i+=length
  elif w in (1,5):length=8 if w==1 else 4;v=b[i:i+length];i+=length
  else:raise ValueError('unsupported protobuf wire type')
  out.append((n,w,v))
 return out
def pb_value(b,n):return next((v for f,w,v in pb_fields(b) if f==n),None)
_AGY_METADATA={'seen':None,'of':{}}
def agy_metadata():
 """What Antigravity itself notes about its conversations: title, folder, the one that started it, and whether a program gave the order.
 The app and the command line each have their own list; the command line keeps what was typed there by hand, too."""
 lists=[Path(home('.gemini',app,'conversation_summaries.db')) for app in ('antigravity','antigravity-cli')];typed=Path(home('.gemini','antigravity-cli','history.jsonl'))
 seen=[fingerprint(p) for p in (*lists,typed)]
 if _AGY_METADATA['seen']!=seen:
  _AGY_METADATA.update(seen=seen,of={});by_hand=typed_by_hand(typed)
  for p in lists:
   if not p.exists():continue
   with closing(ro_db(p)) as c:
    fields=columns(c,'conversation_summaries','conversation_id','title','workspace_uris','parent_conversation_id','app_data_dir','preview')
    for id,title,uris,parent,app,preview in c.execute(f'select {fields} from conversation_summaries'):
     try:items=json.loads(uris or '[]');uri=items[0] if items else ''
     except ValueError:uri=uris or ''
     known=_AGY_METADATA['of'].setdefault(id,{'title':'','cwd':'','parent':'','program':None});cwd=unquote(str(uri)).replace('file:///','').replace('/','\\')
     known.update({key:value for key,value in (('title',title),('cwd',cwd),('parent',parent)) if value})
     if by_hand and app=='antigravity-cli':known['program']=not by_hand(id,preview)
 return _AGY_METADATA['of']
def typed_by_hand(history):
 """Whether a conversation of the command line is one the person typed in; the first line of one is noted before it has an id."""
 if not history.exists():return None
 ids=set();first=[]
 for line in history.read_text('utf-8','replace').splitlines():
  try:entry=json.loads(line)
  except ValueError:continue
  if entry.get('conversationId'):ids.add(entry['conversationId'])
  elif not str(entry.get('display') or '/').startswith('/'):first.append(' '.join(entry['display'].split())[:60])
 return lambda id,preview:id in ids or any(' '.join((preview or '').split()).startswith(text) for text in first)
def origins():
 """What the agents' own lists say about their conversations: (agent, id) -> some of 'title', 'parent', 'program' and 'cwd'."""
 found={('Codex',id):{**codex_kin(meta),'title':meta['title'],'cwd':meta['cwd']} for id,meta in codex_metadata().items()}
 found.update({('Antigravity',id):known for id,known in agy_metadata().items()})
 hermes=Path(home(r'AppData\Local\hermes\state.db'))
 if hermes.exists():
  with closing(ro_db(hermes)) as c:
   for id,parent,source in c.execute('select '+columns(c,'sessions','id','parent_session_id','source')+' from sessions'):
    found['Hermes',id]={'parent':parent,'program':HERMES_HELD.get(source)}
 return found
def read_agy_db(path):
 turns=[];issues=[]
 with ro_db(path) as c:
  id=Path(path).stem
  for idx,kind,payload,fmt in c.execute('select idx,step_type,step_payload,step_format from steps where step_type in (14,15) order by idx'):
   if not payload:continue
   try:
    outer=pb_value(payload,19 if kind==14 else 20)
    if not isinstance(outer,bytes):continue
    text=pb_value(outer,2 if kind==14 else 1)
    if isinstance(text,bytes):text=text.decode('utf-8')
    else:continue # Planner tool-only steps have no visible assistant text.
    t=turn('user' if kind==14 else 'assistant',text)
    if t:t['exact_signature']=digest(payload);turns.append(t)
   except (ValueError,UnicodeDecodeError) as e:issues.append(f'step {idx}: {e}')
 if issues:raise ValueError('; '.join(issues[:5]))
 return [conversation('Antigravity',id,turns,path,selector='trajectory:'+id,**agy_metadata().get(id,{}))]

def read_export_md(path):
 text=Path(path).read_text(encoding='utf-8',errors='replace')
 # A legacy export wrote one character per line. Recover it only when the characteristic
 # shape is exact and a valid conversation frontmatter is reconstructed.
 if text.startswith('-\n-\n-\n'):
  if not all(c=='\n' for c in text[1::2]):raise ValueError('damaged legacy export; exact recovery not proven')
  text=text[::2] # Exact inverse of "\\n".join(original_string), including original newlines.
 head=re.match(r'^---\s*\n([\s\S]*?)\n---\s*\n',text)
 if not head:return []
 import yaml
 try:meta=yaml.safe_load(head[1]) or {}
 except yaml.YAMLError:
  meta={m.group(1):m.group(2) for m in re.finditer(r'^(\w+):\s*"(.*)"\s*$',head[1],re.M)}
 agent=meta.get('agent')
 if agent not in ('Codex','Hermes','Ollama','Antigravity','Gemini'):return []
 turns=[]
 sections=re.split(r'^### (👤 Kullanıcı|💻 Codex|🪐 Antigravity|🕊️ Hermes|🦙 Ollama|🤖 Gemini|✨ Gemini)\s*$',text[head.end():],flags=re.M)
 for i in range(1,len(sections)-1,2):
  label,body=sections[i],sections[i+1]
  body=re.sub(r'^\s*\*[^\n]+\*\s*\n','',body)
  body=re.sub(r'\n---\s*\n?\s*$','',body).strip()
  # Export-only tool/thought callouts are not visible conversation text.
  body=re.sub(r'^> \[!(thought|example)\][\s\S]*?(?=\n[^>]|\Z)','',body,flags=re.M).strip()
  t=turn('user' if 'Kullanıcı' in label else 'assistant',body)
  if t:turns.append(t)
 return [conversation(agent,meta.get('id') or Path(path).stem,turns,path,title=meta.get('title',''),cwd=meta.get('cwd',''),created=meta.get('date',''),complete=False)]
def read_json(path):
 j=json.loads(Path(path).read_text(encoding='utf-8',errors='replace'))
 if not isinstance(j,dict):return []
 def messages(value,depth=0):
  if depth>4:return None
  if isinstance(value,str):
   try:value=json.loads(value)
   except ValueError:return None
  if not isinstance(value,dict):return None
  if isinstance(value.get('messages'),list):return value['messages']
  if isinstance(value.get('history'),list):return value['history']
  for key in ('request','body','request_body','payload'):
   result=messages(value.get(key),depth+1)
   if result is not None:return result
  return None
 msgs=messages(j)
 if not isinstance(msgs,list):return []
 agent='Hermes' if 'hermes' in str(path).lower() else 'Antigravity' if 'antigravity' in str(path) else 'Gemini' if '.gemini' in str(path) else 'Ollama'
 turns=[]
 for m in msgs:
  if not isinstance(m,dict):continue
  role=m.get('role') or {'model':'assistant','gemini':'assistant'}.get(m.get('type'),m.get('type'))
  txt,files=text_parts(m.get('content') or m.get('text') or m.get('parts') or '')
  t=turn(role,txt,m.get('timestamp') or m.get('created_at'),files)
  if t:turns.append(t)
 id=j.get('session_id') or j.get('conversation_id') or j.get('sessionId') or Path(path).stem
 return [conversation(agent,id,turns,path,created=j.get('startTime') or j.get('created_at',''),complete=False)]
def read_source(path):
 p=Path(path);low=str(p).lower()
 if p.name=='history' and '.ollama' in low:return [conversation('Ollama','cli-history', [turn('user',p.read_text(encoding='utf-8',errors='replace'))],p,title='Ollama CLI istem geçmişi',complete=False)]
 if p.suffix=='.jsonl':
  if p.name=='history.jsonl' and 'antigravity-cli' in low:
   turns=[]
   for line in p.read_text(encoding='utf-8').splitlines():
    try:j=json.loads(line);turns.append(turn('user',j.get('display',''),j.get('timestamp')))
    except ValueError:continue
   return [conversation('Antigravity','cli-history',turns,p,title='Antigravity CLI istem geçmişi',complete=False)]
  if '\\.claude\\projects\\' in low:return read_claude_jsonl(p)
  if '.gemini' in low:return read_agy_jsonl(p)
  return read_codex_jsonl(p)
 if p.suffix in ('.sqlite','.db'):
  with ro_db(p) as c:tables={r[0] for r in c.execute("select name from sqlite_master where type='table'")}
  if 'thread_items' in tables:return read_codex_db(p)
  if 'trajectory_meta' in tables:return read_agy_db(p)
  if {'sessions','messages'}<=tables:return read_hermes_db(p)
  if {'chats','messages'}<=tables:return read_ollama_db(p)
  raise ValueError('unrecognized conversation database schema')
 if p.suffix=='.md':return read_export_md(p)
 if p.suffix=='.json':return read_json(p)
 return []
