#!/usr/bin/env python3
import argparse, http.client, json, os, random, re, socket, statistics, subprocess, sys, time, urllib.parse
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from search_query_suite import build_queries

def wait_port(port, timeout=30):
    t=time.time()
    while time.time()-t<timeout:
        try:
            with socket.create_connection(('127.0.0.1',port),timeout=0.5): return True
        except OSError: time.sleep(0.1)
    return False

def request(conn, params):
    url='/api/search?'+urllib.parse.urlencode(params)
    t=time.perf_counter()
    try:
        conn.request('GET', url, headers={'Connection':'keep-alive'})
        r=conn.getresponse(); body=r.read()
        ms=(time.perf_counter()-t)*1000.0
        try: obj=json.loads(body)
        except Exception: obj={}
        return {'ms':round(ms,3),'status':r.status,'bytes':len(body),'total':obj.get('total'),'results':len(obj.get('results',[])) if isinstance(obj.get('results'),list) else None,'error':None}
    except Exception as e:
        return {'ms':round((time.perf_counter()-t)*1000.0,3),'status':None,'bytes':0,'error':str(e)}

def percentile(vals,p):
    if not vals: return None
    s=sorted(vals); k=min(len(s)-1,max(0,int(round((p/100.0)*(len(s)-1)))))
    return round(s[k],3)

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--project',type=Path,required=True)
    ap.add_argument('--port',type=int,required=True)
    ap.add_argument('--out',type=Path,required=True)
    ap.add_argument('--rounds',type=int,default=3)
    ap.add_argument('--warmup',action='store_true')
    ap.add_argument('--cold',action='store_true')
    ap.add_argument('--drop-caches',action='store_true')
    ap.add_argument('--names',default='')
    a=ap.parse_args()
    if not wait_port(a.port): raise SystemExit('server not ready')
    qs=build_queries(a.project)
    if a.names:
        wanted=set(a.names.split(',')); qs=[q for q in qs if q['name'] in wanted]
    conn=http.client.HTTPConnection('127.0.0.1',a.port,timeout=180)
    if a.drop_caches:
        subprocess.run(['sync'],check=False)
        try: Path('/proc/sys/vm/drop_caches').write_text('3\n')
        except Exception as e: print('drop_caches failed',e,file=sys.stderr)
    records=[]
    if a.warmup:
        for q in qs: request(conn,q['params'])
    for r in range(a.rounds):
        for q in qs:
            rec=request(conn,q['params']); rec.update({'query':q['name'],'kind':q['kind'],'round':r+1,'params':q['params']})
            records.append(rec)
    conn.close()
    byq={}
    for q in qs:
        rs=[x for x in records if x['query']==q['name']]
        if len(rs)==1:
            byq[q['name']]=rs[0]
        else:
            byq[q['name']]={'ms_median':round(statistics.median(x['ms'] for x in rs),3),'ms_min':min(x['ms'] for x in rs),'ms_max':max(x['ms'] for x in rs),'status':rs[-1]['status'],'total':rs[-1]['total'],'bytes':rs[-1]['bytes'],'error':rs[-1]['error']}
    allms=[x['ms'] for x in records if x['error'] is None]
    summary={'n':len(records),'errors':sum(1 for x in records if x['error'] or x['status']!=200),'ms':{'p50':percentile(allms,50),'p90':percentile(allms,90),'p95':percentile(allms,95),'p99':percentile(allms,99),'p999':percentile(allms,99.9),'max':max(allms) if allms else None,'mean':round(statistics.mean(allms),3) if allms else None}}
    out={'project':str(a.project),'port':a.port,'cold':a.cold,'drop_caches':a.drop_caches,'rounds':a.rounds,'queries':len(qs),'summary':summary,'by_query':byq,'records':records}
    a.out.parent.mkdir(parents=True,exist_ok=True); a.out.write_text(json.dumps(out,indent=2)+'\n')
    print(json.dumps(summary,indent=2))
if __name__=='__main__': main()
