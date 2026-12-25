#!/usr/bin/env python3
"""Benchmark nginx static serving and mixed search traffic on campaign-owned infrastructure."""
from __future__ import annotations
import argparse, json, os, random, shutil, socket, subprocess, sys, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODE = "agent"
PORT = 8180 if MODE == "faithful" else 8181
SEARCH_PORT = 8099 if MODE == "faithful" else 8098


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


def build_loadgen() -> Path:
    src = ROOT / "scripts" / "loadgen"
    binp = ROOT / ".build" / "loadgen"
    if not binp.exists() or binp.stat().st_mtime < (src / "main.go").stat().st_mtime:
        binp.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["go", "build", "-buildvcs=false", "-o", str(binp), "."], cwd=src, check=True)
    return binp


def write_urls(project: Path, tmp: Path):
    routes = project / "generated" / "routes" / "units"
    recs = []
    pages = []
    for f in sorted(routes.glob("*.jsonl")):
        with f.open() as fh:
            if f.name == "pages.jsonl":
                for line in fh:
                    if line.strip():
                        pages.append(json.loads(line)["url"])
            else:
                for line in fh:
                    if line.strip():
                        recs.append(json.loads(line)["url"])
    if not recs:
        raise SystemExit("no record routes")
    rng = random.Random(20261225)
    sample1000 = rng.sample(recs, min(1000, len(recs)))
    sample10000 = rng.sample(recs, min(10000, len(recs)))
    mixed = []
    for i in range(1000):
        if i % 5 == 0 and pages:
            mixed.append(pages[i % len(pages)])
        else:
            mixed.append(sample1000[i % len(sample1000)])
    def wr(name, paths):
        p = tmp / name
        p.write_text("\n".join(paths) + "\n")
        return p
    return {
        "home": wr("home.txt", ["/"]),
        "record": wr("record.txt", [sample1000[0]]),
        "mixed1000": wr("mixed1000.txt", mixed),
        "large10000": wr("large10000.txt", sample10000),
        "mixed_search": wr("mixed_search.txt", mixed[:500] + ["/api/search?q=smithsonian", "/api/search?q=specimen", "/api/search?q=portrait"]),
    }


def nginx_config(tmp: Path, project: Path, gzip: bool) -> Path:
    conf = f"""
worker_processes auto;
pid {tmp}/nginx.pid;
error_log {tmp}/error.log warn;
events {{ worker_connections 4096; }}
http {{
  access_log off;
  client_body_temp_path {tmp}/body;
  proxy_temp_path {tmp}/proxy;
  fastcgi_temp_path {tmp}/fastcgi;
  uwsgi_temp_path {tmp}/uwsgi;
  scgi_temp_path {tmp}/scgi;
  sendfile on;
  tcp_nopush on;
  keepalive_timeout 30;
  gzip {'on' if gzip else 'off'};
  gzip_types text/html text/css application/json application/javascript text/plain;
  gzip_min_length 256;
  gzip_comp_level 5;
  server {{
    listen 127.0.0.1:{PORT};
    root {project}/public;
    index index.html;
    location /api/ {{
      proxy_pass http://127.0.0.1:{SEARCH_PORT}/api/;
      proxy_http_version 1.1;
      proxy_set_header Connection "";
    }}
    location / {{
      try_files $uri $uri.html $uri/ =404;
    }}
  }}
}}
"""
    p = tmp / "nginx.conf"
    p.write_text(conf)
    return p


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", default=str(ROOT))
    ap.add_argument("--out", default="")
    ap.add_argument("--duration", type=float, default=8.0)
    ap.add_argument("--concurrency", type=int, default=64)
    ap.add_argument("--cold", action="store_true")
    a = ap.parse_args()
    project = Path(a.project).resolve()
    out = Path(a.out) if a.out else project / "generated" / "bench-serving.json"
    if not shutil.which("nginx"):
        raise SystemExit("nginx not installed")
    loadgen = build_loadgen()
    tmp = Path(tempfile.mkdtemp(prefix="nift-serve-", dir="/data/tmp"))
    for d in ["body", "proxy", "fastcgi", "uwsgi", "scgi"]:
        (tmp / d).mkdir()
    urls = write_urls(project, tmp)
    search_proc = None
    nginx_proc = None
    results = {"mode": MODE, "port": PORT, "duration_s": a.duration, "concurrency": a.concurrency, "workloads": {}, "notes": []}
    try:
        # start search service
        search_proc = subprocess.Popen([sys.executable, str(project / "scripts" / "search_server.py"), "--db", str(project / "generated" / "search.sqlite"), "--port", str(SEARCH_PORT)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if not wait_port(SEARCH_PORT):
            results["notes"].append("search service did not start")
        conf = nginx_config(tmp, project, gzip=True)
        nginx_proc = subprocess.Popen(["nginx", "-c", str(conf), "-g", "daemon off;"], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        if not wait_port(PORT):
            err = ""
            try:
                err = nginx_proc.stderr.read() if nginx_proc.stderr else ""
            except Exception:
                pass
            raise SystemExit(f"nginx failed to start: {err}")
        time.sleep(0.5)
        nginx_rss_before = rss_mib(nginx_proc.pid)
        search_rss_before = rss_mib(search_proc.pid) if search_proc else 0

        def run_load(name, urlfile, gzip_mode="on"):
            outp = tmp / f"load-{name}.json"
            cmd = [str(loadgen), "-urls", str(urlfile), "-base", f"http://127.0.0.1:{PORT}", "-c", str(a.concurrency), "-d", f"{a.duration}s", "-out", str(outp)]
            subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
            res = json.loads(outp.read_text())
            res["gzip"] = gzip_mode
            results["workloads"][name] = res
            print(f"{name}: rps={res['rps']} p50={res['latency_ms']['p50']} p99={res['latency_ms']['p99']} p999={res['latency_ms']['p999']} errors={res['errors']}", flush=True)

        run_load("static_record_hot", urls["record"])
        run_load("static_home_hot", urls["home"])
        run_load("mixed_1000", urls["mixed1000"])
        run_load("large_working_set_10000", urls["large10000"])
        run_load("mixed_with_search_api", urls["mixed_search"])
        # gzip off comparison on mixed workload
        nginx_proc.terminate(); nginx_proc.wait(timeout=5)
        conf_off = nginx_config(tmp, project, gzip=False)
        nginx_proc = subprocess.Popen(["nginx", "-c", str(conf_off), "-g", "daemon off;"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        wait_port(PORT)
        time.sleep(0.3)
        run_load("mixed_1000_gzip_off", urls["mixed1000"], gzip_mode="off")
        nginx_rss_after = rss_mib(nginx_proc.pid)
        search_rss_after = rss_mib(search_proc.pid) if search_proc else 0
        results["server_memory_mib"] = {"nginx_before": nginx_rss_before, "nginx_after": nginx_rss_after, "search_before": search_rss_before, "search_after": search_rss_after}
        results["note"] = "All load generated against campaign-owned local nginx; never against the live Smithsonian website. Local throughput is not a production CDN claim."
    finally:
        for p in [nginx_proc, search_proc]:
            if p is not None:
                try:
                    p.terminate(); p.wait(timeout=5)
                except Exception:
                    try: p.kill()
                    except Exception: pass
        shutil.rmtree(tmp, ignore_errors=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, indent=2) + "\n")
    print(json.dumps({"out": str(out)}, indent=2))


if __name__ == "__main__":
    main()
