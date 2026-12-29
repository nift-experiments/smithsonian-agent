#!/usr/bin/env python3
"""Apply prepared change lines to a sharded unit search database."""
from __future__ import annotations
import argparse, json, os, sqlite3, time, zlib
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB_ROOT = ROOT / "generated" / "search-shards"
CHANGES = ROOT / "generated" / "changes.jsonl"
SEP = "\x1f"
FACET_KINDS = ["unit", "type", "ot", "coll", "place", "topic"]
FAITHFUL_COLS = ["id", "url", "unit", "type", "title", "ds", "ot", "sets", "places", "dates", "names", "sci", "topics"]
AGENT_COLS = ["id", "url", "unit", "type", "title", "sub", "ot", "sets", "places", "topics"]
INS_COLS = FAITHFUL_COLS
TEXT_CAP = 900


def record_columns(conn: sqlite3.Connection) -> list[str]:
    names = [r[1] for r in conn.execute("PRAGMA table_info(records)").fetchall()]
    if "sub" in names:
        return list(AGENT_COLS)
    return list(FAITHFUL_COLS)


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


def values(row: dict, cols: list[str] | None = None) -> dict:
    if not row:
        return {}
    cols = cols or FAITHFUL_COLS
    agent = "sub" in cols
    ot_vals = row.get("otu") if isinstance(row.get("otu"), list) else None
    set_vals = row.get("setu") if isinstance(row.get("setu"), list) else None
    place_vals = row.get("placeu") if isinstance(row.get("placeu"), list) else None
    topic_vals = row.get("topicu") if isinstance(row.get("topicu"), list) else None
    if ot_vals is None: ot_vals = row.get("ot") or []
    if set_vals is None: set_vals = row.get("sets") or []
    if place_vals is None: place_vals = row.get("places") or []
    if topic_vals is None: topic_vals = row.get("topics") or []
    if agent:
        key_bits = [str(row.get("t") or ""), str(row.get("sub") or ""), " ".join(str(x) for x in ot_vals), " ".join(str(x) for x in set_vals), str(row.get("text") or "")]
        fts_text = " ".join(key_bits)[:1000]
        out = {"id": str(row.get("id") or ""), "url": str(row.get("url") or ""), "unit": str(row.get("u") or ""),
               "type": str(row.get("ty") or ""), "title": str(row.get("t") or ""), "sub": str(row.get("sub") or ""),
               "ot": pack(ot_vals), "sets": pack(set_vals), "places": pack(place_vals), "topics": pack(topic_vals),
               "_fts": fts_text}
    else:
        key_bits = [str(row.get("t") or ""), str(row.get("names") or ""), str(row.get("places") or ""),
                    str(row.get("dates") or ""), str(row.get("sci") or ""), " ".join(str(x) for x in topic_vals),
                    str(row.get("ds") or ""), " ".join(str(x) for x in ot_vals),
                    " ".join(str(x) for x in set_vals)]
        fts_text = (" ".join(key_bits) + " " + str(row.get("text") or ""))[:TEXT_CAP]
        out = {"id": str(row.get("id") or ""), "url": str(row.get("url") or ""), "unit": str(row.get("u") or ""),
               "type": str(row.get("ty") or ""), "title": str(row.get("t") or ""), "ds": str(row.get("ds") or ""),
               "ot": pack(ot_vals), "sets": pack(set_vals), "places": pack(place_vals),
               "dates": str(row.get("dates") or ""), "names": str(row.get("names") or ""), "sci": str(row.get("sci") or ""),
               "topics": pack(topic_vals), "_fts": fts_text}
    out["_facets"] = {"unit": [str(row.get("u") or "")], "type": [str(row.get("ty") or "")],
                      "ot": list(ot_vals), "coll": list(set_vals) if not agent else [],
                      "place": list(place_vals) if not agent else [], "topic": list(topic_vals) if not agent else []}
    return out


def unpack_packed(s) -> list:
    if not s:
        return []
    return [x for x in str(s).split(SEP) if x]


def stored_values(conn: sqlite3.Connection, ident: str) -> dict:
    cols = record_columns(conn)
    row = conn.execute("SELECT " + ",".join(cols) + " FROM records WHERE id=?", (ident,)).fetchone()
    if not row:
        return {}
    d = dict(zip(cols, row))
    ot = unpack_packed(d.get("ot")); sets = unpack_packed(d.get("sets")); places = unpack_packed(d.get("places")); topics = unpack_packed(d.get("topics"))
    if "sub" in cols:
        out = {"id": d["id"], "url": d["url"], "u": d["unit"], "ty": d["type"], "t": d["title"], "sub": d["sub"],
               "ot": ot, "sets": sets, "places": places, "topics": topics, "text": ""}
        facets = {"unit": [str(out.get("u") or "")], "type": [str(out.get("ty") or "")],
                  "ot": list(ot), "coll": [], "place": [], "topic": []}
    else:
        out = {"id": d["id"], "url": d["url"], "u": d["unit"], "ty": d["type"], "t": d["title"], "ds": d.get("ds", ""),
               "ot": ot, "sets": sets, "places": places, "dates": d.get("dates", ""), "names": d.get("names", ""),
               "sci": d.get("sci", ""), "topics": topics, "text": ""}
        facets = {"unit": [str(out.get("u") or "")], "type": [str(out.get("ty") or "")],
                  "ot": list(ot), "coll": list(sets), "place": list(places), "topic": list(topics)}
    out["_facets"] = facets
    return out


