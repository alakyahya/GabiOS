import json,sys,uuid,urllib.request
sys.stdout.reconfigure(encoding='utf-8')
session=uuid.uuid4().hex;model=sys.argv[1] if len(sys.argv)>1 else 'qwen3:1.7b';project=sys.argv[2] if len(sys.argv)>2 else 'Tümü';messages=[]
print('GabiOS · yerel Ollama. Model:',model,'· proje:',project,'· çıkış: /bye')
while True:
 try:prompt=input('Sen > ')
 except (EOFError,KeyboardInterrupt):break
 if prompt.strip()=='/bye':break
 if not prompt.strip():continue
 messages.append({'role':'user','content':prompt})
 data={'model':model,'messages':messages,'stream':False,'think':False,'gabios_session_id':session,'gabios_project':project,'keep_alive':0}
 try:
  req=urllib.request.Request('http://127.0.0.1:8790/api/chat',data=json.dumps(data,ensure_ascii=False).encode(),headers={'Content-Type':'application/json'})
  result=json.load(urllib.request.urlopen(req,timeout=180));text=result.get('message',{}).get('content','');print('Ollama >',text);messages.append({'role':'assistant','content':text})
  print('Hafıza:',len(result.get('gabios_context',{}).get('notes',[])),'kayıt')
 except Exception as e:print('Bağlantı hatası:',e);messages.pop()
