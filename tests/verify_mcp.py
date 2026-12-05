import asyncio,json,sys,urllib.request
from pathlib import Path
from mcp import ClientSession,StdioServerParameters
from mcp.client.stdio import stdio_client
root=Path(__file__).resolve().parents[1]
async def main():
 params=StdioServerParameters(command=str(root/'.venv'/'Scripts'/'python.exe'),args=[str(root/'scripts'/'memory_mcp.py')],cwd=str(root))
 async with stdio_client(params) as (read,write):
  async with ClientSession(read,write) as s:
   await s.initialize();tools=await s.list_tools();names=[t.name for t in tools.tools]
   assert {'memory_context','memory_record','memory_source','memory_history_search'}<=set(names)
   r=await s.call_tool('memory_context',{'query':'GabiOS dört ajan tekrar','project':'GabiOS','token_budget':1800,'agent':'Codex'})
   assert not r.isError
   text=next(c.text for c in r.content if c.type=='text');data=json.loads(text);assert data['estimated_tokens']<=1800;assert data['notes'];assert all(n['status']=='Geçerli' for n in data['notes'])
   h=await s.call_tool('memory_history_search',{'query':'GabiOS','limit':3});assert not h.isError
   notes=json.load(urllib.request.urlopen('http://127.0.0.1:8790/api/bootstrap'))['notes'];largest=max(notes,key=lambda n:n.get('sources_total',len(n.get('sources',[]))));largest=json.load(urllib.request.urlopen('http://127.0.0.1:8790/api/notes/'+largest['id']))
   bounded=await s.call_tool('memory_note',{'note_id':largest['id'],'token_budget':1600});assert not bounded.isError
   record=json.loads(next(c.text for c in bounded.content if c.type=='text'));assert record['estimated_tokens']<=1600;assert len(json.dumps(record,ensure_ascii=False,separators=(',',':')))//2<=1600;assert record['sources_total']==len(largest['sources']);assert len(record['sources'])<=1
   report={'mcp_tools':names,'context_notes':len(data['notes']),'estimated_tokens':data['estimated_tokens'],'history_search':'passed','largest_record_raw_characters':len(json.dumps(largest,ensure_ascii=False)),'bounded_record_tokens':record['estimated_tokens'],'source_list_clipped':True}
   (root/'data/mcp-verification.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(report,ensure_ascii=False))
if __name__=='__main__':asyncio.run(main())