def shard_map(root: Path) -> dict[str, list[Path]]:
    manifest = json.loads((root / "manifest.json").read_text())
    out = {}
    for unit, info in manifest.get("units", {}).items():
        if info.get("shards"):
            out[unit] = [root / "shards" / f for f in info["shards"]]
    return out


def shard_for(paths: list[Path], ident: str) -> Path:
    if len(paths) == 1:
        return paths[0]
    return paths[(zlib.crc32(str(ident).encode("utf-8")) & 0xffffffff) % len(paths)]


def apply_facets(conn: sqlite3.Connection, deltas: dict[str, Counter]) -> None:
    for kind, counter in deltas.items():
        for value, delta in counter.items():
            if not delta:
                continue
            cur = conn.execute("SELECT count FROM facets WHERE kind=? AND value=?", (kind, value)).fetchone()
            newcount = (cur[0] if cur else 0) + delta
            if newcount > 0:
                conn.execute("INSERT INTO facets(kind,value,count) VALUES (?,?,?) ON CONFLICT(kind,value) DO UPDATE SET count=excluded.count", (kind, value, newcount))
            else:
                conn.execute("DELETE FROM facets WHERE kind=? AND value=?", (kind, value))


def apply_change(conn: sqlite3.Connection, next_rid: list[int], ch: dict, deltas: dict[str, Counter]) -> str:
    op = ch.get("op")
    cols = record_columns(conn)
    old = values(ch.get("old"), cols)
    new = values(ch.get("new"), cols)
    old_id = str((old or {}).get("id") or ch.get("id") or "")
    new_id = str((new or {}).get("id") or old_id)
    stored_old = stored_values(conn, old_id) if old_id else {}
    stored_new = stored_old if new_id == old_id else (stored_values(conn, new_id) if new_id else {})

    def adjust(rec: dict, sign: int) -> None:
        if not rec:
            return
        for kind in FACET_KINDS:
            vals = (rec.get("_facets") or {}).get(kind) or []
            for value in set(str(x).strip() for x in vals if str(x).strip()):
                deltas[kind][value] += sign

    # Adjust facets from the rows actually present in this shard, not from the
    # event payload: a delete/update whose old row is absent must not undercount.
    adjust(stored_old, -1)
    if new_id != old_id:
        adjust(stored_new, -1)

    rid = None
    if stored_old:
        row = conn.execute("SELECT rid FROM records WHERE id=?", (stored_old["id"],)).fetchone()
        if row:
            rid = row[0]
            conn.execute("DELETE FROM records_fts WHERE rowid=?", (rid,))
            if not new or new.get("id") != stored_old["id"]:
                conn.execute("DELETE FROM records WHERE rid=?", (rid,))
                if new:
                    rid = None
    if new:
        adjust(new, 1)
        rowvals = [new.get(k, "") for k in cols]
        existing = conn.execute("SELECT rid FROM records WHERE id=?", (new["id"],)).fetchone()
        if existing:
            rid = existing[0]
            conn.execute("DELETE FROM records_fts WHERE rowid=?", (rid,))
            conn.execute("UPDATE records SET " + ",".join(f"{k}=?" for k in cols[1:]) + " WHERE rid=?", (*rowvals[1:], rid))
        elif rid is not None:
            conn.execute("INSERT INTO records(rid," + ",".join(cols) + ") VALUES (" + ",".join("?" * (len(cols) + 1)) + ")", (rid, *rowvals))
        else:
            next_rid[0] += 1
            rid = next_rid[0]
            conn.execute("INSERT INTO records(rid," + ",".join(cols) + ") VALUES (" + ",".join("?" * (len(cols) + 1)) + ")", (rid, *rowvals))
        conn.execute("INSERT INTO records_fts(rowid,text) VALUES (?,?)", (rid, new["_fts"]))
    return op or "unknown"

