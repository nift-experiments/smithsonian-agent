#!/usr/bin/env python3
"""Isolated HTTP JSON search service over a sharded unit SQLite FTS5 index."""
from __future__ import annotations
import argparse, json, os, re, sqlite3, threading, time, urllib.parse
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
import queue
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB_ROOT = ROOT / "generated" / "search-shards"
SEP = "\x1f"
TOKEN_RE = re.compile(r"[\w\u00c0-\uffff]+", re.UNICODE)
FILTERS = {"unit": ("unit", "eq"), "type": ("type", "eq"), "ot": ("ot", "pack"), "coll": ("sets", "pack"), "place": ("places", "pack"), "topic": ("topics", "pack")}
SELECT_COLS = "r.rid, r.id, r.url, r.unit, r.type, r.title, r.sub, r.ot, r.sets, r.places, r.topics"
MODE = "agent"
SERVICE = "NiftSmithsonianAgentSearch/1.0"
FACET_KINDS = ("unit", "type", "ot")
FACET_LIMIT = 10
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
_ver_lock = threading.Lock()
_ver_cache = (0.0, (0,))
_facet_cache_lock = threading.Lock()
_central_facet_cache = {}
_shard_facet_cache = {}
_available_facet_kinds = set()
_meta_version = None
NO_CACHE = os.environ.get("SEARCH_NO_CACHE") == "1"
POOL_WORKERS = int(os.environ.get("SEARCH_POOL_WORKERS", "32"))
QUEUE_SIZE = int(os.environ.get("SEARCH_QUEUE_SIZE", "128"))
SHARD_CONNS = max(1, int(os.environ.get("SEARCH_SHARD_CONNS", "2")))
CACHE_KIB = int(os.environ.get("SEARCH_CACHE_KIB", "4000"))
VERSION_CACHE_S = float(os.environ.get("SEARCH_VERSION_CACHE_S", "0"))


class Shard:
    def __init__(self, idx: int, unit: str, path: Path):
        self.idx = idx
        self.unit = unit
        self.path = path
        self.pool = queue.LifoQueue()
        uri = f"file:{path}?mode=ro"
        for _ in range(SHARD_CONNS):
            c = sqlite3.connect(uri, uri=True, check_same_thread=False, timeout=20)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA query_only=ON")
            c.execute(f"PRAGMA cache_size=-{CACHE_KIB}")
            c.execute("PRAGMA mmap_size=0")
            self.pool.put(c)
    def acquire(self):
        return self.pool.get(timeout=60)
    def release(self, conn):
        self.pool.put(conn)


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
    _pool = ThreadPoolExecutor(max_workers=max(1, min(POOL_WORKERS, max(1, len(_shards)))), thread_name_prefix="shard")
    _facets_cache = (None, None)
    for sh in _shards:
        sh.records = int(next((x.get("records", 0) for x in _manifest["shards"] if x.get("unit") == sh.unit), 0))
    global _available_facet_kinds
    kinds = set()
    try:
        conn = sqlite3.connect(f"file:{root / 'facets.sqlite'}?mode=ro", uri=True, timeout=20)
        for kind in FILTERS:
            if conn.execute("SELECT 1 FROM facets WHERE kind=? LIMIT 1", (kind,)).fetchone():
                kinds.add(kind)
        conn.close()
    except Exception:
        pass
    _available_facet_kinds = kinds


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
    return {"id": row["id"], "url": row["url"], "unit": row["unit"], "unit_name": _unit_names.get(row["unit"], row["unit"]),
            "type": row["type"], "title": row["title"], "sub": row["sub"], "ot": cleaned(row["ot"]),
            "set": cleaned(row["sets"]), "places": cleaned(row["places"]), "topics": cleaned(row["topics"])}


def db_version() -> tuple:
    global _ver_cache
    if VERSION_CACHE_S > 0:
        now = time.monotonic()
        with _ver_lock:
            if now - _ver_cache[0] < VERSION_CACHE_S:
                return _ver_cache[1]
    try:
        parts = [os.stat(_root / "manifest.json").st_mtime_ns, os.stat(_root / "facets.sqlite").st_mtime_ns]
        for sh in _shards:
            st = os.stat(sh.path)
            parts.append(st.st_mtime_ns)
            parts.append(st.st_size)
        v = tuple(parts)
    except OSError:
        v = (0,)
    if VERSION_CACHE_S > 0:
        with _ver_lock:
            _ver_cache = (time.monotonic(), v)
    return v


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


