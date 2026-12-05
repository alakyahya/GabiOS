"""Read local agent transcripts. Source files are never modified."""
import os,json,re,sqlite3,hashlib,collections
from pathlib import Path
from datetime import datetime,timezone
from contextlib import closing
from .paths import home,workspace

ROOTS=[home(r'.claude'),home(r'.codex'),home(r'.gemini'),home(r'.ollama'),home(r'Documents\antigravity'),home(r'Documents\Codex'),workspace(),home(r'AppData\Local\hermes'),home(r'AppData\Local\Ollama')]
EXCLUDED={'file-history','shell-snapshots','session-env','telemetry','plugins','subagents','.git','node_modules','.pnpm','.venv','venv','__pycache__','site-packages','Library','Temp','obj','dist','.next','models','blobs','torch','.sandbox','.sandbox-secrets','browser_recordings','generated_images','image_cache','audio_cache'}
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
def title_of(turns,fallback='Konuşma'):
 for t in turns:
  if t['role']=='user' and not noise(t['text']):
   text=re.sub(r'<[^>]+>','',t['text']).strip().splitlines()
   if text:return text[0][:100]
 return fallback[:100]
def noise(text):return text.startswith(('The following is the Codex agent history','You are tasked','Resume work at','You are `/root`','Continue working toward the active thread goal','<multi_agent','Treat the transcript delta'))
def conversation(agent,id,turns,path,title='',cwd='',created='',selector='',complete=True):
 turns=[t for t in turns if t]
 if not cwd:
  for t in turns[:12]:
   if t['role']!='user':continue
   m=re.search(r'[A-Za-z]:[\\/][^\n"<>]+',t['text'])
   if m:cwd=m.group(0);break
 item={'agent':agent,'id':str(id),'title':title or title_of(turns),'cwd':cwd or '', 'created':str(created or ''),'turns':turns,'source_path':str(path),'selector':selector,'complete':complete}
 if not complete and Path(path).is_file():item['origin_signature']=digest(Path(path).read_bytes())
 return item
def fingerprint(path):
 p=Path(path);parts=[]
 for f in (p,Path(str(p)+'-wal')):
  if f.exists():s=f.stat();parts.append([s.st_size,s.st_mtime_ns])
 return compact(parts)

def discover(project_root):
 found=set();roots=[];errors=[];excluded=collections.Counter();own=Path(project_root).resolve()
 for root in ROOTS:
  count=0
  for base,dirs,files in os.walk(root,onerror=lambda e:errors.append(str(e))):
   basepath=Path(base)
   kept=[]
   for d in dirs:
    p=basepath/d
    if d in EXCLUDED or p in (own/'data',own/'runtime',own/'backups',own/'tests') or 'archived-interface-demos' in str(p):excluded[d]+=1
    else:kept.append(d)
   dirs[:]=kept
   for name in files:
    count+=1;p=basepath/name;n=name.lower();ext=p.suffix.lower();low=str(p).lower()
    if name in SECRET or n.startswith('auth.json') or n.startswith('oauth') or 'source-inventory' in n:continue
    known=(ext=='.jsonl' and '\\.claude\\projects\\' in low) or (ext=='.jsonl' and any(w in low for w in ('session','transcript','history','conversation')) or ext in ('.sqlite','.db') and (n in ('state.db','db.sqlite','thread_history_1.sqlite') or '\\antigravity\\conversations\\' in low or ('hermes' in low and ('state' in n or 'snapshot' in low))) or ext=='.json' and ('request_dump' in n or 'conversation' in n or (n.startswith('session-') and '\\.gemini\\' in low)) or ext=='.md' and '\\ai hafıza\\gabi\\' in low and any(f'\\{a}\\' in low for a in ('codex','antigravity','hermes','ollama','gemini')))
    if known:found.add(str(p))
  roots.append({'path':root,'exists':Path(root).exists(),'files_considered':count})
 # The CLI prompt history has no responses; it is recorded as an incomplete source.
 p=Path(home(r'.ollama\history'))
 if p.exists():found.add(str(p))
 return sorted(found),{'roots':roots,'excluded_nonhistory_directories':dict(excluded),'errors':errors}

