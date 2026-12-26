#!/usr/bin/env python3
import argparse, json, os, socket, subprocess, sys, time
from pathlib import Path

def proc_ticks():
    try:
        for l in Path('/proc/stat').read_text().splitlines():
            if l.startswith('cpu '):
                p=[int(x) for x in l.split()[1:]]; return p[3]+p[4]
    except Exception: pass
    return 0

def disk_bytes():
    try:
        for l in Path('/proc/diskstats').read_text().splitlines():
            p=l.split()
            if p[2]=='sdc': return int(p[5])*512, int(p[9])*512
    except Exception: pass
    return 0,0

def run_capture(cmd, cwd):
    t0=time.perf_counter(); io0=disk_bytes(); iw0=proc_ticks()
    p=subprocess.Popen(cmd,cwd=cwd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
    _,status,ru=os.wait4(p.pid,0); p.returncode=os.waitstatus_to_exitcode(status)
    out,_=p.communicate()
    wall=time.perf_counter()-t0
    io1=disk_bytes(); iw1=proc_ticks()
    rebuilt=None; built_line=None
    for l in out.splitlines():
        if 'files rebuilt successfully' in l or 'file rebuilt successfully' in l:
            try: rebuilt=int(l.split()[1])
            except Exception: pass
            built_line=l.strip()
        if 'tracked files are up to date' in l:
            rebuilt=0; built_line=l.strip()
        if 'specified files built successfully' in l: built_line=l.strip()
    return {'command':cmd,'rc':p.returncode,'wall_s':round(wall,4),'user_s':round(ru.ru_utime,4),'sys_s':round(ru.ru_stime,4),
            'max_rss_kib':int(ru.ru_maxrss),'rebuilt':rebuilt,'built_line':built_line,'stdout_tail':out[-800:],
            'disk_read_bytes':io1[0]-io0[0],'disk_write_bytes':io1[1]-io0[1],'cpu_iowait_ticks':iw1-iw0}

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('--project',type=Path,required=True); ap.add_argument('--out',type=Path,required=True)
    ap.add_argument('--settled',type=int,default=5); ap.add_argument('--settle-seconds',type=float,default=20.0); ap.add_argument('--interval',type=float,default=5.0)
    a=ap.parse_args(); proj=a.project.resolve(); nift=os.environ.get('NIFT_BIN','/root/bin/nift')
    routes=sorted((proj/'generated/routes/units').glob('*.jsonl'))
    targets=[]
    for f in routes:
        if f.name=='pages.jsonl': continue
        with f.open() as fh:
            for line in fh:
                if line.strip():
                    targets.append(json.loads(line)['id'])
                    break
        if len(targets)>=1: break
    target=targets[0]
    res={'project':str(proj),'nift':nift,'conditions':{'uptime_1':Path('/proc/uptime').read_text().split()[0],'loadavg_before':Path('/proc/loadavg').read_text().strip()},'target':target,'measurements':{},'settled':[]}
    res['measurements']['first_global_incremental']=run_capture([nift,'build'],proj)
    time.sleep(a.settle_seconds)
    for i in range(a.settled):
        r=run_capture([nift,'build'],proj); r['sample']=i+1; res['settled'].append(r); time.sleep(a.interval)
    # dirty pages: touch context files for 3 tracked records
    targets3=[]
    for f in routes:
        if f.name=='pages.jsonl': continue
        with f.open() as fh:
            for line in fh:
                if line.strip():
                    n=json.loads(line)['id']
                    if n not in targets3: targets3.append(n)
                    break
        if len(targets3)>=3: break
    touched=[]
    for n in targets3:
        p=proj/'generated/data/routes'/(n+'.json')
        if p.exists():
            os.utime(p,None); touched.append(n)
    res['dirty_targets']=touched
    res['measurements']['global_incremental_dirty_pages']=run_capture([nift,'build'],proj)
    # targeted rebuild after touching target context, then forced repeat (Nift targeted builds always rebuild specified targets)
    tp=proj/'generated/data/routes'/(target+'.json')
    if tp.exists(): os.utime(tp,None)
    res['measurements']['targeted_incremental_rebuild']=run_capture([nift,'build',target],proj)
    res['measurements']['targeted_forced_repeat']=run_capture([nift,'build',target],proj)
    # status
    res['measurements']['status_after']=run_capture([nift,'status'],proj)
    res['conditions']['loadavg_after']=Path('/proc/loadavg').read_text().strip()
    a.out.parent.mkdir(parents=True,exist_ok=True); a.out.write_text(json.dumps(res,indent=2)+'\n')
    print(json.dumps({'first':res['measurements']['first_global_incremental']['wall_s'],'first_rebuilt':res['measurements']['first_global_incremental']['rebuilt'],
                      'settled_walls':[x['wall_s'] for x in res['settled']],'settled_rebuilt':[x['rebuilt'] for x in res['settled']],
                      'dirty':res['measurements']['global_incremental_dirty_pages']['wall_s'],'dirty_rebuilt':res['measurements']['global_incremental_dirty_pages']['rebuilt'],
                      'targeted':res['measurements']['targeted_incremental_rebuild']['wall_s'],'targeted_forced':res['measurements']['targeted_forced_repeat']['wall_s']},indent=2))
if __name__=='__main__': main()