def _ensure_meta_version(version: tuple) -> None:
    global _meta_version
    with _facet_cache_lock:
        if _meta_version == version:
            return
        _central_facet_cache.clear()
        _shard_facet_cache.clear()
        try:
            manifest = json.loads((_root / "manifest.json").read_text())
            counts = {str(x.get("unit")): int(x.get("records", 0)) for x in manifest.get("shards", [])}
            for sh in _shards:
                if sh.unit in counts:
                    sh.records = counts[sh.unit]
        except Exception:
            pass
        _meta_version = version


def _central_facet_count(kind: str, value: str):
    key = (kind, value)
    with _facet_cache_lock:
        if key in _central_facet_cache:
            return _central_facet_cache[key]
    try:
        conn = sqlite3.connect(f"file:{_root / 'facets.sqlite'}?mode=ro", uri=True, timeout=20)
        row = conn.execute("SELECT count FROM facets WHERE kind=? AND value=?", (kind, value)).fetchone()
        val = int(row[0]) if row else 0
        conn.close()
    except Exception:
        return None
    with _facet_cache_lock:
        if len(_central_facet_cache) > 2048:
            _central_facet_cache.clear()
        _central_facet_cache[key] = val
    return val


def _shard_facet_count(sh: "Shard", kind: str, value: str):
    if kind == "unit" and value == sh.unit:
        return sh.records
    key = (sh.idx, kind, value)
    with _facet_cache_lock:
        if key in _shard_facet_cache:
            return _shard_facet_cache[key]
    try:
        conn = sh.acquire()
        try:
            row = conn.execute("SELECT count FROM facets WHERE kind=? AND value=?", (kind, value)).fetchone()
            val = int(row[0]) if row else 0
        finally:
            sh.release(conn)
    except Exception:
        return None
    with _facet_cache_lock:
        if len(_shard_facet_cache) > 8192:
            _shard_facet_cache.clear()
        _shard_facet_cache[key] = val
    return val


def _plan_shard(sh: "Shard", active: list[dict]):
    remaining = []
    args = []
    for f in active:
        if f["facet"] in _available_facet_kinds:
            cnt = _shard_facet_count(sh, f["facet"], f["value"])
            if cnt is None:
                remaining.append(f["sql"]); args.append(f["arg"])
                continue
            if cnt <= 0:
                return None
            if cnt >= sh.records:
                continue
        remaining.append(f["sql"])
        args.append(f["arg"])
    where = (" AND ".join(remaining)) if remaining else ""
    return where, args


def query_shard(sh: "Shard", fts, where: str, args: list, limit: int, need_count: bool = True):
    conn = sh.acquire()
    try:
        if fts:
            if where:
                sqlids = f"SELECT records_fts.rowid AS rid, records_fts.rank AS score FROM records_fts CROSS JOIN records r ON r.rid = records_fts.rowid WHERE records_fts MATCH ? AND {where} ORDER BY records_fts.rank, records_fts.rowid LIMIT ?"
                sqlcnt = f"SELECT count(*) FROM records_fts CROSS JOIN records r ON r.rid = records_fts.rowid WHERE records_fts MATCH ? AND {where}"
            else:
                sqlids = "SELECT rowid AS rid, rank AS score FROM records_fts WHERE records_fts MATCH ? ORDER BY rank, rowid LIMIT ?"
                sqlcnt = "SELECT count(*) FROM records_fts WHERE records_fts MATCH ?"
            rows = conn.execute(sqlids, [fts, *args, limit]).fetchall()
            if not rows:
                return 0, []
            total = conn.execute(sqlcnt, [fts, *args]).fetchone()[0] if need_count else None
            return total, [(r["score"], sh.idx, r["rid"]) for r in rows]
        if where:
            rows = conn.execute(f"SELECT rid, 0 AS score FROM records r WHERE {where} ORDER BY r.rid LIMIT ?", [*args, limit]).fetchall()
        else:
            rows = conn.execute("SELECT rid, 0 AS score FROM records r ORDER BY r.rid LIMIT ?", [limit]).fetchall()
        if not rows:
            return 0, []
        if need_count:
            total = conn.execute(f"SELECT count(*) FROM records r WHERE {where}", args).fetchone()[0] if where else conn.execute("SELECT count(*) FROM records r").fetchone()[0]
        else:
            total = None
        return total, [(r["score"], sh.idx, r["rid"]) for r in rows]
    finally:
        sh.release(conn)


