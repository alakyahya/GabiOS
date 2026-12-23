"""Source-preserving memory lifecycle, optimistic restore, and typed relationships."""
import json,zlib,difflib,uuid
from fastapi import APIRouter,HTTPException,Body
from .core import Conflict,now,validity
from .readcache import answer,fresh

router=APIRouter(prefix='/api/v2')
STORE=None
RELATION_TYPES={'references','supports','contradicts','supersedes','belongs_to','mentions','related_to','depends_on','produced'}

def setup(store):
 global STORE
 STORE=store

def get_note(id):
 try:return STORE.note(id)
 except KeyError:raise HTTPException(404,'Kayıt bulunamadı')

def baseline(id):
 """The record; its present form joins the revisions if it is not among them yet."""
 n=get_note(id)
 if not STORE.db.execute('select 1 from note_revisions where note_id=? and revision=?',(id,n.get('revision',1))).fetchone():STORE._snapshot_note(n,'baseline');STORE.db.commit()
 return n

def snapshot(id,revision):
 baseline(id)
 row=STORE.db.execute('select data from note_revisions where note_id=? and revision=?',(id,revision)).fetchone()
 if not row:raise HTTPException(404,'Bu revizyonun anlık görüntüsü yok; geçmiş durum uydurulmaz.')
 return json.loads(zlib.decompress(row['data']).decode('utf-8'))

def lean(n):
 result={k:v for k,v in n.items() if k not in ('sources','history','quote','content_key','_revision_actor')}
 result['sources_total']=len(n.get('sources',[]));result['history_total']=len(n.get('history',[]))
 result['sources']=[{k:v for k,v in s.items() if k!='quote'} for s in n.get('sources',[])[:2]]
 return result

def conflict(error,id):
 raise HTTPException(409,{'error':str(error),'current':lean(get_note(id))})

@router.get('/memory/{id}/revisions')
def revisions_answer(id:str):return fresh(STORE,('notes',),lambda:revisions(id))

def revisions(id):
 with STORE.lock:
  current=baseline(id)
  rows=STORE.db.execute('select revision,at,actor,title,status from note_revisions where note_id=? order by revision desc',(id,)).fetchall()
  return {'id':id,'currentRevision':current.get('revision',1),'revisions':[dict(r) for r in rows]}

@router.get('/memory/{id}/revisions/{revision}')
def revision_answer(id:str,revision:int,compareTo:int|None=None):return fresh(STORE,('notes',),lambda:difference(id,revision,compareTo))

def difference(id,revision,compareTo=None):
 with STORE.lock:
  n=snapshot(id,revision);other=snapshot(id,compareTo) if compareTo is not None else get_note(id)
  changes=[]
  for key in sorted(set(n)|set(other)):
   if key in ('_revision_actor','content_key'):continue
   if n.get(key)==other.get(key):continue
   if key in ('sources','history'):changes.append({'field':key,'before':len(n.get(key,[])),'after':len(other.get(key,[])),'counts':True})
   else:changes.append({'field':key,'before':n.get(key),'after':other.get(key)})
  return {'id':id,'revision':revision,'compareTo':other.get('revision',1),'snapshot':lean(n),'diff':changes,'bodyDiff':''.join(difflib.unified_diff(n.get('body','').splitlines(True),other.get('body','').splitlines(True),fromfile='revision-'+str(revision),tofile='revision-'+str(other.get('revision',1))))}

@router.post('/memory/{id}/restore')
def restore(id:str,data:dict=Body(...)):
 data=dict(data)
 if not isinstance(data.get('revision'),int) or not isinstance(data.get('expectedRevision'),int):raise HTTPException(422,'revision ve expectedRevision gerekli')
 with STORE.lock:
  old=get_note(id);target=snapshot(id,data['revision'])
  # Restore meaningful content and properties. Preserve all evidence acquired since that revision.
  sources=list(old.get('sources',[]))
  for source in target.get('sources',[]):
   if source not in sources:sources.append(source)
  target.update(sources=sources,history=[{'text':str(data['revision'])+'. revizyon kullanıcı tarafından geri alındı.','time':now()},*old.get('history',[])])
  for key in ('revision','updatedAt','date','_revision_actor'):target.pop(key,None)
  # A restore must also clear lifecycle fields absent from the old snapshot.
  for key in ('valid_from','valid_until','superseded_by','archived'):
   if key not in target:target[key]=None
  try:return lean(STORE.put_note(target,expected=data['expectedRevision'],actor='user'))
  except Conflict as e:conflict(e,id)
  except ValueError as e:raise HTTPException(422,str(e))

