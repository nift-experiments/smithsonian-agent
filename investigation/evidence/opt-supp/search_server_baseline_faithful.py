#!/usr/bin/env python3
"""Isolated HTTP JSON search service over a sharded unit SQLite FTS5 index."""
from __future__ import annotations
import argparse, json, os, re, sqlite3, threading, time, urllib.parse
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB_ROOT = ROOT / "generated" / "search-shards"
SEP = "\x1f"
TOKEN_RE = re.compile(r"[\w\u00c0-\uffff]+", re.UNICODE)
FILTERS = {"unit": ("unit", "eq"), "type": ("type", "eq"), "ot": ("ot", "pack"), "coll": ("sets", "pack"), "place": ("places", "pack"), "topic": ("topics", "pack")}
SELECT_COLS = "r.rid, r.id, r.url, r.unit, r.type, r.title, r.ds, r.ot, r.sets, r.places, r.dates, r.names, r.sci, r.topics"
MODE = "faithful"
SERVICE = "NiftSmithsonianSearch/1.0"
FACET_KINDS = ("unit", "type", "ot", "coll", "place", "topic")
FACET_LIMIT = 12
_local = threading.local()
_root = DB_ROOT
_cache_lock = threading.Lock()
_cache: OrderedDict = OrderedDict()
_cache_version = None
_cache_max = 512
_facets_lock = threading.Lock()
_facets_cache = (None, None)
_manifest = {}
_shards = []
_unit_shards: dict[str, list] = {}
_pool = None
_unit_names: dict[str, str] = {}
NO_CACHE = os.environ.get("SEARCH_NO_CACHE") == "1"


class Shard:
    def __init__(self, idx: int, unit: str, path: Path):
        self.idx = idx
        self.unit = unit
        self.path = path
        self.lock = threading.Lock()
        uri = f"file:{path}?mode=ro"
        self.conn = sqlite3.connect(uri, uri=True, check_same_thread=False, timeout=20)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA query_only=ON")
        self.conn.execute("PRAGMA cache_size=-4000")
        self.conn.execute("PRAGMA mmap_size=0")


def load_unit_names() -> None:
    global _unit_names
    try:
        _unit_names = json.loads((ROOT / "generated" / "unit-names.json").read_text())
    except Exception:
        _unit_names = {}


def load_index(root: Path) -> None:
    global _root, _manifest, _shards, _unit_shards, _pool, _facets_cache
    _root = root
    _manifest = json.loads((root / "manifest.json").read_text())
    _shards = []
    _unit_shards = {}
    for idx, sh in enumerate(_manifest["shards"]):
        s = Shard(idx, sh["unit"], root / "shards" / sh["file"])
        _shards.append(s)
        _unit_shards.setdefault(sh["unit"], []).append(s)
    _pool = ThreadPoolExecutor(max_workers=min(8, max(1, len(_shards))), thread_name_prefix="shard")
    _facets_cache = (None, None)


def fts_query(q: str):
    tokens = TOKEN_RE.findall(q)[:8]
    parts = []
    for t in tokens:
        t = t.replace('"', '""')
        if t:
            parts.append(f'"{t}"*')
    return " AND ".join(parts) if parts else None


def cleaned(v: str) -> str:
    return " ".join(x for x in (v or "").split(SEP) if x)


def serialize(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"], "url": row["url"], "unit": row["unit"], "unit_name": _unit_names.get(row["unit"], row["unit"]),
        "type": row["type"], "title": row["title"], "ds": row["ds"],
        "ot": cleaned(row["ot"]), "set": cleaned(row["sets"]), "places": cleaned(row["places"]),
        "dates": row["dates"], "names": row["names"], "sci": row["sci"], "topics": cleaned(row["topics"]),
    }


def db_version() -> tuple:
    try:
        parts = [os.stat(_root / "manifest.json").st_mtime_ns, os.stat(_root / "facets.sqlite").st_mtime_ns]
        for sh in _shards:
            st = os.stat(sh.path)
            parts.append(st.st_mtime_ns)
            parts.append(st.st_size)
        return tuple(parts)
    except OSError:
        return (0,)


def cache_get(key, version):
    global _cache_version
    with _cache_lock:
        if version != _cache_version:
            _cache.clear()
            _cache_version = version
        val = _cache.get(key)
        if val is not None:
            _cache.move_to_end(key)
        return val


def cache_put(key, val) -> None:
    with _cache_lock:
        _cache[key] = val
        _cache.move_to_end(key)
        while len(_cache) > _cache_max:
            _cache.popitem(last=False)


def facet_rows(version) -> dict:
    global _facets_cache
    with _facets_lock:
        if _facets_cache[0] == version:
            return _facets_cache[1]
        conn = sqlite3.connect(f"file:{_root / 'facets.sqlite'}?mode=ro", uri=True, timeout=20)
        out = {}
        for kind in FACET_KINDS:
            rows = conn.execute("SELECT value, count FROM facets WHERE kind=? ORDER BY count DESC, value LIMIT ?", (kind, FACET_LIMIT)).fetchall()
            out[kind] = [{"value": r[0], "count": r[1]} for r in rows]
        conn.close()
        _facets_cache = (version, out)
        return out