def fetch_rows(items: list[tuple[int, int]]) -> list[dict]:
    by_shard: dict[int, list[int]] = {}
    for idx, rid in items:
        by_shard.setdefault(idx, []).append(rid)
    found: dict[tuple[int, int], dict] = {}
    for idx, rids in by_shard.items():
        sh = _shards[idx]
        ph = ",".join("?" * len(rids))
        conn = sh.acquire()
        try:
            rows = conn.execute(f"SELECT {SELECT_COLS} FROM records r WHERE r.rid IN ({ph})", rids).fetchall()
        finally:
            sh.release(conn)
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
    active_filters = []
    for name, (col, kind) in FILTERS.items():
        val = (params.get(name) or "").strip()[:300]
        if not val:
            continue
        if kind == "eq":
            sql, arg = f"r.{col} = ?", val
        else:
            sql, arg = f"instr(r.{col}, ?) > 0", SEP + val + SEP
        active_filters.append({"name": name, "facet": name, "kind": kind, "value": val, "sql": sql, "arg": arg})
    if not q and not active_filters:
        return 400, {"ok": False, "error": "enter a query or filter"}
    fts = fts_query(q)
    offset = (page - 1) * per_page
    base_params = {"q": q}
    for f in active_filters:
        base_params[f["name"]] = f["value"]
    version = db_version()
    _ensure_meta_version(version)
    cache_key = (tuple(sorted(base_params.items())), page, per_page, version)
    cached = None if NO_CACHE else cache_get(cache_key, version)
    if cached is not None:
        return 200, cached
    base_shards = _unit_shards.get(base_params["unit"], []) if "unit" in base_params else _shards
    limit = offset + per_page
    single_facet_total = None
    if not fts and len(active_filters) == 1 and active_filters[0]["facet"] in _available_facet_kinds:
        single_facet_total = _central_facet_count(active_filters[0]["facet"], active_filters[0]["value"])
        if single_facet_total is not None and single_facet_total <= 0:
            base_shards = []
    jobs = []
    total = 0
    for sh in base_shards:
        plan = _plan_shard(sh, active_filters) if active_filters else ("", [])
        if plan is None:
            continue
        swhere, sargs = plan
        if single_facet_total is not None:
            need_count, known = False, None
        elif not fts and not swhere:
            need_count, known = False, sh.records
            total += known
        else:
            need_count, known = True, None
        jobs.append((sh, swhere, sargs, need_count, known))
    if single_facet_total is not None:
        total = single_facet_total
    if len(jobs) == 1:
        sh, swhere, sargs, need_count, known = jobs[0]
        raw = [(query_shard(sh, fts, swhere, sargs, limit, need_count), (sh, swhere, sargs, need_count, known))]
    elif jobs:
        futs = [(_pool.submit(query_shard, sh, fts, swhere, sargs, limit, need_count), (sh, swhere, sargs, need_count, known))
                for sh, swhere, sargs, need_count, known in jobs]
        raw = [(f.result(), job) for f, job in futs]
    else:
        raw = []
    hits = []
    for (sh_total, sh_hits), (sh, swhere, sargs, need_count, known) in raw:
        if single_facet_total is None:
            total += known if known is not None else (sh_total or 0)
        hits.extend(sh_hits)
    if fts:
        hits.sort(key=lambda x: (x[0], x[1], x[2]))
    else:
        hits.sort(key=lambda x: (x[1], x[2]))
    page_items = [(idx, rid) for _score, idx, rid in hits[offset:offset + per_page]]
    results = fetch_rows(page_items) if page_items else []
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
        try:
            status, obj = search(params)
        except Exception as e:
            status, obj = 500, {"ok": False, "error": str(e)}
        self.send_json(status, obj)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(DB_ROOT))
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8098)
    a = ap.parse_args()
    load_unit_names()
    load_index(Path(a.db).resolve())
    class SearchHTTPServer(ThreadingHTTPServer):
        request_queue_size = QUEUE_SIZE
        allow_reuse_address = True
    srv = SearchHTTPServer((a.host, a.port), Handler)
    srv.daemon_threads = True
    print(json.dumps({"ok": True, "host": a.host, "port": a.port, "db": str(_root), "shards": len(_shards)}), flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
