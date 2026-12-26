#!/usr/bin/env python3
import argparse, http.client, json, os, socket, statistics, sys, threading, time, urllib.parse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from search_query_suite import build_queries, select_queries

def wait_port(port, timeout=30):
    t=time.time()
    while time.time()-t<timeout:
        try:
            with socket.create_connection(('127.0.0.1',port),timeout=0.5): return True
        except OSError: time.sleep(0.1)
    return False

def pct(vals,p):
    if not vals: return None
    s=sorted(vals); k=min(len(s)-1,max(0,int(round((p/100.0)*(len(s)-1)))))
    return round(s[k],3)

def read_cpu(pid):
    try:
        st=Path(f'/proc/{pid}/stat').read_text().split()
        return int(st[13])+int(st[14])
    except Exception: return None

def read_rss(pid):
    try:
        for l in Path(f'/proc/{pid}/status').read_text().splitlines():
            if l.startswith('VmRSS:'): return int(l.split()[1])
    except Exception: pass
    return 0

def read_io(pid):
    out={'read_bytes':0,'write_bytes':0}
    try:
        for l in Path(f'/proc/{pid}/io').read_text().splitlines():
            if l.startswith('read_bytes:'): out['read_bytes']=int(l.split()[1])
            elif l.startswith('write_bytes:'): out['write_bytes']=int(l.split()[1])
    except Exception: pass
    return out

def read_disk(name='sdc'):
    try:
        for l in Path('/proc/diskstats').read_text().splitlines():
            p=l.split()
            if p[2]==name: return {'read_sectors':int(p[5]),'write_sectors':int(p[9])}
    except Exception: pass
    return {'read_sectors':0,'write_sectors':0}

def read_iowait():
    try:
        for l in Path('/proc/stat').read_text().splitlines():
            if l.startswith('cpu '):
                p=[int(x) for x in l.split()[1:]]; return p[4]
    except Exception: pass
    return 0

class Monitor:
    def __init__(self, pid, disk='sdc'):
        self.pid=pid; self.disk=disk; self.stop=threading.Event(); self.samples=[]; self.th=None
    def start(self):
        if not self.pid: return
        self.t0=time.perf_counter(); self.c0=read_cpu(self.pid); self.io0=read_io(self.pid); self.d0=read_disk(self.disk); self.iw0=read_iowait()
        self.th=threading.Thread(target=self._run,daemon=True); self.th.start()
    def _run(self):
        while not self.stop.is_set():
            self.samples.append({'t':round(time.perf_counter()-self.t0,3),'rss_kib':read_rss(self.pid),'io':read_io(self.pid)})
            time.sleep(0.2)
    def finish(self):
        self.stop.set()
        if self.th: self.th.join(timeout=2)
        end=time.perf_counter(); cpu1=read_cpu(self.pid); io1=read_io(self.pid); d1=read_disk(self.disk); iw1=read_iowait()
        cpu_s=(cpu1-self.c0)/os.sysconf('SC_CLK_TCK') if cpu1 is not None and self.c0 is not None else 0
        wall=end-self.t0
        return {'wall_s':round(wall,3),'cpu_s':round(cpu_s,3),'cpu_percent':round(cpu_s/wall*100,1) if wall else 0,
                'rss_peak_kib':max([s['rss_kib'] for s in self.samples]+[0]),
                'read_bytes':io1['read_bytes']-self.io0['read_bytes'],'write_bytes':io1['write_bytes']-self.io0['write_bytes'],
                'disk_read_mib':round((d1['read_sectors']-self.d0['read_sectors'])*512/1048576,2),
                'disk_write_mib':round((d1['write_sectors']-self.d0['write_sectors'])*512/1048576,2),
                'iowait_ticks':iw1-self.iw0}

def one_request(conn, params, timeout=180):
    url='/api/search?'+urllib.parse.urlencode(params)
    t=time.perf_counter()
    try:
        conn.request('GET',url,headers={'Connection':'keep-alive'})
        r=conn.getresponse(); body=r.read(); ms=(time.perf_counter()-t)*1000.0
        return {'ms':ms,'status':r.status,'bytes':len(body),'error':None}
    except Exception as e:
        return {'ms':(time.perf_counter()-t)*1000.0,'status':None,'bytes':0,'error':str(e)}

