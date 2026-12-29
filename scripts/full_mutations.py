#!/usr/bin/env python3
"""Full-corpus batch add/delete, verification, overlay and compaction harness."""
from __future__ import annotations
import argparse, copy, glob, hashlib, json, os, re, shutil, struct, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def fnv32a(s: str) -> int:
    h = 2166136261
    for b in s.encode('utf-8'):
        h ^= b
        h = (h * 16777619) & 0xffffffff
    return h


def slugify(s: str) -> str:
    s = re.sub(r'[^a-z0-9]+', '-', str(s).lower()).strip('-')
    return s or 'item'


def rid_of(rec: dict) -> str:
    c = rec.get('content') or {}
    dnr = c.get('descriptiveNonRepeating') if isinstance(c, dict) else {}
    if isinstance(dnr, dict):
        for k in ('record_ID', 'record_id'):
            v = dnr.get(k)
            if isinstance(v, str) and v:
                return v
    if isinstance(c, dict):
        for k in ('record_id', 'id'):
            v = c.get(k)
            if isinstance(v, str) and v:
                return v
    return ''


def unit_of(rec: dict) -> str:
    return str(rec.get('unitCode') or rec.get('unit_code') or '').upper()


def type_of(rec: dict) -> str:
    return str(rec.get('type') or '')


def name_for(mode: str, rid: str, unit: str) -> str:
    if mode == 'faithful':
        return f'object/{slugify(unit)}/{rid}'
    return f"r/{fnv32a(rid) & 0xff:02x}/{rid}"


def load_duplicate_skip(project: Path) -> set[str]:
    p = Path(project) / "generated" / "duplicate-skip.json"
    if not p.exists():
        return set()
    try:
        return set(json.loads(p.read_text()).keys())
    except Exception:
        return set()


def iter_raw_records(raw_root: str, limit: int, units: list[str] | None = None, types: set[str] | None = None, filter_fn=None, skip: set[str] | None = None):
    """Round-robin across unit directories, skipping non-canonical duplicate occurrences."""
    root = Path(raw_root)
    unit_dirs = sorted(p for p in root.iterdir() if p.is_dir())
    if units:
        us = {u.lower() for u in units}
        unit_dirs = [p for p in unit_dirs if p.name.lower() in us]
    per_unit = {p.name: sorted(f for f in p.glob('*.txt') if f.name != 'index.txt') for p in unit_dirs}
    idx = {u: 0 for u in per_unit}
    skip = skip or set()
    handles = {}
    meta = {}
    seen = set()
    out = []
    try:
        while len(out) < limit:
            progressed = False
            for u in sorted(per_unit):
                files = per_unit[u]
                unit = u.upper()
                while u in handles and handles[u] is not None:
                    line = handles[u].readline()
                    if line:
                        progressed = True
                        if u in meta:
                            meta[u][1] += 1
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            rec = json.loads(line)
                        except Exception:
                            continue
                        if types and type_of(rec) not in types:
                            continue
                        rid = rid_of(rec)
                        if not rid or not unit or rid in seen:
                            continue
                        if skip and u in meta:
                            key = f"{rid}\x00{unit}\x00{meta[u][0]}\x00{meta[u][1]}"
                            if key in skip:
                                continue
                        if filter_fn is not None and not filter_fn(rec, rid, unit):
                            continue
                        seen.add(rid)
                        out.append((rec, rid, unit))
                        break
                    else:
                        handles[u].close(); handles.pop(u, None); meta.pop(u, None)
                if u not in handles:
                    while idx[u] < len(files):
                        f = files[idx[u]]; idx[u] += 1
                        try:
                            handles[u] = open(f, encoding='utf-8', errors='replace'); meta[u] = [f.name, 0]; break
                        except Exception:
                            continue
                if len(out) >= limit:
                    break
            if not progressed and not handles:
                break
        return out
    finally:
        for fh in handles.values():
            try:
                fh.close()
            except Exception:
                pass