def query_shard(sh: Shard, fts, where: str, args: list, limit: int):
    with sh.lock:
        conn = sh.conn
        if fts:
            if where:
                total = conn.execute(
                    f"SELECT count(*) FROM records_fts CROSS JOIN records r ON r.rid = records_fts.rowid WHERE records_fts MATCH ? AND {where}",
                    [fts, *args]).fetchone()[0]
                rows = conn.execute(
                    f"SELECT records_fts.rowid AS rid, records_fts.rank AS score FROM records_fts CROSS JOIN records r ON r.rid = records_fts.rowid WHERE records_fts MATCH ? AND {where} ORDER BY records_fts.rank, records_fts.rowid LIMIT ?",
                    [fts, *args, limit]).fetchall()
            else:
                total = conn.execute("SELECT count(*) FROM records_fts WHERE records_fts MATCH ?", [fts]).fetchone()[0]
                rows = conn.execute(
                    "SELECT rowid AS rid, rank AS score FROM records_fts WHERE records_fts MATCH ? ORDER BY rank, rowid LIMIT ?",
                    [fts, limit]).fetchall()
        else:
            total = conn.execute(f"SELECT count(*) FROM records r WHERE {where}", args).fetchone()[0]
            rows = conn.execute(
                f"SELECT rid, 0 AS score FROM records r WHERE {where} ORDER BY r.rid LIMIT ?",
                [*args, limit]).fetchall()
        return total, [(r["score"], sh.idx, r["rid"]) for r in rows]


def fetch_rows(items: list[tuple[int, int]]) -> list[dict]:
    by_shard: dict[int, list[int]] = {}
    for idx, rid in items:
        by_shard.setdefault(idx, []).append(rid)
    found: dict[tuple[int, int], dict] = {}
    for idx, rids in by_shard.items():
        sh = _shards[idx]
        ph = ",".join("?" * len(rids))
        with sh.lock:
            rows = sh.conn.execute(f"SELECT {SELECT_COLS} FROM records r WHERE r.rid IN ({ph})", rids).fetchall()
        for row in rows:
            found[(idx, row["rid"])] = serialize(row)
    return [found[(idx, rid)] for idx, rid in items if (idx, rid) in found]


def search(params: dict[str, str]) -> tuple[int, dict]:
    q = (params.get("q") or "").strip()[:200]
    try:
        page = max(1, min(int(params.get("page") or "1"), 500))
        per_page = max(1, min(int(params.get("per_page") or "20"), 100))
    except ValueError:
        return 400, {"ok": False, "error": "invalid page or per_page"}
    filters, args, active = [], [], []
    for name, (col, kind) in FILTERS.items():
        val = (params.get(name) or "").strip()[:300]
        if not val:
            continue
        active.append(name)
        if kind == "eq":
            filters.append(f"r.{col} = ?")
            args.append(val)
        else:
            filters.append(f"instr(r.{col}, ?) > 0")
            args.append(SEP + val + SEP)
    if not q and not active:
        return 400, {"ok": False, "error": "enter a query or filter"}
    fts = fts_query(q)
    offset = (page - 1) * per_page
    base_params = {"q": q}
    for name in active:
        base_params[name] = (params.get(name) or "").strip()
    version = db_version()
    cache_key = (tuple(sorted(base_params.items())), page, per_page, version)
    cached = None if NO_CACHE else cache_get(cache_key, version)
    if cached is not None:
        return 200, cached
    where = (" AND ".join(filters)) if filters else ""
    if "unit" in active:
        shards = _unit_shards.get(base_params["unit"], [])
    else:
        shards = _shards
    limit = offset + per_page
    if len(shards) == 1:
        results_list = [query_shard(shards[0], fts, where, args, limit)]
    elif shards:
        results_list = list(_pool.map(lambda sh: query_shard(sh, fts, where, args, limit), shards))
    else:
        results_list = []
    total = sum(r[0] for r in results_list)
    hits = []
    for _total, sh_hits in results_list:
        hits.extend(sh_hits)
    if fts:
        hits.sort(key=lambda x: (x[0], x[1], x[2]))
    else:
        hits.sort(key=lambda x: (x[1], x[2]))
    page_items = [(idx, rid) for _score, idx, rid in hits[offset:offset + per_page]]
    results = fetch_rows(page_items)
    payload = {"ok": True, "q": q, "total": total, "page": page, "per_page": per_page,
               "results": results, "facets": facet_rows(version)}
    if not NO_CACHE:
        cache_put(cache_key, payload)
    return 200, payload


class Handler(BaseHTTPRequestHandler):
    server_version = SERVICE

    def log_message(self, fmt, *args):
        if os.environ.get("SEARCH_ACCESS_LOG") == "1":
            super().log_message(fmt, *args)

    def send_json(self, status: int, obj: dict) -> None:
        body = json.dumps(obj, separators=(",", ":")).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/api/health":
            self.send_json(200, {"ok": True, "service": SERVICE.replace("/1.0", ""), "database": os.path.basename(str(_root)), "shards": len(_shards)})
            return
        if parsed.path != "/api/search":
            self.send_json(404, {"ok": False, "error": "not found"})
            return
        params = {k: v[-1] for k, v in urllib.parse.parse_qs(parsed.query, keep_blank_values=True).items()}
        status, obj = search(params)
        self.send_json(status, obj)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(DB_ROOT))
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8099)
    a = ap.parse_args()
    load_unit_names()
    load_index(Path(a.db).resolve())
    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    srv.daemon_threads = True
    print(json.dumps({"ok": True, "host": a.host, "port": a.port, "db": str(_root), "shards": len(_shards)}), flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