def apply(changes_path: Path, db_path: Path, report_path: Path | None = None) -> dict:
    t0 = time.perf_counter()
    if not changes_path.exists():
        raise SystemExit("changes file missing")
    root = Path(db_path)
    smap = shard_map(root)
    lines = [ln for ln in changes_path.read_bytes().split(b"\n") if ln.strip()]
    ops_by_shard: dict[Path, list[dict]] = defaultdict(list)
    unknown_units = set()
    for ln in lines:
        ch = json.loads(ln.decode("utf-8"))
        old = ch.get("old") or {}
        new = ch.get("new") or {}
        ou = str(old.get("u") or ch.get("unit") or "").upper()
        nu = str(new.get("u") or ch.get("unit") or "").upper()
        oid = str(old.get("id") or ch.get("id") or "")
        nid = str(new.get("id") or ch.get("id") or "")
        if old and ou not in smap: unknown_units.add(ou)
        if new and nu not in smap: unknown_units.add(nu)
        if not old and not new and ch.get("unit") and nu not in smap: unknown_units.add(nu)
        if old and ou in smap:
            opath = shard_for(smap[ou], oid)
            if new and nu in smap:
                npath = shard_for(smap[nu], nid)
                if opath == npath:
                    ops_by_shard[opath].append(ch)
                else:
                    ops_by_shard[opath].append({"op": ch.get("op"), "old": old})
                    ops_by_shard[npath].append({"op": ch.get("op"), "new": new})
            else:
                ops_by_shard[opath].append(ch)
        elif new and nu in smap:
            ops_by_shard[shard_for(smap[nu], nid)].append(ch)
        elif ch.get("unit") and nu in smap:
            ops_by_shard[shard_for(smap[nu], nid)].append(ch)
    if unknown_units:
        raise SystemExit(f"unknown search units in changes: {sorted(unknown_units)[:10]}")
    applied = Counter()
    global_deltas: dict[str, Counter] = {kind: Counter() for kind in FACET_KINDS}
    shard_times = {}
    shard_counts = {}
    touched = 0
    for path in sorted(ops_by_shard, key=lambda p: str(p)):
        rel = str(path.relative_to(root / "shards"))
        st = time.perf_counter()
        conn = sqlite3.connect(path, timeout=60)
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA cache_size=-32000")
        local_deltas: dict[str, Counter] = {kind: Counter() for kind in FACET_KINDS}
        next_rid = [conn.execute("SELECT COALESCE(MAX(rid),0) FROM records").fetchone()[0]]
        with conn:
            for ch in ops_by_shard[path]:
                applied[apply_change(conn, next_rid, ch, local_deltas)] += 1
            apply_facets(conn, local_deltas)
            shard_counts[rel] = conn.execute("SELECT count(*) FROM records").fetchone()[0]
        conn.close()
        touched += 1
        shard_times[rel] = round(time.perf_counter() - st, 4)
        for kind in FACET_KINDS:
            for value, delta in local_deltas[kind].items():
                if delta:
                    global_deltas[kind][value] += delta
    fconn = sqlite3.connect(root / "facets.sqlite", timeout=60)
    fconn.execute("PRAGMA synchronous=NORMAL")
    with fconn:
        fconn.execute("CREATE TABLE IF NOT EXISTS facets(kind TEXT NOT NULL, value TEXT NOT NULL, count INTEGER NOT NULL, PRIMARY KEY(kind,value)) WITHOUT ROWID")
        fconn.execute("CREATE INDEX IF NOT EXISTS idx_facets_kind_count ON facets(kind, count DESC)")
        apply_facets(fconn, global_deltas)
    fconn.close()
    manifest_path = root / "manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text())
        total_records = 0
        total_bytes = 0
        for sh in manifest.get("shards", []):
            if sh.get("file") in shard_counts:
                sh["records"] = shard_counts[sh["file"]]
            sp = root / "shards" / sh["file"]
            if sp.exists():
                sh["bytes"] = sp.stat().st_size
            total_records += int(sh.get("records", 0))
            total_bytes += int(sh.get("bytes", 0))
        manifest["records"] = total_records
        fpath = root / "facets.sqlite"
        if fpath.exists():
            total_bytes += fpath.stat().st_size
        manifest["bytes"] = total_bytes
        manifest["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        tmpm = manifest_path.with_suffix(".json.tmp")
        tmpm.write_text(json.dumps(manifest, indent=2) + "\n")
        os.replace(tmpm, manifest_path)
    except Exception:
        pass
    result = {"ok": True, "changes": dict(applied), "seconds": round(time.perf_counter() - t0, 3),
              "database": str(root), "architecture": "sharded", "shards_touched": touched,
              "shard_seconds_max": max(shard_times.values()) if shard_times else 0,
              "shard_seconds": shard_times,
              "applied_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    rp = report_path or (ROOT / "generated" / "search-incremental-report.json")
    rp.parent.mkdir(parents=True, exist_ok=True)
    rp.write_text(json.dumps(result, indent=2) + "\n")
    return result
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--changes", type=Path, default=CHANGES)
    ap.add_argument("--db", type=Path, default=DB_ROOT)
    a = ap.parse_args()
    print(json.dumps(apply(a.changes, a.db), indent=2))


if __name__ == "__main__":
    main()
