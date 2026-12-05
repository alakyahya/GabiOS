import sys,json,urllib.request,urllib.parse
from pathlib import Path
if sys.stdout is not None:sys.stdout.reconfigure(encoding='utf-8')
base='http://127.0.0.1:8790'
def get(path):
 with urllib.request.urlopen(base+path,timeout=15) as r:return json.load(r)
def post(path,data):
 token=(Path(__file__).resolve().parents[1]/'data'/'api-token.txt').read_text(encoding='utf-8').strip()
 req=urllib.request.Request(base+path,data=json.dumps(data,ensure_ascii=False).encode('utf-8'),method='POST',headers={'Content-Type':'application/json','X-GabiOS-Token':token})
 with urllib.request.urlopen(req,timeout=30) as r:return json.load(r)
def main():
 command=sys.argv[1] if len(sys.argv)>1 else 'health'
 if command=='health':result=get('/api/health')
 elif command=='context':result=get('/api/context?'+urllib.parse.urlencode({'query':' '.join(sys.argv[2:]),'budget':1800,'agent':'cli'}))
 elif command=='sources':result=get('/api/sources')
 elif command=='session-open':
  if len(sys.argv)<5:raise SystemExit('session-open <real-session-id> <project> <query>')
  result=post('/api/v2/agent-sessions/open',{'session_id':sys.argv[2],'project':sys.argv[3],'query':' '.join(sys.argv[4:]),'agent':'Codex','budget':1800})
 elif command=='session-close':
  if len(sys.argv)!=3:raise SystemExit('session-close <real-session-id>')
  result=post('/api/v2/agent-sessions/close',{'session_id':sys.argv[2],'agent':'Codex','proposals':[]})
 elif command=='scan':
  token=(Path(__file__).resolve().parents[1]/'data'/'api-token.txt').read_text(encoding='utf-8').strip();req=urllib.request.Request(base+'/api/scan',data=b'{}',headers={'Content-Type':'application/json','X-GabiOS-Token':token});result=json.load(urllib.request.urlopen(req))
 else:raise SystemExit('Commands: health, context <query>, scan, sources, session-open <real-id> <project> <query>, session-close <real-id>')
 print(json.dumps(result,ensure_ascii=False,indent=2))
if __name__=='__main__':main()
