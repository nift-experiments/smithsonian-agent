#!/usr/bin/env python3
"""Build a sharded, unit-routable SQLite FTS5 search database."""
from __future__ import annotations
import argparse, gzip, json, os, shutil, sqlite3, time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODE = "agent"
SRC = ROOT / "generated" / "search"
DEFAULT_ROOT = ROOT / "generated" / "search-shards"
SEP = "\x1f"
FACET_KINDS = ["unit", "type", "ot"]
COLUMNS = ["id", "url", "unit", "type", "title", "sub", "ot", "sets", "places", "topics"]
TEXT_CAP = 1000


def pack(v) -> str:
    if isinstance(v, list):
        vals = [str(x) for x in v if str(x).strip()]
    elif v:
        vals = [str(v)]
    else:
        vals = []
    if not vals:
        return ""
    return SEP + SEP.join(vals) + SEP


def create_schema(conn: sqlite3.Connection) -> None:
    conn.executescript("""
    PRAGMA journal_mode=OFF;
    PRAGMA synchronous=OFF;
    PRAGMA temp_store=MEMORY;
    PRAGMA cache_size=-80000;
    PRAGMA page_size=4096;
    PRAGMA threads=2;
    CREATE TABLE records(
      rid INTEGER PRIMARY KEY,
      id TEXT NOT NULL UNIQUE,
      url TEXT NOT NULL,
      unit TEXT NOT NULL,
      type TEXT NOT NULL,
      title TEXT NOT NULL,
      sub TEXT NOT NULL,
      ot TEXT NOT NULL,
      sets TEXT NOT NULL,
      places TEXT NOT NULL,
      topics TEXT NOT NULL
    );
    CREATE VIRTUAL TABLE records_fts USING fts5(
      text, content='', contentless_delete=1,
      tokenize='unicode61 remove_diacritics 2'
    );
    CREATE TABLE facets(
      kind TEXT NOT NULL,
      value TEXT NOT NULL,
      count INTEGER NOT NULL,
      PRIMARY KEY(kind, value)
    ) WITHOUT ROWID;
    CREATE INDEX idx_records_type ON records(type);
    """)


def row_values(row: dict) -> dict:
    ot = row.get("ot") if isinstance(row.get("ot"), list) else []
    sets = row.get("sets") if isinstance(row.get("sets"), list) else []
    places = row.get("places") if isinstance(row.get("places"), list) else []
    topics = row.get("topics") if isinstance(row.get("topics"), list) else []
    fts_text = (str(row.get("t") or "") + " " + str(row.get("sub") or "") + " " + " ".join(ot) + " " + " ".join(sets) + " " + str(row.get("text") or ""))[:TEXT_CAP]
    return {
        "id": str(row.get("id") or ""), "url": str(row.get("url") or ""), "unit": str(row.get("u") or ""),
        "type": str(row.get("ty") or ""), "title": str(row.get("t") or ""), "sub": str(row.get("sub") or ""),
        "ot": pack(ot), "sets": pack(sets), "places": pack(places), "topics": pack(topics),
        "_fts": fts_text,
        "_facets": {"unit": [str(row.get("u") or "")], "type": [str(row.get("ty") or "")], "ot": list(ot)},
    }


def open_src(path: Path):
    if path.name.endswith(".gz"):
        return gzip.open(path, "rt", encoding="utf-8")
    return path.open(encoding="utf-8")


def unit_name(path: Path) -> str:
    n = path.name
    for suf in (".jsonl.gz", ".jsonl"):
        if n.endswith(suf):
            return n[:-len(suf)]
    return path.stem


def build_shard(src_file: str, shard_file: str, unit: str) -> dict:
    t0 = time.perf_counter()
    out = Path(shard_file)
    tmp = out.with_suffix(".sqlite.tmp")
    if tmp.exists():
        tmp.unlink()
    conn = sqlite3.connect(tmp)
    create_schema(conn)
    ins = "INSERT INTO records(rid," + ",".join(COLUMNS) + ") VALUES (" + ",".join("?" * (len(COLUMNS) + 1)) + ")"
    fts_ins = "INSERT INTO records_fts(rowid,text) VALUES (?,?)"
    facets = {k: Counter() for k in FACET_KINDS}
    units_seen = set()
    rid = 0
    rb, fb = [], []
    with open_src(Path(src_file)) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            vals = row_values(json.loads(line))
            if vals.get("unit"):
                units_seen.add(vals["unit"])
            rid += 1
            rb.append((rid, *[vals[k] for k in COLUMNS]))
            fb.append((rid, vals["_fts"]))
            for kind in FACET_KINDS:
                seen = set()
                for v in vals["_facets"][kind]:
                    v = str(v).strip()
                    if v and v not in seen:
                        seen.add(v)
                        facets[kind][v] += 1
            if len(rb) >= 4000:
                conn.executemany(ins, rb)
                conn.executemany(fts_ins, fb)
                rb.clear(); fb.clear()
    if rb:
        conn.executemany(ins, rb)
        conn.executemany(fts_ins, fb)
    conn.executemany("INSERT INTO facets(kind,value,count) VALUES (?,?,?)",
                     [(kind, value, cnt) for kind in FACET_KINDS for value, cnt in facets[kind].items()])
    conn.commit()
    conn.execute("INSERT INTO records_fts(records_fts) VALUES('optimize')")
    conn.commit()
    conn.close()
    os.replace(tmp, out)
    unit_code = next(iter(units_seen)) if len(units_seen) == 1 else (sorted(units_seen)[0] if units_seen else unit)
    return {"unit": unit_code, "source_unit": unit, "file": out.name, "records": rid, "bytes": out.stat().st_size,
            "seconds": round(time.perf_counter() - t0, 3)}