def read_codex_jsonl(path):
 events=[];responses=[];meta={};malformed=False
 prompts={}
 with open(path,encoding='utf-8') as f:
  for line in f:
   try:j=json.loads(line)
   except ValueError:
    if line.strip():malformed=True
    continue
   p=j.get('payload') or {};timestamp=j.get('timestamp','')
   if (j.get('display') or j.get('text')) and j.get('session_id'):prompts.setdefault(j['session_id'],[]).append(turn('user',j.get('display') or j.get('text'),j.get('ts')))
   if j.get('type')=='session_meta':meta=p
   elif j.get('type')=='event_msg':
    role={'user_message':'user','agent_message':'assistant'}.get(p.get('type'))
    if role:events.append(turn(role,p.get('message',''),timestamp))
   elif j.get('type')=='response_item' and p.get('type')=='message' and p.get('role') in ('user','assistant'):
    if p.get('channel')=='analysis':continue
    text,files=text_parts(p.get('content'));responses.append(turn(p['role'],text,timestamp,files))
 # event_msg is the visible message stream; response_item is its fallback, not a second conversation.
 has_attachments=any(t and t.get('attachments') for t in responses)
 turns=[t for t in responses if t] if has_attachments else [t for t in events if t] or [t for t in responses if t]
 if not turns and prompts:return [conversation('Codex',id,items,path,selector='cli:'+id,complete=False) for id,items in prompts.items()]
 result=conversation('Codex',meta.get('id') or Path(path).stem,turns,path,cwd=meta.get('cwd'),created=meta.get('timestamp'),complete=not malformed and not has_attachments)
 annotate_codex_origin(result,meta)
 if malformed:result['parser_warning']='Malformed JSONL record; preserved as an incomplete source.'
 return [result]
CLAUDE_NOISE=re.compile(r'<(agent-message|system-reminder|command-name|command-message|command-args|local-command-stdout|local-command-stderr|local-command-caveat|task-notification|bash-input|bash-stdout|bash-stderr)\b[^>]*>[\s\S]*?</\1>')
def read_claude_jsonl(path):
 """Claude Code transcript: visible user prompts and assistant text; tools and thinking are skipped."""
 turns=[];meta={};title='';malformed=False;queued=[]
 with open(path,encoding='utf-8') as f:
  for line in f:
   try:j=json.loads(line)
   except ValueError:
    if line.strip():malformed=True
    continue
   kind=j.get('type')
   if kind in ('custom-title','agent-name'):title=j.get('customTitle') or j.get('agentName') or title;continue
   if kind=='queue-operation' and j.get('operation')=='enqueue' and isinstance(j.get('content'),str):
    # Messages typed while Claude was working are queued; they are the person's own words too.
    text=CLAUDE_NOISE.sub('',j['content']).strip()
    if text and not text.startswith('<'):queued.append((j.get('timestamp') or '',text))
    continue
   # Compaction summaries are written by Claude in the user role; they are not the user's words.
   if kind not in ('user','assistant') or j.get('isMeta') or j.get('isSidechain') or j.get('isCompactSummary') or j.get('isVisibleInTranscriptOnly'):continue
   meta.setdefault('id',j.get('sessionId'));meta.setdefault('cwd',j.get('cwd'));meta.setdefault('created',j.get('timestamp'))
   content=(j.get('message') or {}).get('content')
   if kind=='user':
    if isinstance(content,list) and any(isinstance(x,dict) and x.get('type')=='tool_result' for x in content):continue
    origin=j.get('origin') or {}
    # Background task completions are system notices; scheduled triggers are automated prompts.
    if origin.get('kind')=='task-notification' and origin.get('subkind')!='scheduled-trigger':continue
    text,files=text_parts(content);text=CLAUDE_NOISE.sub('',text).strip()
    if origin.get('subkind')=='scheduled-trigger':text=re.sub(r'^<scheduled-task\b[^>]*>\s*','',text).replace('</scheduled-task>','').strip()
    t=turn('user',text,j.get('timestamp'),files)
    if t:t['source_origin']={'kind':'agent_task' if origin.get('kind')=='task-notification' else origin.get('kind') or 'user_role','thread_source':'scheduled' if origin.get('subkind')=='scheduled-trigger' else j.get('promptSource') or ''}
   else:
    parts=[x.get('text','') for x in content if isinstance(x,dict) and x.get('type')=='text'] if isinstance(content,list) else [content or '']
    t=turn('assistant','\n'.join(p for p in parts if p),j.get('timestamp'))
   if t:turns.append(t)
 # A queued message usually reappears as a normal prompt; keep only the ones that never did.
 norm=lambda value:' '.join(str(value).split())[:400]
 said={norm(t['text']) for t in turns if t and t['role']=='user'}
 seen=set()
 for stamp,text in queued:
  key=norm(text)
  if key in said or key in seen or any(k.startswith(key) or key.startswith(k) for k in said if len(k)>40 and len(key)>40):continue
  seen.add(key);t=turn('user',text,stamp)
  if t:t['source_origin']={'kind':'human','thread_source':'queued'};turns.append(t)
 turns.sort(key=lambda t:str(t.get('time') or ''))
 # Consecutive assistant text blocks of one reply are a single visible message.
 merged=[]
 for t in turns:
  if merged and t['role']=='assistant' and merged[-1]['role']=='assistant':
   merged[-1]={**merged[-1],'text':merged[-1]['text']+'\n\n'+t['text'],'exact_signature':digest(merged[-1]['exact_signature']+t['exact_signature'])}
  else:merged.append(t)
 # Sessions started in a temporary folder are scratch or tool runs (claude -p), not the person's work.
 if 'appdata/local/temp' in str(meta.get('cwd') or '').lower().replace(chr(92),'/'):return []
 result=conversation('Claude',meta.get('id') or Path(path).stem,merged,path,title=title,cwd=meta.get('cwd') or '',created=meta.get('created') or '',complete=not malformed)
 if malformed:result['parser_warning']='Malformed JSONL record; preserved as an incomplete source.'
 return [result]
