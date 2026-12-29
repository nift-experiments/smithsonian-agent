#!/usr/bin/env python3
"""Build raw-snapshot indexes and reconcile adds/updates/deletes into incremental events."""
from __future__ import annotations
import argparse, hashlib, json, os, re, sqlite3, time
from collections import deque
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

RID_PAT = re.compile(rb'"record_ID"\s*:\s*"([^"\\]*)"|"record_id"\s*:\s*"([^"\\]*)"')


def rid_of(r: dict) -> str:
    c = r.get("content") if isinstance(r.get("content"), dict) else {}
    dnr = c.get("descriptiveNonRepeating") if isinstance(c.get("descriptiveNonRepeating"), dict) else {}
    for v in (dnr.get("record_ID"), c.get("record_id"), c.get("id")):
        if isinstance(v, str) and v:
            return v
    u = r.get("url")
    if isinstance(u, str) and ":" in u:
        tail = u.rsplit(":", 1)[-1]
        if tail:
            return tail
    v = r.get("id")
    return v if isinstance(v, str) else ""


def rec_hash(r: dict) -> str:
    b = json.dumps(r, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.blake2b(b, digest_size=16).hexdigest()


def line_rid(line: bytes) -> str:
    m = RID_PAT.search(line)
    if m:
        val = m.group(1) if m.group(1) is not None else m.group(2)
        return val.decode("utf-8", "replace")
    try:
        r = json.loads(line.decode("utf-8"))
    except Exception:
        return ""
    return rid_of(r)


def index_file(args):
    path_s, rel = args
    path = Path(path_s)
    rows = []
    skipped = 0
    unit = rel.split("/", 1)[0].upper() if "/" in rel else ""
    with path.open("rb") as f:
        while True:
            off = f.tell()
            line = f.readline()
            if not line:
                break
            line = line.strip()
            if not line:
                continue
            rid = line_rid(line)
            if not rid:
                skipped += 1
                continue
            # Conservative raw-line hash: unchanged bytes hash identically;
            # reformatted but equivalent records are reported as updates.
            h = hashlib.blake2b(line, digest_size=16).hexdigest()
            rows.append((rid, unit, h, rel, off))
    return rows, skipped


def raw_files(raw_root: Path):
    out = []
    for p in sorted(raw_root.rglob("*")):
        if p.is_file() and p.suffix in (".txt", ".jsonl") and p.name != "index.txt":
            out.append((str(p), str(p.relative_to(raw_root))))
    return out


def build_index(raw_root: Path, out: Path, workers: int = 6) -> dict:
    t0 = time.perf_counter()
    files = raw_files(raw_root)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + ".tmp")
    if tmp.exists():
        tmp.unlink()
    conn = sqlite3.connect(tmp)
    conn.executescript("""
    PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; PRAGMA temp_store=MEMORY;
    CREATE TABLE records(rid TEXT PRIMARY KEY, unit TEXT NOT NULL, hash TEXT NOT NULL, file TEXT NOT NULL, offset INTEGER NOT NULL);
    """)
    skipped = 0
    batch = []
    with ProcessPoolExecutor(max_workers=max(1, workers)) as ex:
        it = iter(files)
        pending = deque()
        def submit_next():
            try:
                x = next(it)
            except StopIteration:
                return False
            pending.append(ex.submit(index_file, x))
            return True
        for _ in range(max(1, workers * 3)):
            if not submit_next():
                break
        while pending:
            fut = pending.popleft()
            rows, sk = fut.result()
            skipped += sk
            batch.extend(rows)
            if len(batch) >= 20000:
                conn.executemany("INSERT INTO records(rid,unit,hash,file,offset) VALUES (?,?,?,?,?) ON CONFLICT(rid) DO NOTHING", batch)
                batch.clear()
            submit_next()
        if batch:
            conn.executemany("INSERT INTO records(rid,unit,hash,file,offset) VALUES (?,?,?,?,?) ON CONFLICT(rid) DO NOTHING", batch)
    conn.commit()
    n = conn.execute("SELECT count(*) FROM records").fetchone()[0]
    conn.close()
    os.replace(tmp, out)
    return {"raw": str(raw_root), "index": str(out), "files": len(files), "records": n, "skipped": skipped,
            "bytes": out.stat().st_size, "seconds": round(time.perf_counter() - t0, 3)}


def load_event_record(raw_root: Path, rel: str, offset: int) -> dict:
    with (raw_root / rel).open("rb") as f:
        f.seek(offset)
        line = f.readline()
    return json.loads(line.decode("utf-8"))


