import sys,threading,webbrowser,urllib.request,faulthandler
from pathlib import Path
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
def running():
 try:
  with urllib.request.urlopen('http://127.0.0.1:8790/api/health',timeout=2) as r:return r.status==200
 except Exception:return False
if __name__=='__main__':
 (root/'data').mkdir(exist_ok=True)
 fault_log=open(root/'data'/'native-fault.log','a',encoding='utf-8')
 faulthandler.enable(file=fault_log,all_threads=True)
 no_browser='--no-browser' in sys.argv
 if running():
  if not no_browser:webbrowser.open('http://127.0.0.1:8790')
  raise SystemExit(0)
 print('GabiOS ortak hafıza servisi: http://127.0.0.1:8790',flush=True)
 print('Bu konsol servisi çalıştırır. Durdurmak için Ctrl+C kullanabilirsin.',flush=True)
 if not no_browser:threading.Timer(3,lambda:webbrowser.open('http://127.0.0.1:8790')).start()
 import uvicorn,asyncio
 # The IOCP accept loop can stop after WinError 64 on Windows; the selector loop does not.
 if sys.platform=='win32':asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
 class Server(uvicorn.Server):
  async def main_loop(self):
   while not await self.on_tick(0):await asyncio.sleep(1)  # by itself it asks ten times a second whether it should stop
 Server(uvicorn.Config('backend.server:app',host='127.0.0.1',port=8790,log_config=None,access_log=False,loop='none')).run()