def make_added(rec: dict, rid: str, marker: str) -> dict:
    r = copy.deepcopy(rec)
    c = r.setdefault('content', {})
    dnr = c.setdefault('descriptiveNonRepeating', {})
    if isinstance(dnr, dict):
        dnr['record_ID'] = rid
        dnr['title'] = {'label': 'Title', 'content': f'Benchmark added record {rid} {marker}'}
    c['title'] = f'Benchmark added record {rid} {marker}'
    r['title'] = f'Benchmark added record {rid} {marker}'
    if 'url' in r:
        r['url'] = f"edanmdm:{rid}"
    ft = c.get('freetext')
    if isinstance(ft, dict):
        ft['benchmarkAdd'] = [{'label': 'Benchmark', 'content': marker}]
    return r


def make_marked(rec: dict, marker: str) -> dict:
    r = copy.deepcopy(rec)
    c = r.setdefault('content', {})
    ft = c.setdefault('freetext', {})
    ft['benchmarkNote'] = [{'label': 'Benchmark note', 'content': marker}]
    r['title'] = str(r.get('title') or 'Record') + ' ' + marker
    dnr = c.get('descriptiveNonRepeating')
    if isinstance(dnr, dict):
        t = dnr.get('title')
        if isinstance(t, dict):
            t['content'] = str(t.get('content') or '') + ' ' + marker
    c['title'] = str(c.get('title') or '') + ' ' + marker
    return r


def overlay_status(project: Path) -> dict:
    p = project / '.nift' / 'public' / 'tracked-overlay.bin'
    out = {'overlay_exists': p.exists(), 'tracked_json_bytes': (project / '.nift' / 'tracked.json').stat().st_size}
    if p.exists():
        b = p.read_bytes()
        out['overlay_bytes'] = len(b)
        if len(b) >= 144:
            magic = b[:16]
            version = struct.unpack_from('<I', b, 16)[0]
            base_count, final_count, op_count = struct.unpack_from('<III', b, 40)
            payload_size = struct.unpack_from('<Q', b, 128)[0]
            out.update({'overlay_magic': magic.decode('latin1', 'replace'), 'overlay_version': version,
                        'base_count': base_count, 'final_count': final_count, 'op_count': op_count,
                        'payload_size': payload_size})
    return out


def run_cmd(cmd, cwd, env=None, timeout=7200):
    e = dict(os.environ)
    if env:
        e.update(env)
    t = time.perf_counter()
    p = subprocess.run(cmd, cwd=cwd, text=True, capture_output=True, env=e, timeout=timeout)
    return {'cmd': cmd, 'rc': p.returncode, 'wall_s': round(time.perf_counter() - t, 3),
            'stdout_tail': p.stdout[-1500:], 'stderr_tail': p.stderr[-1500:]}


def incremental(project: Path, events: list, tag: str, nift: str, skip_search=False, skip_sitemaps=False):
    outdir = project / 'generated' / 'bench-events'
    outdir.mkdir(parents=True, exist_ok=True)
    evp = outdir / f'{tag}.json'
    evp.write_text(json.dumps(events, separators=(',', ':')))
    rep = project / 'generated' / f'bench-inc-{tag}.json'
    cmd = [sys.executable, str(project / 'scripts' / 'incremental.py'), '--event', str(evp), '--report-out', str(rep)]
    if skip_search: cmd.append('--skip-search')
    if skip_sitemaps: cmd.append('--skip-sitemaps')
    env = {'NIFT_BIN': nift}
    r = run_cmd(cmd, project, env)
    r['event_file_bytes'] = evp.stat().st_size
    r['report'] = json.loads(rep.read_text()) if rep.exists() else None
    return r