def closed_loop(port, queries, clients, duration, timeout=180):
    stop=threading.Event(); barrier=threading.Barrier(clients+1); results=[]; lock=threading.Lock(); conns=[]
    def worker(idx):
        conn=http.client.HTTPConnection('127.0.0.1',port,timeout=timeout); conns.append(conn)
        barrier.wait(); i=idx
        local=[]
        end=time.time()+duration
        while time.time()<end and not stop.is_set():
            q=queries[i%len(queries)]
            rec=one_request(conn,q['params']); rec['query']=q['name']; local.append(rec); i+=1
        with lock: results.extend(local)
        try: conn.close()
        except Exception: pass
    ths=[threading.Thread(target=worker,args=(i,),daemon=True) for i in range(clients)]
    for t in ths: t.start()
    barrier.wait(); t0=time.perf_counter()
    for t in ths: t.join()
    wall=time.perf_counter()-t0
    return results, wall

def open_loop(port, queries, rate, duration, max_workers=64, timeout=180):
    tls=threading.local()
    def worker(i):
        if not hasattr(tls,'conn'): tls.conn=http.client.HTTPConnection('127.0.0.1',port,timeout=timeout)
        rec=one_request(tls.conn,queries[i%len(queries)]['params']); rec['query']=queries[i%len(queries)]['name']; return rec
    results=[]; lag=[]; t0=time.perf_counter(); n=int(rate*duration)
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futs=[]; sent=[]
        for i in range(n):
            due=t0+i/rate
            now=time.perf_counter()
            if due>now: time.sleep(due-now)
            lag.append(max(0.0,(time.perf_counter()-due)*1000.0))
            sent.append(ex.submit(worker,i))
        for f in sent:
            results.append(f.result())
    wall=time.perf_counter()-t0
    return results, wall, lag

def summarize(results, wall):
    ms=[x['ms'] for x in results if not x.get('error') and x.get('status')==200]
    errs=[x for x in results if x.get('error') or x.get('status')!=200]
    return {'requests':len(results),'errors':len(errs),'error_sample':errs[:5],'wall_s':round(wall,3),'req_per_s':round(len(results)/wall,2) if wall else 0,
            'ms':{'p50':pct(ms,50),'p90':pct(ms,90),'p95':pct(ms,95),'p99':pct(ms,99),'p999':pct(ms,99.9),'max':round(max(ms),3) if ms else None,'mean':round(statistics.mean(ms),3) if ms else None},
            'bytes_mean':round(statistics.mean([x['bytes'] for x in results if x.get('bytes') is not None]),1) if results else None}

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--project',type=Path,required=True); ap.add_argument('--port',type=int,required=True)
    ap.add_argument('--out',type=Path,required=True); ap.add_argument('--levels',default='1,2,4,8,16,32,64')
    ap.add_argument('--duration',type=float,default=6.0); ap.add_argument('--warmup',action='store_true')
    ap.add_argument('--server-pid',type=int,default=0); ap.add_argument('--open-rates',default='')
    ap.add_argument('--open-duration',type=float,default=8.0)
    ap.add_argument('--set',default='mixed')
    a=ap.parse_args()
    if not wait_port(a.port): raise SystemExit('server not ready')
    qs=build_queries(a.project)
    # use compact deterministic subset for throughput loops; include broad and filter classes but control skew
    qsel=select_queries(a.project,a.set)
    conn=http.client.HTTPConnection('127.0.0.1',a.port,timeout=180)
    if a.warmup:
        for q in qsel: one_request(conn,q['params'])
    conn.close()
    out={'project':str(a.project),'port':a.port,'set':a.set,'levels':[],'open_loop':[],'queries':[q['name'] for q in qsel]}
    for c in [int(x) for x in a.levels.split(',') if x.strip()]:
        mon=Monitor(a.server_pid); mon.start()
        results,wall=closed_loop(a.port,qsel,c,a.duration)
        m=mon.finish()
        row={'clients':c,**summarize(results,wall),'server':m,'client_max_inflight':c,'query_results':{q['name']:sum(1 for x in results if x['query']==q['name']) for q in qsel}}
        out['levels'].append(row); print(json.dumps({k:row[k] for k in ('clients','req_per_s','errors','ms','server') if k in row},default=str),flush=True)
    for rate in [float(x) for x in a.open_rates.split(',') if x.strip()]:
        mon=Monitor(a.server_pid); mon.start()
        results,wall,lag=open_loop(a.port,qsel,rate,a.open_duration)
        m=mon.finish()
        row={'rate':rate,'schedule_lag_ms':{'p50':pct(lag,50),'p95':pct(lag,95),'max':round(max(lag),3) if lag else None},**summarize(results,wall),'server':m}
        out['open_loop'].append(row); print(json.dumps({k:row[k] for k in ('rate','req_per_s','errors','ms','schedule_lag_ms','server') if k in row},default=str),flush=True)
    a.out.parent.mkdir(parents=True,exist_ok=True); a.out.write_text(json.dumps(out,indent=2)+'\n')
if __name__=='__main__': main()