def diff_index(old_db: Path, new_db: Path, new_raw: Path, events_out: Path) -> dict:
    t0 = time.perf_counter()
    oc = sqlite3.connect(f"file:{old_db}?mode=ro", uri=True)
    nc = sqlite3.connect(f"file:{new_db}?mode=ro", uri=True)
    oq = oc.execute("SELECT rid,unit,hash,file,offset FROM records ORDER BY rid")
    nq = nc.execute("SELECT rid,unit,hash,file,offset FROM records ORDER BY rid")
    events_out.parent.mkdir(parents=True, exist_ok=True)
    tmp = events_out.with_suffix(events_out.suffix + ".tmp")
    counts = {"add": 0, "update": 0, "delete": 0}
    total = 0
    old_count = 0
    new_count = 0
    def nxt(q):
        r = q.fetchone()
        return r
    def batches(q):
        while True:
            rows = q.fetchmany(20000)
            if not rows:
                return
            for r in rows:
                yield r
    oi = batches(oq)
    ni = batches(nq)
    try:
        o = next(oi)
    except StopIteration:
        o = None
    try:
        nb = next(ni)
    except StopIteration:
        nb = None
    with tmp.open("w", encoding="utf-8") as f:
        f.write("[")
        first = True
        def emit(ev):
            nonlocal first, total
            if not first:
                f.write(",")
            first = False
            f.write(json.dumps(ev, separators=(",", ":"), ensure_ascii=False))
            total += 1
        while o is not None or nb is not None:
            if o is None:
                rid, unit, h, rel, off = nb
                rec = load_event_record(new_raw, rel, off)
                emit({"op": "add", "id": rid, "unit": unit, "record": rec})
                counts["add"] += 1
                new_count += 1
                try:
                    nb = next(ni)
                except StopIteration:
                    nb = None
            elif nb is None:
                rid, unit, h, rel, off = o
                emit({"op": "delete", "id": rid, "unit": unit})
                counts["delete"] += 1
                old_count += 1
                try:
                    o = next(oi)
                except StopIteration:
                    o = None
            else:
                orid, ounit, oh, orel, ooff = o
                nrid, nunit, nh, nrel, noff = nb
                if orid < nrid:
                    emit({"op": "delete", "id": orid, "unit": ounit})
                    counts["delete"] += 1
                    old_count += 1
                    try:
                        o = next(oi)
                    except StopIteration:
                        o = None
                elif orid > nrid:
                    rec = load_event_record(new_raw, nrel, noff)
                    emit({"op": "add", "id": nrid, "unit": nunit, "record": rec})
                    counts["add"] += 1
                    new_count += 1
                    try:
                        nb = next(ni)
                    except StopIteration:
                        nb = None
                else:
                    old_count += 1
                    new_count += 1
                    if oh != nh:
                        rec = load_event_record(new_raw, nrel, noff)
                        ev = {"op": "update", "id": nrid, "unit": nunit, "old_unit": ounit, "record": rec}
                        emit(ev)
                        counts["update"] += 1
                    try:
                        o = next(oi)
                    except StopIteration:
                        o = None
                    try:
                        nb = next(ni)
                    except StopIteration:
                        nb = None
        f.write("]\n")
    os.replace(tmp, events_out)
    oc.close(); nc.close()
    return {"old_index": str(old_db), "new_index": str(new_db), "old_records": old_count, "new_records": new_count,
            "events": total, "counts": counts, "event_file": str(events_out),
            "event_bytes": events_out.stat().st_size, "seconds": round(time.perf_counter() - t0, 3)}

def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    bi = sub.add_parser("index")
    bi.add_argument("--raw", type=Path, required=True)
    bi.add_argument("--out", type=Path, required=True)
    bi.add_argument("--workers", type=int, default=6)
    df = sub.add_parser("diff")
    df.add_argument("--old", type=Path, required=True)
    df.add_argument("--new", type=Path, required=True)
    df.add_argument("--new-raw", type=Path, required=True)
    df.add_argument("--events-out", type=Path, required=True)
    df.add_argument("--report-out", type=Path)
    a = ap.parse_args()
    if a.cmd == "index":
        rep = build_index(a.raw, a.out, a.workers)
    else:
        rep = diff_index(a.old, a.new, a.new_raw, a.events_out)
        if a.report_out:
            a.report_out.write_text(json.dumps(rep, indent=2) + "\n")
    print(json.dumps(rep, indent=2))


if __name__ == "__main__":
    main()
