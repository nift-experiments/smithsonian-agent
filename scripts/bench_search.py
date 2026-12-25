#!/usr/bin/env python3
"""Benchmark the isolated search service: cold/warm latency, payload, memory, throughput."""
from __future__ import annotations
import argparse, concurrent.futures, json, os, re, socket, subprocess, sys, time, urllib.parse, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODE = "agent"
PORT = 8099 if MODE == "faithful" else 8098
DB = ROOT / "generated" / "search.sqlite"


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
    with urllib.request.urlopen(url, timeout=30) as r:
        body = r.read()
    ms = (time.perf_counter() - t) * 1000.0
    return ms, len(body), json.loads(body)


def percentile(vals, p):
    if not vals:
        return 0.0
    s = sorted(vals)
    k = min(len(s) - 1, max(0, int(round((p / 100.0) * (len(s) - 1)))))
    return round(s[k], 3)


def build_queries():
    queries = []
    # deterministic sample of titles from routes/contexts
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
    for name in names[:24]:
        cp = ROOT / "generated" / "data" / "routes" / (name + ".json")
        if not cp.exists():
            continue
        ctx = json.loads(cp.read_text())
        title = str(ctx.get("t") or "")
        toks = [t for t in re.findall(r"[A-Za-z0-9\u00c0-\uffff]{3,}", title)][:2]
        if toks:
            queries.append({"q": " ".join(toks)})
    for q in ["smithsonian", "specimen", "portrait", "photograph", "pottery", "fossil", "bird", "mineral", "archival", "collection"]:
        queries.append({"q": q})
    # filter-only queries
    queries.append({"unit": "NMNHBOTANY"})
    queries.append({"type": "ead_component"})
    return queries


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "generated" / "bench-search.json"))
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--cold", action="store_true")
    a = ap.parse_args()
    t0 = time.perf_counter()
    if not DB.exists():
        raise SystemExit("search database missing; run build_search.py first")
    server = ROOT / "scripts" / "search_server.py"
    proc = subprocess.Popen([sys.executable, str(server), "--db", str(DB), "--port", str(a.port)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        if not wait_port(a.port):
            raise SystemExit("search server failed to start")
        time.sleep(0.5)
        base_rss = rss_mib(proc.pid)
        queries = build_queries()
        # warm-up
        for q in queries[:5]:
            query(a.port, q)
        warm_lat = []
        warm_bytes = []
        total_results = []
        for q in queries:
            ms, nbytes, data = query(a.port, q)
            warm_lat.append(ms)
            warm_bytes.append(nbytes)
            total_results.append(data.get("total", 0))
        cold_lat = []
        cold_supported = drop_caches() if a.cold else False
        if cold_supported:
            for q in queries:
                ms, nbytes, data = query(a.port, q)
                cold_lat.append(ms)
        rss_after = rss_mib(proc.pid)
        # concurrent throughput (warm)
        conc = []
        nreq = 160
        def one(i):
            q = queries[i % len(queries)]
            t = time.perf_counter()
            query(a.port, q)
            return time.perf_counter() - t
        t_c = time.perf_counter()
        with concurrent.futures.ThreadPoolExecutor(max_workers=16) as ex:
            conc = list(ex.map(one, range(nreq)))
        conc_wall = time.perf_counter() - t_c
        result = {
            "mode": MODE, "database": str(DB), "database_bytes": DB.stat().st_size,
            "database_gib": round(DB.stat().st_size / (1024 ** 3), 3),
            "queries": len(queries), "warm_ms": {"p50": percentile(warm_lat, 50), "p95": percentile(warm_lat, 95), "p99": percentile(warm_lat, 99), "mean": round(sum(warm_lat) / len(warm_lat), 3), "max": round(max(warm_lat), 3)},
            "cold_ms": {"p50": percentile(cold_lat, 50), "p95": percentile(cold_lat, 95), "p99": percentile(cold_lat, 99), "mean": round(sum(cold_lat) / len(cold_lat), 3), "max": round(max(cold_lat), 3)} if cold_lat else None,
            "cold_cache_supported": cold_supported,
            "response_bytes": {"mean": round(sum(warm_bytes) / len(warm_bytes), 1), "max": max(warm_bytes)},
            "result_totals_sample": total_results[:10],
            "server_rss_mib": {"idle": base_rss, "after_queries": rss_after},
            "concurrency": {"workers": 16, "requests": nreq, "wall_s": round(conc_wall, 3), "req_per_s": round(nreq / conc_wall, 2), "p50_ms": round(percentile([x * 1000 for x in conc], 50), 3), "p95_ms": round(percentile([x * 1000 for x in conc], 95), 3)},
            "seconds": round(time.perf_counter() - t0, 3),
        }
        Path(a.out).write_text(json.dumps(result, indent=2) + "\n")
        print(json.dumps(result, indent=2))
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()


if __name__ == "__main__":
    main()
