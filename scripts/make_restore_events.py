#!/usr/bin/env python3
"""Create inverse incremental events for a snapshot scenario using the baseline index."""
import argparse, json, sqlite3
from pathlib import Path


def canonical_unit(rec: dict, fallback: str = "") -> str:
    c = rec.get("content") if isinstance(rec.get("content"), dict) else {}
    return str(rec.get("unitCode") or c.get("unit_code") or fallback or "").upper()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--events', required=True)
    ap.add_argument('--base-db', required=True)
    ap.add_argument('--base-raw', required=True)
    ap.add_argument('--out', required=True)
    a = ap.parse_args()
    events = json.loads(Path(a.events).read_text())
    if isinstance(events, dict): events = [events]
    conn = sqlite3.connect(f'file:{a.base_db}?mode=ro', uri=True)
    raw = Path(a.base_raw)
    out = []
    for e in events:
        op = e['op']; rid = e['id']; unit = e.get('unit')
        if op == 'add':
            cur_unit = canonical_unit(e.get('record') or {}, unit)
            out.append({'op': 'delete', 'id': rid, 'unit': cur_unit})
            continue
        row = conn.execute('SELECT unit, file, offset FROM records WHERE rid=?', (rid,)).fetchone()
        if not row:
            # fall back to event record if present
            if op == 'update' and e.get('record'):
                rec = e['record']
                out.append({'op': 'update', 'id': rid, 'unit': canonical_unit(rec, unit), 'old_unit': canonical_unit(e.get('record') or {}, unit), 'record': rec})
            continue
        u, rel, off = row
        with (raw / rel).open('rb') as f:
            f.seek(off); line = f.readline()
        rec = json.loads(line.decode('utf-8'))
        desired_unit = canonical_unit(rec, u)
        if op == 'update':
            cur_unit = canonical_unit(e.get('record') or {}, e.get('unit') or unit or desired_unit)
            out.append({'op': 'update', 'id': rid, 'unit': desired_unit, 'old_unit': cur_unit, 'record': rec})
        else:
            out.append({'op': 'add', 'id': rid, 'unit': desired_unit, 'record': rec})
    conn.close()
    Path(a.out).write_text(json.dumps(out, separators=(',', ':')))
    print(json.dumps({'events': len(events), 'restore_events': len(out)}))


if __name__ == '__main__':
    main()