def build(src: Path, out_root: Path, workers: int = 6) -> dict:
    t0 = time.perf_counter()
    cand = list(src.glob("*.jsonl")) + list(src.glob("*.jsonl.gz"))
    by_unit: dict[str, Path] = {}
    for path in sorted(cand):
        key = unit_name(path)
        if key in by_unit:
            # prefer compressed source, otherwise later deterministic path
            if path.name.endswith(".gz") and not by_unit[key].name.endswith(".gz"):
                by_unit[key] = path
        else:
            by_unit[key] = path
    files = sorted(by_unit.values(), key=lambda p: unit_name(p))
    if not files:
        raise SystemExit(f"no search source files under {src}")
    tmp = out_root.with_name(out_root.name + ".tmp")
    if tmp.exists():
        shutil.rmtree(tmp)
    (tmp / "shards").mkdir(parents=True)
    jobs = []
    with ProcessPoolExecutor(max_workers=max(1, workers)) as ex:
        for path in files:
            unit = unit_name(path).upper()
            jobs.append(ex.submit(build_shard, str(path), str(tmp / "shards" / (unit + ".sqlite")), unit))
        shards = []
        for fut in as_completed(jobs):
            r = fut.result()
            shards.append(r)
            print(f"built {r['unit']}: {r['records']} rows in {r['seconds']}s", flush=True)
    shards.sort(key=lambda x: x["unit"])
    # global facets table from shard facet tables
    fconn = sqlite3.connect(tmp / "facets.sqlite")
    fconn.executescript("""
    PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; PRAGMA temp_store=MEMORY;
    CREATE TABLE facets(kind TEXT NOT NULL, value TEXT NOT NULL, count INTEGER NOT NULL, PRIMARY KEY(kind,value)) WITHOUT ROWID;
    CREATE INDEX idx_facets_kind_count ON facets(kind, count DESC);
    """)
    for sh in shards:
        sconn = sqlite3.connect(f"file:{tmp / 'shards' / sh['file']}?mode=ro", uri=True)
        cur = sconn.execute("SELECT kind,value,count FROM facets")
        while True:
            batch = cur.fetchmany(5000)
            if not batch:
                break
            fconn.executemany("INSERT INTO facets(kind,value,count) VALUES (?,?,?) ON CONFLICT(kind,value) DO UPDATE SET count=facets.count+excluded.count", batch)
        sconn.close()
    fconn.commit()
    facet_rows = fconn.execute("SELECT count(*) FROM facets").fetchone()[0]
    fconn.close()
    total_records = sum(s["records"] for s in shards)
    manifest = {
        "schema": "sharded unit FTS5: per-unit records + contentless records_fts + shard facets + central facets.sqlite",
        "mode": MODE, "source": str(src), "records": total_records, "units": {s["unit"]: {"shards": [s["file"]]} for s in shards},
        "shards": shards, "shard_count": len(shards), "bytes": sum(s["bytes"] for s in shards) + (tmp / "facets.sqlite").stat().st_size,
        "facets": facet_rows, "seconds": round(time.perf_counter() - t0, 3),
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    (tmp / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    if out_root.exists():
        shutil.rmtree(out_root)
    os.replace(tmp, out_root)
    report = {"database": str(out_root), "bytes": manifest["bytes"], "records": total_records,
              "units": len(shards), "shards": len(shards), "seconds": manifest["seconds"],
              "schema": manifest["schema"], "shard_seconds_max": max(s["seconds"] for s in shards),
              "shard_records_max": max(s["records"] for s in shards),
              "files": {s["unit"]: s["records"] for s in shards}}
    (ROOT / "generated" / "search-build-report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: v for k, v in report.items() if k != "files"}, indent=2))
    return report


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", type=Path, default=SRC)
    ap.add_argument("--output", type=Path, default=DEFAULT_ROOT)
    ap.add_argument("--workers", type=int, default=6)
    a = ap.parse_args()
    build(a.source, a.output, a.workers)


if __name__ == "__main__":
    main()