def verify_targets(project: Path, mode: str, ids: list[tuple[str, str]], expect_present: bool, marker: str | None = None):
    bad = []
    marked = 0
    for rid, unit in ids:
        name = name_for(mode, rid, unit)
        html = project / 'public' / (name + '.html')
        exists = html.exists()
        if expect_present != exists:
            bad.append(('output', name, exists))
        if expect_present and marker and exists:
            try:
                if marker in html.read_text(errors='replace'):
                    marked += 1
            except Exception:
                pass
        ctx = project / 'generated' / 'data' / 'routes' / (name + '.json')
        if expect_present != ctx.exists():
            bad.append(('context', name, ctx.exists()))
    return {'checked': len(ids), 'bad': bad[:20], 'bad_count': len(bad), 'marker_found': marked}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--project', required=True)
    ap.add_argument('--raw', default='/data/raw/metadata/edan')
    ap.add_argument('--mode', choices=['faithful', 'agent'], required=True)
    ap.add_argument('--nift', default='/root/bin/nift-v4.24.0')
    ap.add_argument('--out', required=True)
    ap.add_argument('--count', type=int, required=True)
    ap.add_argument('--op', choices=['add', 'delete-added', 'delete-base', 'restore-base', 'status', 'compact', 'noop', 'verify-ids'], required=True)
    ap.add_argument('--state', default='')
    ap.add_argument('--skip-search', action='store_true')
    ap.add_argument('--skip-sitemaps', action='store_true')
    ap.add_argument('--compaction-env', action='store_true')
    a = ap.parse_args()
    project = Path(a.project).resolve()
    out = Path(a.out)
    state_path = Path(a.state) if a.state else out.with_suffix('.state.json')
    state = json.loads(state_path.read_text()) if state_path.exists() else {'op': a.op, 'ids': [], 'records': []}
    result = {'project': str(project), 'mode': a.mode, 'op': a.op, 'count': a.count,
              'generated': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
              'overlay_before': overlay_status(project)}
    if a.op == 'status':
        result['done'] = True
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, indent=2) + '\n')
        print(json.dumps(result, indent=2)); return
    if a.op == 'noop':
        # measured via measure_run externally; here just run and record
        r = run_cmd([a.nift, 'build'], project, {'NIFT_VM_TEMPLATES': 'fallback'})
        result['build'] = r
        result['overlay_after'] = overlay_status(project)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, indent=2) + '\n')
        print(json.dumps({k: result[k] for k in ('op', 'build', 'overlay_before', 'overlay_after')}, indent=2)); return
    if a.op == 'compact':
        # run explicit maintenance compaction using a temporary tracked page add+remove
        tag = f"compact-{int(time.time())}"
        temp_name = f"bench-compact/{tag}"
        env = {'NIFT_TRACKING_OVERLAY_MAX_OPS': '0', 'NIFT_TRACKING_OVERLAY_MAX_BYTES': '0'}
        m1 = project / 'generated' / f'{tag}-add.jsonl'
        m2 = project / 'generated' / f'{tag}-remove.jsonl'
        tpl = 'templates/record_edanmdm.html' if a.mode == 'faithful' else 'templates/record.html'
        m1.write_text(json.dumps({'op': 'add', 'name': temp_name, 'title': '', 'template': tpl}) + '\n')
        m2.write_text(json.dumps({'op': 'remove', 'name': temp_name}) + '\n')
        # use measure_run for exact memory/time
        def measured_track(man, label):
            mp = project / 'generated' / f'{label}.json'
            cmd = [sys.executable, '/data/scripts/measure_run.py', '--cwd', str(project), '--out', str(mp),
                   '--env', 'NIFT_TRACKING_OVERLAY_MAX_OPS=0', '--env', 'NIFT_TRACKING_OVERLAY_MAX_BYTES=0',
                   '--', a.nift, 'track', '--batch', str(man)]
            r = run_cmd(cmd, project, env, timeout=7200)
            r['measure'] = json.loads(mp.read_text()) if mp.exists() else None
            return r
        result['compact_add'] = measured_track(m1, f'{tag}-add')
        result['overlay_after_add'] = overlay_status(project)
        result['compact_remove'] = measured_track(m2, f'{tag}-remove')
        result['overlay_after_remove'] = overlay_status(project)
        try: m1.unlink(); m2.unlink()
        except OSError: pass
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(result, indent=2) + '\n')
        print(json.dumps({'op': 'compact', 'add_wall': result['compact_add']['measure'].get('wall_s') if result['compact_add']['measure'] else None,
                          'remove_wall': result['compact_remove']['measure'].get('wall_s') if result['compact_remove']['measure'] else None,
                          'overlay_before': result['overlay_before'], 'overlay_after_add': result['overlay_after_add'],
                          'overlay_after_remove': result['overlay_after_remove']}, indent=2)); return

    if a.op == 'add':
        def is_published(rec, rid, unit):
            nm = name_for(a.mode, rid, unit)
            return (project / 'generated' / 'data' / 'routes' / (nm + '.json')).exists()
        picked = iter_raw_records(a.raw, a.count, filter_fn=is_published, skip=load_duplicate_skip(project))
        if len(picked) < a.count:
            raise SystemExit(f'only found {len(picked)} raw records')
        events = []
        ids = []
        marker = f'BULKADD-{a.count}-{int(time.time())}'
        for i, (rec, rid, unit) in enumerate(picked):
            new_rid = f'benchadd.{a.mode}.{a.count}.{int(time.time())}.{i}'
            newrec = make_added(rec, new_rid, marker)
            events.append({'op': 'add', 'id': new_rid, 'unit': unit, 'record': newrec})
            ids.append([new_rid, unit])
        result['marker'] = marker
        r = incremental(project, events, f'add-{a.count}', a.nift, a.skip_search, a.skip_sitemaps)
        result['incremental'] = r
        result['verify'] = verify_targets(project, a.mode, [tuple(x) for x in ids], True, marker)
        state = {'op': 'added', 'ids': ids, 'marker': marker}
        state_path.parent.mkdir(parents=True, exist_ok=True); state_path.write_text(json.dumps(state) + '\n')
    elif a.op == 'delete-added':
        ids = [tuple(x) for x in state.get('ids') or []]
        if not ids:
            raise SystemExit('no added state ids')
        events = [{'op': 'delete', 'id': rid, 'unit': unit} for rid, unit in ids]
        result['incremental'] = incremental(project, events, f'deladded-{len(ids)}', a.nift, a.skip_search, a.skip_sitemaps)
        result['verify'] = verify_targets(project, a.mode, ids, False)
    elif a.op == 'delete-base':
        picked = iter_raw_records(a.raw, a.count, skip=load_duplicate_skip(project))
        ids = []
        events = []
        saved = []
        marker = ''
        present = []
        for rec, rid, unit in picked:
            name = name_for(a.mode, rid, unit)
            if not (project / 'generated' / 'data' / 'routes' / (name + '.json')).exists():
                continue
            ids.append([rid, unit]); events.append({'op': 'delete', 'id': rid, 'unit': unit})
            saved.append(rec)
            if len(ids) >= a.count: break
        result['saved_records'] = len(saved)
        # record output hashes before
        hashes = {}
        for rid, unit in ids:
            nm = name_for(a.mode, rid, unit)
            hp = project / 'public' / (nm + '.html')
            hashes[rid] = hashlib.sha256(hp.read_bytes()).hexdigest() if hp.exists() else None
        r = incremental(project, events, f'delbase-{len(ids)}', a.nift, a.skip_search, a.skip_sitemaps)
        result['incremental'] = r
        result['verify'] = verify_targets(project, a.mode, [tuple(x) for x in ids], False)
        state = {'op': 'deleted-base', 'ids': ids, 'records': saved, 'hashes': hashes}
        state_path.parent.mkdir(parents=True, exist_ok=True); state_path.write_text(json.dumps(state) + '\n')
    elif a.op == 'restore-base':
        ids = [tuple(x) for x in state.get('ids') or []]
        records = state.get('records') or []
        hashes = state.get('hashes') or {}
        if len(ids) != len(records):
            raise SystemExit('state mismatch')
        events = [{'op': 'add', 'id': rid, 'unit': unit, 'record': rec} for (rid, unit), rec in zip(ids, records)]
        result['incremental'] = incremental(project, events, f'restorebase-{len(ids)}', a.nift, a.skip_search, a.skip_sitemaps)
        result['verify'] = verify_targets(project, a.mode, ids, True)
        restored = 0
        for rid, unit in ids:
            nm = name_for(a.mode, rid, unit)
            hp = project / 'public' / (nm + '.html')
            if hp.exists() and hashlib.sha256(hp.read_bytes()).hexdigest() == hashes.get(rid):
                restored += 1
        result['hashes_restored'] = restored
        result['hash_total'] = len(ids)
    result['overlay_after'] = overlay_status(project)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps({k: result.get(k) for k in ('op', 'count', 'verify', 'hashes_restored', 'hash_total', 'overlay_before', 'overlay_after')}, indent=2))


if __name__ == '__main__':
    main()
