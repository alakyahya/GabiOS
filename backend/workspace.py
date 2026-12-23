"""The list of conversations. Titles and dates only; the messages stay in the database until one is opened."""
from collections import Counter
from operator import itemgetter

from fastapi import APIRouter

from .readcache import answer,remember
router=APIRouter();STORE=None
def setup(store):
 global STORE
 STORE=store

def conversation_order():
 """Every conversation, newest first, and how many each agent has."""
 rows=sorted(STORE.sessions(),key=itemgetter('last_at'),reverse=True)
 return rows,per_agent(rows)

def per_agent(rows,*always):
 counts=Counter(map(itemgetter('agent'),rows));counts.update({name:0 for name in always if name})
 return [{'agent':name,'count':count} for name,count in counts.most_common()]

def alike(row):
 """What the orders of one kind have in common on one day; '' for a conversation of its own."""
 return row['kind'] and (row['last_at'][:10],row['agent'],row['project'],row['kind'])

def collapsed(rows):
 """Conversations of one day that began with the same kind of order become one entry that says how many others there are."""
 result=[];first={}
 for row in rows:
  key=alike(row)
  if key and key in first:first[key]['repeats']+=1;continue
  entry={**row,'repeats':0};result.append(entry)
  if key:first[key]=entry
 return result

@router.get('/api/conversation-list')
def conversation_list_answer(query:str='',agent:str='',project:str='',offset:int=0,limit:int=30,collapse:bool=False,yours:bool=False,like:str=''):
 args=(query,agent,project,offset,limit,collapse,yours,like)
 return answer(STORE,('conversation-list',*args),('conversations',),lambda:conversation_list(*args))

def conversation_list(query='',agent='',project='',offset=0,limit=30,collapse=False,only_yours=False,like=''):
 """`project` is the name of a project or the id of its card. `like` asks for the others behind the entry of this conversation."""
 limit=max(1,min(limit,5000));offset=max(0,offset);project=STORE.project_name(project) or project
 order,agents=remember(STORE,'conversation-order',('conversations',),conversation_order)
 found=None
 if query:
  part='%'+query+'%'
  found={r[0] for r in STORE.reader().execute('select hash from conversations where title like ? or project like ? or cwd like ?',(part,part,part))}
 chosen=order
 if project or found is not None:
  chosen=[r for r in order if (not project or r['project']==project) and (found is None or r['hash'] in found)]
  agents=per_agent(chosen,agent)
 own=[r for r in chosen if r['held']=='person']
 if only_yours:chosen,agents=own,per_agent(own,agent)
 if agent:chosen,own=([r for r in rows if r['agent']==agent] for rows in (chosen,own))
 if like:
  key=next((alike(r) for r in chosen if r['hash']==like),'')
  chosen=[r for r in chosen if r['hash']!=like and alike(r)==key] if key else []
 elif collapse:chosen=remember(STORE,('collapsed',query,agent,project,only_yours),('conversations',),lambda:collapsed(chosen))
 return {'items':[{name:value for name,value in r.items() if name!='kind'} for r in chosen[offset:offset+limit]],'total':len(chosen),'yours':len(own),'offset':offset,'limit':limit,'agents':agents,'date_meaning':'last_message','selection':'one_current_snapshot_per_session'}

def conversation_captures(agent:str,session_id:str):
 db=STORE.reader()
 rows=[dict(r) for r in db.execute('select hash,agent,session_id,title,created,project,turn_count,updated from conversations where agent=? and session_id=?',(agent,session_id))]
 for row in rows:
  row['captures']=[dict(r) for r in db.execute('select id,path,selector,duplicate_of,proof,updated from captures where hash=? order by updated desc',(row['hash'],))]
  row['previous_snapshots']=db.execute('select count(*) from conversation_aliases where target=?',(row['hash'],)).fetchone()[0]
 return {'items':rows,'total':len(rows),'selection':'one_current_snapshot_per_session','originals_preserved':True}
