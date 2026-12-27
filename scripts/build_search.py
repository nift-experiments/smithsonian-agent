#!/usr/bin/env python3
"""Build a sharded, unit-routable SQLite FTS5 search database."""
from __future__ import annotations
import argparse, gzip, json, os, shutil, sqlite3, time, zlib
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


def build_unit(src_file: str, shard_dir: str, unit_slug: str, max_records: int = 0, known_count: int | None = None) -> list[dict]:
    t0 = time.perf_counter()
    src = Path(src_file)
    if known_count is None:
        n = 0
        with open_src(src) as f:
            for line in f:
                if line.strip():
                    n += 1
        known_count = n
    k = max(1, (int(known_count) + max(1, max_records) - 1) // max(1, max_records)) if max_records and max_records > 0 else 1
    conns, tmps, outs, ins_sql, fts_sql = [], [], [], [], []
    facets = []
    counts = [0] * k
    units_seen = set()
    rb = [[] for _ in range(k)]
    fb = [[] for _ in range(k)]
    ins_tpl = "INSERT INTO records(rid," + ",".join(COLUMNS) + ") VALUES (" + ",".join("?" * (len(COLUMNS) + 1)) + ")"
    for i in range(k):
        name = (unit_slug + ".sqlite") if k == 1 else (f"{unit_slug}-{i:03d}.sqlite")
        out = Path(shard_dir) / name
        tmp = out.with_suffix(".sqlite.tmp")
        if tmp.exists():
            tmp.unlink()
        conn = sqlite3.connect(tmp)
        create_schema(conn)
        conns.append(conn); tmps.append(tmp); outs.append(out)
        ins_sql.append(ins_tpl)
        fts_sql.append("INSERT INTO records_fts(rowid,text) VALUES (?,?)")
        facets.append({kind: Counter() for kind in FACET_KINDS})
    def flush(i: int):
        if rb[i]:
            conns[i].executemany(ins_sql[i], rb[i])
            conns[i].executemany(fts_sql[i], fb[i])
            rb[i].clear(); fb[i].clear()
    with open_src(src) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            vals = row_values(json.loads(line))
            if vals.get("unit"):
                units_seen.add(vals["unit"])
            idx = (zlib.crc32(str(vals["id"]).encode("utf-8")) & 0xffffffff) % k if k > 1 else 0
            counts[idx] += 1
            rid = counts[idx]
            rb[idx].append((rid, *[vals[c] for c in COLUMNS]))
            fb[idx].append((rid, vals["_fts"]))
            for kind in FACET_KINDS:
                seen = set()
                for v in vals["_facets"][kind]:
                    v = str(v).strip()
                    if v and v not in seen:
                        seen.add(v)
                        facets[idx][kind][v] += 1
            if len(rb[idx]) >= 2000:
                flush(idx)
    unit_code = next(iter(units_seen)) if len(units_seen) == 1 else (sorted(units_seen)[0] if units_seen else unit_slug)
    results = []
    for i in range(k):
        flush(i)
        conns[i].executemany("INSERT INTO facets(kind,value,count) VALUES (?,?,?)",
                             [(kind, value, cnt) for kind in FACET_KINDS for value, cnt in facets[i][kind].items()])
        conns[i].commit()
        conns[i].execute("INSERT INTO records_fts(records_fts) VALUES('optimize')")
        conns[i].commit()
        conns[i].close()
        os.replace(tmps[i], outs[i])
        results.append({"unit": unit_code, "source_unit": unit_slug, "file": outs[i].name, "records": counts[i],
                        "bytes": outs[i].stat().st_size, "seconds": round(time.perf_counter() - t0, 3),
                        "part": i, "parts": k})
    return results


def build(src: Path, out_root: Path, workers: int = 6, max_records: int = 0, counts_file: Path | None = None) -> dict:
    t0 = time.perf_counter()
    cand = list(src.glob("*.jsonl")) + list(src.glob("*.jsonl.gz"))
    by_unit: dict[str, Path] = {}
    for path in sorted(cand):
        key = unit_name(path)
        if key in by_unit:
            if path.name.endswith(".gz") and not by_unit[key].name.endswith(".gz"):
                by_unit[key] = path
        else:
            by_unit[key] = path
    files = sorted(by_unit.values(), key=lambda p: unit_name(p))
    if not files:
        raise SystemExit(f"no search source files under {src}")
    counts = {}
    if counts_file and counts_file.exists():
        try:
            counts = json.loads(counts_file.read_text())
        except Exception:
            counts = {}
    tmp = out_root.with_name(out_root.name + ".tmp")
    if tmp.exists():
        shutil.rmtree(tmp)
    (tmp / "shards").mkdir(parents=True)
    jobs = []
    with ProcessPoolExecutor(max_workers=max(1, workers)) as ex:
        for path in files:
            unit = unit_name(path).upper()
            known = counts.get(unit)
            if known is None:
                known = counts.get(unit.replace("-", "_"))
            if known is None:
                known = counts.get(unit.lower().replace("-", "_"))
            jobs.append(ex.submit(build_unit, str(path), str(tmp / "shards"), unit, max_records, known))
        shards = []
        for fut in as_completed(jobs):
            for r in fut.result():
                shards.append(r)
                print(f"built {r['unit']} part {r['part']+1}/{r['parts']}: {r['records']} rows in {r['seconds']}s", flush=True)
    shards.sort(key=lambda x: (x["unit"], x.get("part", 0)))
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
    units = {}
    for sh in shards:
        u = units.setdefault(sh["unit"], {"shards": [], "parts": sh.get("parts", 1), "assignment": "crc32(id)%parts"})
        u["shards"].append(sh["file"])
    manifest = {
        "schema": "adaptive sharded unit FTS5: per-unit or sub-sharded records + contentless records_fts + shard facets + central facets.sqlite",
        "mode": MODE, "source": str(src), "records": total_records, "units": units,
        "max_records": max_records, "shards": shards, "shard_count": len(shards),
        "bytes": sum(s["bytes"] for s in shards) + (tmp / "facets.sqlite").stat().st_size,
        "facets": facet_rows, "seconds": round(time.perf_counter() - t0, 3),
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    (tmp / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    if out_root.exists():
        shutil.rmtree(out_root)
    os.replace(tmp, out_root)
    by_unit_counts = {}
    for sh in shards:
        by_unit_counts[sh["unit"]] = by_unit_counts.get(sh["unit"], 0) + sh["records"]
    report = {"database": str(out_root), "bytes": manifest["bytes"], "records": total_records,
              "units": len(units), "shards": len(shards), "seconds": manifest["seconds"],
              "max_records": max_records, "schema": manifest["schema"],
              "shard_seconds_max": max(s["seconds"] for s in shards),
              "shard_records_max": max(s["records"] for s in shards),
              "files": by_unit_counts}
    (ROOT / "generated" / "search-build-report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: v for k, v in report.items() if k != "files"}, indent=2))
    return report


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", type=Path, default=SRC)
    ap.add_argument("--output", type=Path, default=DEFAULT_ROOT)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--max-records", type=int, default=0)
    ap.add_argument("--counts-file", type=Path, default=None)
    a = ap.parse_args()
    build(a.source, a.output, a.workers, a.max_records, a.counts_file)


if __name__ == "__main__":
    main()
