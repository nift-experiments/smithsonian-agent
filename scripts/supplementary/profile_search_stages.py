#!/usr/bin/env python3
"""Direct in-process stage profiling of search_server.search() without HTTP."""
import argparse, importlib.util, json, os, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from search_query_suite import build_queries

def load_mod(path, dbroot):
    spec=importlib.util.spec_from_file_location('search_srv',path)
    mod=importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    mod.ROOT=Path(path).resolve().parents[1]
    mod.load_unit_names(); mod.load_index(Path(dbroot).resolve())
    return mod

def timed_search(mod, params):
    q=(params.get('q') or '').strip()[:200]
    page=max(1,min(int(params.get('page') or '1'),500)); per_page=max(1,min(int(params.get('per_page') or '20'),100))
    filters=[]; args=[]; active=[]
    for name,(col,kind) in mod.FILTERS.items():
        val=(params.get(name) or '').strip()[:300]
        if not val: continue
        active.append(name)
        if kind=='eq': filters.append(f'r.{col} = ?'); args.append(val)
        else: filters.append(f'instr(r.{col}, ?) > 0'); args.append(mod.SEP+val+mod.SEP)
    fts=mod.fts_query(q); offset=(page-1)*per_page
    t0=time.perf_counter()
    version=mod.db_version(); t_ver=time.perf_counter()
    base_params={'q':q}
    for name in active: base_params[name]=(params.get(name) or '').strip()
    cache_key=(tuple(sorted(base_params.items())),page,per_page,version)
    cached=None if getattr(mod,'NO_CACHE',False) else mod.cache_get(cache_key,version)
    t_cache=time.perf_counter()
    if cached is not None:
        return {'cached':True,'total_s':round(time.perf_counter()-t0,4)}
    where=(' AND '.join(filters)) if filters else ''
    if 'unit' in active: shards=mod._unit_shards.get(base_params['unit'],[])
    else: shards=mod._shards
    limit=offset+per_page
    def task(sh):
        submit_wall=time.perf_counter()
        with sh.lock:
            lock_wall=time.perf_counter()
            conn=sh.conn
            if fts:
                if where:
                    tc0=time.perf_counter(); total=conn.execute(f"SELECT count(*) FROM records_fts CROSS JOIN records r ON r.rid = records_fts.rowid WHERE records_fts MATCH ? AND {where}",[fts,*args]).fetchone()[0]; tc1=time.perf_counter()
                    rows=conn.execute(f"SELECT records_fts.rowid AS rid, records_fts.rank AS score FROM records_fts CROSS JOIN records r ON r.rid = records_fts.rowid WHERE records_fts MATCH ? AND {where} ORDER BY records_fts.rank, records_fts.rowid LIMIT ?",[fts,*args,limit]).fetchall(); ti1=time.perf_counter()
                else:
                    tc0=time.perf_counter(); total=conn.execute("SELECT count(*) FROM records_fts WHERE records_fts MATCH ?",[fts]).fetchone()[0]; tc1=time.perf_counter()
                    rows=conn.execute("SELECT rowid AS rid, rank AS score FROM records_fts WHERE records_fts MATCH ? ORDER BY rank, rowid LIMIT ?",[fts,limit]).fetchall(); ti1=time.perf_counter()
            else:
                tc0=time.perf_counter(); total=conn.execute(f"SELECT count(*) FROM records r WHERE {where}",args).fetchone()[0]; tc1=time.perf_counter()
                rows=conn.execute(f"SELECT rid, 0 AS score FROM records r WHERE {where} ORDER BY r.rid LIMIT ?",[*args,limit]).fetchall(); ti1=time.perf_counter()
            # lock wait approximated by time inside lock before query starts? cannot know acquisition time separately from submit
            lock_acquire=lock_wall-submit_wall
            return total,[(r['score'],sh.idx,r['rid']) for r in rows],{'queue_and_lock_s':lock_acquire,'lock_wait_s':0.0,'count_s':tc1-tc0,'ids_s':ti1-tc1,'total_s':ti1-tc0}
    t_f0=time.perf_counter()
    if len(shards)==1:
        raw=[(task(shards[0]),shards[0])]
    elif shards:
        futs=[mod._pool.submit(task,sh) for sh in shards]
        raw=[(f.result(),sh) for f,sh in zip(futs,shards)]
    else: raw=[]
    t_fan=time.perf_counter()
    total=sum(x[0][0] for x in raw); hits=[]
    for (t,hits_s,stats),sh in raw: hits.extend(hits_s)
    t_merge0=time.perf_counter()
    if fts: hits.sort(key=lambda x:(x[0],x[1],x[2]))
    else: hits.sort(key=lambda x:(x[1],x[2]))
    page_items=[(idx,rid) for _score,idx,rid in hits[offset:offset+per_page]]
    t_merge=time.perf_counter()
    results=mod.fetch_rows(page_items); t_fetch=time.perf_counter()
    facets=mod.facet_rows(version); t_facets=time.perf_counter()
    payload={'ok':True,'q':q,'total':total,'page':page,'per_page':per_page,'results':results,'facets':facets}
    body=json.dumps(payload,separators=(',',':')).encode(); t_ser=time.perf_counter()
    if not getattr(mod,'NO_CACHE',False): mod.cache_put(cache_key,payload)
    return {'cached':False,'total_s':round(t_ser-t0,4),'version_s':round(t_ver-t0,5),'cache_s':round(t_cache-t_ver,5),'fanout_wall_s':round(t_fan-t_cache,4),'fanout_queue_and_lock_max_s':max([x[0][2]['queue_and_lock_s'] for x in raw],default=0),'sql_count_sum_s':round(sum(x[0][2]['count_s'] for x in raw),4),'sql_ids_sum_s':round(sum(x[0][2]['ids_s'] for x in raw),4),'sql_total_sum_s':round(sum(x[0][2]['total_s'] for x in raw),4),'merge_s':round(t_merge-t_merge0,5),'fetch_s':round(t_fetch-t_merge,4),'facets_s':round(t_facets-t_fetch,5),'serialize_s':round(t_ser-t_facets,5),'bytes':len(body),'total':total,'shards':len(shards),'slowest_shards':[{'unit':sh.unit,'total_s':round(st['total_s'],4),'count_s':round(st['count_s'],4),'ids_s':round(st['ids_s'],4)} for (t,h,st),sh in sorted(raw,key=lambda z:-z[0][2]['total_s'])[:5]]}

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--server',type=Path,required=True); ap.add_argument('--project',type=Path,required=True); ap.add_argument('--db',type=Path,required=True); ap.add_argument('--out',type=Path,required=True); ap.add_argument('--rounds',type=int,default=1); a=ap.parse_args()
    mod=load_mod(a.server,a.db); qs=build_queries(a.project)
    if mod._shards and not hasattr(mod._shards[0], 'lock'):
        raise SystemExit('profile_search_stages.py targets the archived lock/conn baseline server; use search_server_baseline.py for stage decomposition')
    out={'server':str(a.server),'queries':[]}
    for q in qs:
        recs=[timed_search(mod,q['params']) for _ in range(a.rounds)]
        out['queries'].append({'name':q['name'],'kind':q['kind'],'params':q['params'],'runs':recs})
    a.out.parent.mkdir(parents=True,exist_ok=True); a.out.write_text(json.dumps(out,indent=2)+'\n')
    print(json.dumps({'queries':[{ 'name':x['name'],'ms':round(x['runs'][-1].get('total_s',0)*1000,1),'fanout':round(x['runs'][-1].get('fanout_wall_s',0)*1000,1),'sql_sum':round(x['runs'][-1].get('sql_total_sum_s',0)*1000,1),'fetch':round(x['runs'][-1].get('fetch_s',0)*1000,1),'facets':round(x['runs'][-1].get('facets_s',0)*1000,1)} for x in out['queries']]},indent=2))
if __name__=='__main__': main()
