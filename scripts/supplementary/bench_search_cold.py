#!/usr/bin/env python3
import argparse, http.client, json, os, socket, subprocess, sys, time, urllib.parse
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from search_query_suite import build_queries
NAMES=['title_1','exact_identifier_0','common_portrait','common_specimen','uncommon_okapi','zero_zzzz','filter_unit_botany','filter_unit_botany_specimen','filter_type_component','broad_page2']
def wait_port(port,timeout=30):
 t=time.time()
 while time.time()-t<timeout:
  try:
   with socket.create_connection(('127.0.0.1',port),timeout=0.5): return True
  except OSError: time.sleep(0.1)
 return False
def main():
 ap=argparse.ArgumentParser(); ap.add_argument('--project',type=Path,required=True); ap.add_argument('--port',type=int,default=18200); ap.add_argument('--out',type=Path,required=True); a=ap.parse_args()
 qs={q['name']:q for q in build_queries(a.project)}
 out={'project':str(a.project),'queries':[]}
 for name in NAMES:
  if name not in qs: continue
  q=qs[name]
  subprocess.run(['sync'],check=False)
  try: Path('/proc/sys/vm/drop_caches').write_text('3\n')
  except Exception: pass
  p=subprocess.Popen([sys.executable,str(a.project/'scripts/search_server.py'),'--db',str(a.project/'generated/search-shards'),'--host','127.0.0.1','--port',str(a.port)],cwd=a.project,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,env={**os.environ,'SEARCH_NO_CACHE':'1'})
  try:
   if not wait_port(a.port): raise SystemExit('server failed start')
   conn=http.client.HTTPConnection('127.0.0.1',a.port,timeout=180)
   url='/api/search?'+urllib.parse.urlencode(q['params'])
   rec={'name':name,'params':q['params']}
   for label in ['cold','warm_after_cold']:
    t=time.perf_counter()
    try:
     conn.request('GET',url); r=conn.getresponse(); body=r.read(); ms=(time.perf_counter()-t)*1000
     obj=json.loads(body); rec[label]={'ms':round(ms,2),'status':r.status,'total':obj.get('total'),'bytes':len(body)}
    except Exception as e: rec[label]={'ms':round((time.perf_counter()-t)*1000,2),'error':str(e)}
   conn.close(); out['queries'].append(rec)
  finally:
   p.terminate()
   try: p.wait(timeout=5)
   except Exception: p.kill()
 a.out.parent.mkdir(parents=True,exist_ok=True); a.out.write_text(json.dumps(out,indent=2)+'\n')
 print(json.dumps([{x['name']:x.get('cold',{}).get('ms')} for x in out['queries']],indent=2))
if __name__=='__main__': main()