def read_agy_jsonl(path):
 turns=[];created='';malformed=False
 with open(path,encoding='utf-8') as f:
  for line in f:
   try:j=json.loads(line)
   except ValueError:
    if line.strip():malformed=True
    continue
   role='user' if j.get('source')=='USER_EXPLICIT' and j.get('type')=='USER_INPUT' else 'assistant' if j.get('source')=='MODEL' and j.get('type')=='PLANNER_RESPONSE' else None
   if role:
    text,attachments=text_parts(j.get('content',''));t=turn(role,text,j.get('created_at'),attachments)
    if t:t['exact_signature']=digest(compact(j))
    turns.append(t)
    created=created or j.get('created_at','')
 id=next((p for p in Path(path).parts if re.fullmatch(r'[0-9a-f-]{36}',p)),Path(path).stem)
 m=agy_metadata().get(id,{})
 result=conversation('Antigravity',id,turns,path,created=created,cwd=m.get('cwd',''),title=m.get('title',''),complete='\\chunks\\' not in str(path) and not malformed)
 if malformed:result['parser_warning']='Malformed JSONL record; preserved as an incomplete source.'
 return [result]
def ro_db(path):return sqlite3.connect(Path(path).resolve().as_uri()+'?mode=ro',uri=True,timeout=30)
def codex_metadata():
 p=Path(home(r'.codex\state_5.sqlite'))
 if not p.exists():return {}
 with closing(ro_db(p)) as c:
  columns={r[1] for r in c.execute('pragma table_info(threads)')}
  fields=['id','title','cwd','created_at']+[name for name in ('source','thread_source','agent_path','agent_nickname') if name in columns]
  result={}
  for row in c.execute('select '+','.join(fields)+' from threads'):
   meta=dict(zip(fields,row));meta['created']=meta.pop('created_at');result[meta.pop('id')]=meta
  return result

