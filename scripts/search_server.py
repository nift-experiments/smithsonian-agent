#!/usr/bin/env python3
"""Compact isolated HTTP JSON search service over the agent SQLite FTS5 index."""
from __future__ import annotations
import argparse, json, os, re, sqlite3, threading, time, urllib.parse
from collections import OrderedDict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "generated" / "search.sqlite"
SEP = "\x1f"
TOKEN_RE = re.compile(r"[\w\u00c0-\uffff]+", re.UNICODE)
FILTERS = {"unit": ("unit", "eq"), "type": ("type", "eq"), "ot": ("ot", "pack"), "coll": ("sets", "pack"), "place": ("places", "pack"), "topic": ("topics", "pack")}
SELECT_COLS = "r.rid, r.id, r.url, r.unit, r.type, r.title, r.sub, r.ot, r.sets, r.places, r.topics"
_local = threading.local()
_db_path = str(DB)
_cache_lock = threading.Lock()
_cache: OrderedDict = OrderedDict()
_cache_version = None
_cache_max = 256
_unit_names: dict[str, str] = {}


def load_unit_names() -> None:
    global _unit_names
    try:
        _unit_names = json.loads((ROOT / "generated" / "unit-names.json").read_text())
    except Exception:
        _unit_names = {}


def get_conn() -> sqlite3.Connection:
    conn = getattr(_local, "conn", None)
    if conn is None:
        conn = sqlite3.connect(f"file:{_db_path}?mode=ro", uri=True, check_same_thread=False, timeout=20)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only=ON")
        conn.execute("PRAGMA cache_size=-16000")
        _local.conn = conn
    return conn


def fts_query(q: str):
    tokens = TOKEN_RE.findall(q)[:8]
    parts = [f'"{t.replace(chr(34), chr(34)*2)}"*' for t in tokens if t]
    return " AND ".join(parts) if parts else None


def cleaned(v: str) -> str:
    return " ".join(x for x in (v or "").split(SEP) if x)


def serialize(row: sqlite3.Row) -> dict:
    return {"id": row["id"], "url": row["url"], "unit": row["unit"], "unit_name": _unit_names.get(row["unit"], row["unit"]),
            "type": row["type"], "title": row["title"], "sub": row["sub"], "ot": cleaned(row["ot"]),
            "set": cleaned(row["sets"]), "places": cleaned(row["places"]), "topics": cleaned(row["topics"])}


def db_version() -> tuple:
    try:
        st = os.stat(_db_path)
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return (0, 0)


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
    conn = get_conn()
    offset = (page - 1) * per_page
    base_params = {"q": q}
    for name in active:
        base_params[name] = (params.get(name) or "").strip()
    version = db_version()
    cache_key = (tuple(sorted(base_params.items())), page, per_page, version)
    cached = cache_get(cache_key, version)
    if cached is not None:
        return 200, cached
    where = (" AND ".join(filters)) if filters else ""
    if fts and not filters:
        total = conn.execute("SELECT count(*) FROM records_fts WHERE records_fts MATCH ?", [fts]).fetchone()[0]
        ids = [r[0] for r in conn.execute("SELECT rowid FROM records_fts WHERE records_fts MATCH ? ORDER BY rank LIMIT ? OFFSET ?", [fts, per_page, offset]).fetchall()]
        if ids:
            ph = ",".join("?" * len(ids))
            rows = {r["rid"]: r for r in conn.execute(f"SELECT {SELECT_COLS} FROM records r WHERE r.rid IN ({ph})", ids).fetchall()}
            results = [serialize(rows[i]) for i in ids if i in rows]
        else:
            results = []
    elif fts:
        total = conn.execute(f"SELECT count(*) FROM records_fts f CROSS JOIN records r ON r.rid = f.rowid WHERE f.records_fts MATCH ? AND {where}", [fts, *args]).fetchone()[0]
        rows = conn.execute(f"SELECT {SELECT_COLS} FROM records_fts f CROSS JOIN records r ON r.rid = f.rowid WHERE f.records_fts MATCH ? AND {where} ORDER BY f.rank, r.rid LIMIT ? OFFSET ?", [fts, *args, per_page, offset]).fetchall()
        results = [serialize(r) for r in rows]
    else:
        total = conn.execute(f"SELECT count(*) FROM records r WHERE {where}", args).fetchone()[0]
        rows = conn.execute(f"SELECT {SELECT_COLS} FROM records r WHERE {where} ORDER BY r.rid LIMIT ? OFFSET ?", [*args, per_page, offset]).fetchall()
        results = [serialize(r) for r in rows]
    facets = {}
    for kind in ("unit", "type", "ot"):
        rows = conn.execute("SELECT value, count FROM facets WHERE kind=? ORDER BY count DESC, value LIMIT 10", (kind,)).fetchall()
        facets[kind] = [{"value": r[0], "count": r[1]} for r in rows]
    payload = {"ok": True, "q": q, "total": total, "page": page, "per_page": per_page, "results": results, "facets": facets}
    cache_put(cache_key, payload)
    return 200, payload


class Handler(BaseHTTPRequestHandler):
    server_version = "NiftSmithsonianAgentSearch/1.0"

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
            self.send_json(200, {"ok": True, "service": "smithsonian-agent-search"})
            return
        if parsed.path != "/api/search":
            self.send_json(404, {"ok": False, "error": "not found"})
            return
        params = {k: v[-1] for k, v in urllib.parse.parse_qs(parsed.query, keep_blank_values=True).items()}
        status, obj = search(params)
        self.send_json(status, obj)


def main() -> None:
    global _db_path
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(DB))
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8098)
    a = ap.parse_args()
    _db_path = str(Path(a.db).resolve())
    load_unit_names()
    srv = ThreadingHTTPServer((a.host, a.port), Handler)
    srv.daemon_threads = True
    print(json.dumps({"ok": True, "host": a.host, "port": a.port, "db": _db_path}), flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
