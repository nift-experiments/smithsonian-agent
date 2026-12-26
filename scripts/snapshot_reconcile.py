#!/usr/bin/env python3
"""Build raw-snapshot indexes and reconcile adds/updates/deletes into incremental events."""
from __future__ import annotations
import argparse, hashlib, json, os, sqlite3, time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path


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


def index_file(args):
    path_s, rel = args
    path = Path(path_s)
    rows = []
    skipped = 0
    with path.open("rb") as f:
        while True:
            off = f.tell()
            line = f.readline()
            if not line:
                break
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line.decode("utf-8"))
            except Exception:
                skipped += 1
                continue
            rid = rid_of(r)
            if not rid:
                skipped += 1
                continue
            unit = rel.split("/", 1)[0].upper() if "/" in rel else ""
            rows.append((rid, unit, rec_hash(r), rel, off))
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
    with ProcessPoolExecutor(max_workers=max(1, workers)) as ex:
        futs = [ex.submit(index_file, x) for x in files]
        batch = []
        for fut in futs:
            rows, sk = fut.result()
            skipped += sk
            batch.extend(rows)
            if len(batch) >= 20000:
                conn.executemany("INSERT INTO records(rid,unit,hash,file,offset) VALUES (?,?,?,?,?) ON CONFLICT(rid) DO NOTHING", batch)
                batch.clear()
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
    old_count = oc.execute("SELECT count(*) FROM records").fetchone()[0]
    oc.execute("ATTACH DATABASE ? AS newdb", (str(new_db),))
    new_count = oc.execute("SELECT count(*) FROM newdb.records").fetchone()[0]
    events_out.parent.mkdir(parents=True, exist_ok=True)
    tmp = events_out.with_suffix(events_out.suffix + ".tmp")
    counts = {"add": 0, "update": 0, "delete": 0}
    total = 0
    with tmp.open("w", encoding="utf-8") as f:
        f.write("[")
        first = True
        cur = oc.execute("SELECT n.rid, n.unit, n.hash, n.file, n.offset, CASE WHEN o.rid IS NULL THEN 1 ELSE 0 END FROM newdb.records n LEFT JOIN main.records o ON o.rid = n.rid WHERE o.rid IS NULL OR o.hash != n.hash ORDER BY n.rid")
        for rid, unit, h, rel, off, is_add in cur:
            rec = load_event_record(new_raw, rel, off)
            op = "add" if is_add else "update"
            ev = {"op": op, "id": rid, "unit": unit, "record": rec}
            if not first:
                f.write(",")
            first = False
            f.write(json.dumps(ev, separators=(",", ":"), ensure_ascii=False))
            counts[op] += 1
            total += 1
        cur = oc.execute("SELECT o.rid, o.unit FROM main.records o LEFT JOIN newdb.records n ON n.rid = o.rid WHERE n.rid IS NULL ORDER BY o.rid")
        for rid, unit in cur:
            ev = {"op": "delete", "id": rid, "unit": unit}
            if not first:
                f.write(",")
            first = False
            f.write(json.dumps(ev, separators=(",", ":"), ensure_ascii=False))
            counts["delete"] += 1
            total += 1
        f.write("]\n")
    os.replace(tmp, events_out)
    oc.close()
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