def codex_origin(meta):
 """Native origin, independent of a transport message's role='user'."""
 source=meta.get('source');thread_source=meta.get('thread_source') or ''
 if isinstance(source,str) and source.startswith('{'):
  try:source=json.loads(source)
  except ValueError:pass
 subagent=source.get('subagent') if isinstance(source,dict) else None
 spawn=subagent.get('thread_spawn') or {} if isinstance(subagent,dict) else {}
 generated=bool(spawn or isinstance(source,dict) and 'subagent' in source or meta.get('parent_thread_id') or meta.get('agent_path') or thread_source not in ('','user','realtime_voice'))
 kind='agent_task' if generated else 'human' if thread_source in ('user','realtime_voice') or source in ('vscode','cli','exec') else 'unknown'
 return {'kind':kind,'thread_source':thread_source or ('subagent' if generated else ''),'agent_path':meta.get('agent_path') or spawn.get('agent_path') or '', 'parent_thread_id':meta.get('parent_thread_id') or spawn.get('parent_thread_id') or ''}

def annotate_codex_origin(item,meta):
 origin=codex_origin(meta);item['source_origin']=origin
 for t in item['turns']:
  if t['role']=='user':t['source_origin']=origin.copy()
 return item

def source_origin(item,source_turn=None,metadata=None):
 """Resolve old snapshots from native metadata without rewriting originals."""
 if item.get('agent')!='Codex':return (source_turn or {}).get('source_origin') or {'kind':'user_role','thread_source':''}
 stored=(source_turn or {}).get('source_origin') or item.get('source_origin')
 if stored and stored.get('kind')=='agent_task':return stored
 try:known=(codex_metadata() if metadata is None else metadata).get(item.get('session_id') or item.get('id'),{})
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
   turns=[];malformed=False;raw_signature=hashlib.sha256()
   for ts,kind,data in c.execute("select created_at_ms,item_type,item_json from thread_items where thread_id=? and item_type in ('userMessage','agentMessage') order by rollout_ordinal",(id,)):
    raw_signature.update(compact([kind,data]).encode('utf-8'))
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
   if malformed:result.update(complete=False,origin_signature=raw_signature.hexdigest(),parser_warning='Malformed visible item; preserved as an incomplete source.')
   yield result
   seen[id]=ordinal
def read_hermes_db(path):
 with ro_db(path) as c:
  cols={r[1] for r in c.execute('pragma table_info(sessions)')}
  fields='id,title,started_at,cwd' if 'title' in cols else "id,'' as title,started_at,cwd"
  for id,title,created,cwd in c.execute('select '+fields+' from sessions'):
   turns=[]
   for role,text,ts in c.execute("select role,content,timestamp from messages where session_id=? and role in ('user','assistant') order by id",(id,)):
    t=turn(role,text,ts)
    if t:turns.append(t)
   yield conversation('Hermes',id,turns,path,title=title or '',cwd=cwd or '',created=created,selector='session:'+id)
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
_AGY_METADATA=None
_AGY_METADATA_FP=None
def agy_metadata():
 global _AGY_METADATA,_AGY_METADATA_FP
 p=Path(home(r'.gemini\antigravity-cli\conversation_summaries.db'));current_fp=fingerprint(p)
 if _AGY_METADATA is not None and _AGY_METADATA_FP==current_fp:return _AGY_METADATA
 _AGY_METADATA={};_AGY_METADATA_FP=current_fp
 if p.exists():
  import urllib.parse
  with ro_db(p) as c:
   for id,title,uris in c.execute('select conversation_id,title,workspace_uris from conversation_summaries'):
    try:items=json.loads(uris or '[]');uri=items[0] if items else ''
    except ValueError:uri=uris or ''
    cwd=urllib.parse.unquote(str(uri)).replace('file:///','').replace('/','\\')
    _AGY_METADATA[id]={'title':title,'cwd':cwd}
 return _AGY_METADATA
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
 m=agy_metadata().get(id,{})
 return [conversation('Antigravity',id,turns,path,selector='trajectory:'+id,title=m.get('title',''),cwd=m.get('cwd',''))]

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
   return [conversation('Antigravity','cli-history',turns,p,complete=False)]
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