def add_relationship(from_id,to_id,type,explanation=''):
 if type not in RELATION_TYPES:raise HTTPException(422,'Desteklenen ilişki türleri: '+', '.join(sorted(RELATION_TYPES)))
 if from_id==to_id:raise HTTPException(422,'Kayıt kendisiyle ilişkilendirilemez')
 get_note(from_id);get_note(to_id)
 row=STORE.db.execute('select * from relationships where from_id=? and to_id=? and type=?',(from_id,to_id,type)).fetchone()
 at=now();id=row['id'] if row else 'REL-'+uuid.uuid4().hex[:16]
 STORE.db.execute('insert into relationships values(?,?,?,?,?,?,?) on conflict(from_id,to_id,type) do update set explanation=excluded.explanation,updated=excluded.updated',(id,from_id,to_id,type,str(explanation)[:2000],row['created'] if row else at,at));STORE.db.commit()
 STORE.event('relationship_updated',{'id':id,'fromId':from_id,'toId':to_id,'type':type})
 return dict(STORE.db.execute('select * from relationships where id=?',(id,)).fetchone())

@router.post('/memory/{id}/supersede')
def supersede(id:str,data:dict=Body(...)):
 data=dict(data);replacement=data.get('replacementId')
 if not replacement or not isinstance(data.get('expectedRevision'),int):raise HTTPException(422,'replacementId ve expectedRevision gerekli')
 with STORE.lock:
  old=get_note(id);new=get_note(replacement)
  if old.get('entity_type') or new.get('entity_type'):raise HTTPException(422,'Çalışma varlıkları kalıcı kararı değiştiremez')
  if new.get('status')!='Geçerli' or new.get('superseded_by') or validity(new)!='current':raise HTTPException(422,'Yerine geçecek kayıt şu anda geçerli olmalı')
  current=replacement;seen={id}
  while current:
   if current in seen:raise HTTPException(422,'Karar değişimi döngüsü oluşturulamaz')
   seen.add(current);current=get_note(current).get('superseded_by')
  try:
   updated=STORE.put_note({'id':id,'superseded_by':replacement,'valid_until':old.get('valid_until') or now(),'history':[{'text':replacement+' kararı bu kaydın yerine geçti.','time':now()},*old.get('history',[])]},expected=data['expectedRevision'],actor='user')
  except Conflict as e:conflict(e,id)
  except ValueError as e:raise HTTPException(422,str(e))
  edge=add_relationship(replacement,id,'supersedes',data.get('explanation','Yeni karar önceki kaydın yerini aldı.'))
  return {'note':lean(updated),'relationship':edge}

@router.get('/relationships')
def relationships_answer(id:str='',type:str=''):
 if id:get_note(id)
 return answer(STORE,('relationships',id,type),('relationships',),lambda:relationships(id,type))

def relationships(id='',type=''):
 rows=STORE.reader().execute("select * from relationships where (?='' or from_id=? or to_id=?) and (?='' or type=?) order by updated desc",(id,id,id,type,type)).fetchall()
 return {'relationships':[dict(r) for r in rows],'types':sorted(RELATION_TYPES)}

@router.post('/relationships')
def relationship(data:dict=Body(...)):
 data=dict(data)
 if not data.get('fromId') or not data.get('toId'):raise HTTPException(422,'fromId ve toId gerekli')
 with STORE.lock:return add_relationship(data['fromId'],data['toId'],data.get('type','related_to'),data.get('explanation',''))

@router.delete('/relationships/{id}')
def remove_relationship(id:str):
 with STORE.lock:
  row=STORE.db.execute('select * from relationships where id=?',(id,)).fetchone()
  if not row:raise HTTPException(404,'İlişki bulunamadı')
  STORE.db.execute('delete from relationships where id=?',(id,));STORE.db.commit();STORE.event('relationship_removed',dict(row));return {'removed':id}

@router.get('/memory-health')
def memory_health_answer():return answer(STORE,'memory-health',('notes','relationships'),memory_health)

def memory_health():
 notes=[n for n in STORE.records() if not n.get('entity_type')];counts={};db=STORE.reader()
 for n in notes:
  key='superseded' if n.get('superseded_by') else 'excluded' if n.get('excluded_curation') else n['validity'] if n['validity']!='current' else 'valid' if n['status']=='Geçerli' else 'review' if n['status']=='İncelemede' else 'draft'
  counts[key]=counts.get(key,0)+1
 issues=[{'id':n['id'],'title':n['title'],'issue':'Geçerli kaydın kaynak referansı yok'} for n in notes if n['status']=='Geçerli' and not n.get('sources_total') and not n.get('superseded_by')]
 contradictions=db.execute("select * from relationships where type='contradicts'").fetchall()
 return {'counts':counts,'total':len(notes),'issues':issues,'contradictions':[dict(r) for r in contradictions],'snapshotCoverage':db.execute('select count(distinct note_id) from note_revisions').fetchone()[0],'rule':'Tarihsel adaylar otomatik onaylanmaz; çelişkiler insan incelemesi bekler.'}
