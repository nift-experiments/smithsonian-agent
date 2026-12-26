#!/usr/bin/env python3
import argparse, json, sqlite3, time, urllib.parse
from pathlib import Path

def ftsq(q):
    import re
    toks=re.findall(r'[\w\u00c0-\uffff]+',q,re.UNICODE)[:8]
    return ' AND '.join(f'"{t.replace(chr(34),chr(34)*2)}"*' for t in toks) if toks else None

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--db',type=Path,required=True); ap.add_argument('--out',type=Path,required=True); a=ap.parse_args()
    man=json.loads((a.db/'manifest.json').read_text())
    shards=man['shards']
    big=max(shards,key=lambda s:s['records'])
    path=a.db/'shards'/big['file']
    conn=sqlite3.connect(f'file:{path}?mode=ro',uri=True,timeout=30)
    conn.execute('PRAGMA query_only=ON'); conn.execute('PRAGMA cache_size=-32000')
    cases=[]
    def run(name,sql,args,repeat=1):
        try:
            plan=[list(r) for r in conn.execute('EXPLAIN QUERY PLAN '+sql,args).fetchall()]
        except Exception as e:
            plan=[['ERROR',str(e)]]
        t=time.perf_counter()
        try:
            rows=conn.execute(sql,args).fetchall()
            val=rows[0][0] if len(rows)==1 and len(rows[0])==1 else len(rows)
            err=None
        except Exception as e:
            val=None; err=str(e)
        ms=round((time.perf_counter()-t)*1000,3)
        cases.append({'name':name,'sql':sql,'args':args,'plan':plan,'seconds':round(ms/1000,4),'ms':ms,'result':val,'error':err})
    fts=ftsq('specimen')
    run('fts_count_unfiltered_common', 'SELECT count(*) FROM records_fts WHERE records_fts MATCH ?', [fts])
    run('fts_rank_top_unfiltered_common', 'SELECT rowid, rank FROM records_fts WHERE records_fts MATCH ? ORDER BY rank, rowid LIMIT 20', [fts])
    run('fts_rank_explain_plan', 'SELECT rowid FROM records_fts WHERE records_fts MATCH ? ORDER BY rank LIMIT 20', [fts])
    run('fts_rowid_top_unfiltered_common', 'SELECT rowid FROM records_fts WHERE records_fts MATCH ? LIMIT 20', [fts])
    run('fts_count_filtered_type', 'SELECT count(*) FROM records_fts CROSS JOIN records r ON r.rid = records_fts.rowid WHERE records_fts MATCH ? AND r.type = ?', [fts,'edanmdm'])
    run('fts_rank_filtered_type', 'SELECT records_fts.rowid AS rid, records_fts.rank AS score FROM records_fts CROSS JOIN records r ON r.rid = records_fts.rowid WHERE records_fts MATCH ? AND r.type = ? ORDER BY records_fts.rank, records_fts.rowid LIMIT 20', [fts,'edanmdm'])
    run('filter_type_count', 'SELECT count(*) FROM records r WHERE r.type = ?', ['edanmdm'])
    run('filter_type_top', 'SELECT rid FROM records r WHERE r.type = ? ORDER BY r.rid LIMIT 20', ['edanmdm'])
    run('filter_unit_count', 'SELECT count(*) FROM records r WHERE r.unit = ?', [big['unit']])
    run('records_by_rid', 'SELECT r.rid, r.id, r.url, r.unit, r.type, r.title FROM records r WHERE r.rid IN (1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20)', [])
    run('fts_unfiltered_uncommon', 'SELECT count(*) FROM records_fts WHERE records_fts MATCH ?', [ftsq('okapi')])
    conn.close()
    out={'database':str(a.db),'largest_shard':big,'cases':cases}
    a.out.parent.mkdir(parents=True,exist_ok=True); a.out.write_text(json.dumps(out,indent=2)+'\n')
    print(json.dumps({'largest':big,'cases':[{'name':c['name'],'ms':c['ms'],'result':c['result'],'plan':c['plan'][:4],'error':c['error']} for c in cases]},indent=2))
if __name__=='__main__': main()
