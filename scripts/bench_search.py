#!/usr/bin/env python3
"""Benchmark the isolated search service: cold/warm uncached latency, payload, memory, throughput."""
from __future__ import annotations
import argparse, concurrent.futures, json, os, re, socket, subprocess, sys, time, urllib.parse, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODE = "agent"
PORT = 8099 if MODE == "faithful" else 8098
DB = ROOT / "generated" / "search-shards"


def wait_port(port, timeout=20):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                return True
        except OSError:
            time.sleep(0.1)
    return False


def rss_mib(pid: int) -> float:
    try:
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                return round(int(line.split()[1]) / 1024.0, 3)
    except Exception:
        pass
    return 0.0


def drop_caches():
    try:
        subprocess.run(["sync"], check=False)
        with open("/proc/sys/vm/drop_caches", "w") as f:
            f.write("3\n")
        return True
    except Exception:
        return False


def query(port, params):
    url = f"http://127.0.0.1:{port}/api/search?" + urllib.parse.urlencode(params)
    t = time.perf_counter()
    try:
        with urllib.request.urlopen(url, timeout=120) as r:
            body = r.read()
    except Exception as e:
        ms = (time.perf_counter() - t) * 1000.0
        return ms, 0, {"error": str(e), "_timeout": True}
    ms = (time.perf_counter() - t) * 1000.0
    return ms, len(body), json.loads(body)


def start_server(project, port):
    p = subprocess.Popen([sys.executable, str(project / "scripts" / "search_server.py"), "--db", str(project / "generated" / "search-shards"), "--port", str(port)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if not wait_port(port, 30):
        raise SystemExit("search server failed to start")
    time.sleep(0.3)
    return p


def stop_server(p):
    if p is None:
        return
    p.terminate()
    try: p.wait(timeout=5)
    except Exception:
        try: p.kill()
        except Exception: pass


def percentile(vals, p):
    if not vals: return 0.0
    s = sorted(vals); k = min(len(s) - 1, max(0, int(round((p / 100.0) * (len(s) - 1)))))
    return round(s[k], 3)


def stats(vals):
    return {"n": len(vals), "p50": percentile(vals, 50), "p95": percentile(vals, 95), "p99": percentile(vals, 99), "mean": round(sum(vals) / len(vals), 3) if vals else 0, "max": round(max(vals), 3) if vals else 0}


def build_queries():
    queries = []
    routes = sorted((ROOT / "generated" / "routes" / "units").glob("*.jsonl"))
    names = []
    for f in routes:
        if f.name == "pages.jsonl":
            continue
        with f.open() as fh:
            for i, line in enumerate(fh):
                if i >= 4:
                    break
                names.append(json.loads(line)["id"])
        if len(names) >= 40:
            break
    for name in names[:16]:
        cp = ROOT / "generated" / "data" / "routes" / (name + ".json")
        if not cp.exists():
            continue
        ctx = json.loads(cp.read_text())
        title = str(ctx.get("t") or "")
        toks = [t for t in re.findall(r"[A-Za-z0-9\u00c0-\uffff]{3,}", title)][:2]
        if toks:
            queries.append({"q": " ".join(toks), "kind": "title"})
    for q in ["smithsonian", "specimen", "portrait", "photograph"]:
        queries.append({"q": q, "kind": "broad"})
    queries.append({"unit": "NMNHBOTANY", "kind": "filter"})
    queries.append({"type": "ead_component", "kind": "filter"})
    return queries


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", default=str(ROOT))
    ap.add_argument("--out", default=str(ROOT / "generated" / "bench-search.json"))
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--cold", action="store_true")
    a = ap.parse_args()
    project = Path(a.project).resolve()
    out = Path(a.out)
    t0 = time.perf_counter()
    shard_root = project / "generated" / "search-shards"
    if not (shard_root / "manifest.json").exists():
        raise SystemExit("search database missing; run build_search.py first")
    queries = build_queries()
    # warm OS cache and then restart to clear server response cache for uncached warm measurement
    p = start_server(project, a.port)
    for q in queries:
        query(a.port, {k: v for k, v in q.items() if k != "kind"})
    stop_server(p)
    p = start_server(project, a.port)
    base_rss = rss_mib(p.pid)
    warm_lat, warm_bytes, total_results, warm_kinds = [], [], [], {}
    for q in queries:
        params = {k: v for k, v in q.items() if k != "kind"}
        ms, nb, data = query(a.port, params)
        warm_lat.append(ms); warm_bytes.append(max(1, nb)); total_results.append(data.get("total", 0))
        warm_kinds.setdefault(q["kind"], []).append(ms)
    rss_after_warm = rss_mib(p.pid)
    stop_server(p)
    cold_lat, cold_kinds = [], {}
    cold_supported = drop_caches() if a.cold else False
    cold_rss = 0.0
    if cold_supported:
        p = start_server(project, a.port)
        for q in queries:
            params = {k: v for k, v in q.items() if k != "kind"}
            ms, nb, data = query(a.port, params)
            cold_lat.append(ms)
            cold_kinds.setdefault(q["kind"], []).append(ms)
        cold_rss = rss_mib(p.pid)
        stop_server(p)
    # concurrency throughput on fresh server (response cache warms during run)
    p = start_server(project, a.port)
    nreq = 160
    def one(i):
        q = queries[i % len(queries)]
        params = {k: v for k, v in q.items() if k != "kind"}
        t = time.perf_counter(); query(a.port, params); return time.perf_counter() - t
    t_c = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as ex:
        conc = list(ex.map(one, range(nreq)))
    conc_wall = time.perf_counter() - t_c
    rss_after = rss_mib(p.pid)
    stop_server(p)
    result = {
        "mode": MODE, "database": str(project / "generated" / "search-shards"),
        "database_bytes": json.loads((shard_root / "manifest.json").read_text()).get("bytes", 0),
        "database_gib": round(json.loads((shard_root / "manifest.json").read_text()).get("bytes", 0) / (1024 ** 3), 3),
        "architecture": "sharded",
        "queries": len(queries), "query_kinds": {k: len(v) for k, v in warm_kinds.items()},
        "warm_ms": stats(warm_lat), "warm_by_kind": {k: stats(v) for k, v in warm_kinds.items()},
        "cold_ms": stats(cold_lat) if cold_lat else None,
        "cold_by_kind": {k: stats(v) for k, v in cold_kinds.items()} if cold_kinds else None,
        "cold_cache_supported": cold_supported,
        "response_bytes": {"mean": round(sum(warm_bytes) / len(warm_bytes), 1), "max": max(warm_bytes)},
        "result_totals_sample": total_results[:10],
        "server_rss_mib": {"idle": base_rss, "after_warm_queries": rss_after_warm, "cold_queries": cold_rss, "after_concurrency": rss_after},
        "concurrency": {"workers": 16, "requests": nreq, "wall_s": round(conc_wall, 3), "req_per_s": round(nreq / conc_wall, 2), "p50_ms": round(percentile([x * 1000 for x in conc], 50), 3), "p95_ms": round(percentile([x * 1000 for x in conc], 95), 3)},
        "seconds": round(time.perf_counter() - t0, 3),
        "note": "warm/cold measurements use a fresh server process so the in-process response cache does not mask filesystem/index latency; broad and filter queries are reported separately.",
    }
    out.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
