#!/usr/bin/env python3
"""Run incremental edit/no-op workloads for modified, hash and hybrid modes."""
from __future__ import annotations
import argparse, json, os, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODE = "agent"
NIFT = os.environ.get("NIFT_BIN", "/root/bin/nift")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", default=str(ROOT))
    ap.add_argument("--modes", default="modified,hash,hybrid")
    ap.add_argument("--counts", default="1,10,100,1000")
    ap.add_argument("--noop-samples", type=int, default=2)
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    project = Path(a.project).resolve()
    out = Path(a.out) if a.out else project / "generated" / "bench-modes.json"
    cfgp = project / ".nift" / "config.json"
    original = cfgp.read_text()
    results = {"mode": MODE, "project": str(project), "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "modes": {}}
    env = dict(os.environ)
    env["NIFT_BIN"] = NIFT
    try:
        for mode in [m.strip() for m in a.modes.split(",") if m.strip()]:
            cfg = json.loads(cfgp.read_text())
            cfg["config"]["incremental-mode"] = mode
            cfgp.write_text(json.dumps(cfg))
            # establish/synchronise incremental state for this mode
            empty = project / "generated" / "empty-events.json"
            empty.write_text("[]")
            init_rep = project / "generated" / f"mode-init-{mode}.json"
            t0 = time.perf_counter()
            p = subprocess.run([sys.executable, str(project / "scripts" / "incremental.py"), "--event", str(empty), "--skip-search", "--skip-sitemaps", "--report-out", str(init_rep)], cwd=project, text=True, capture_output=True, env=env)
            init_wall = round(time.perf_counter() - t0, 3)
            if p.returncode:
                sys.stderr.write(p.stdout[-1500:] + "\n" + p.stderr[-1500:] + "\n")
                raise SystemExit(f"mode init failed: {mode}")
            bench_out = project / "generated" / f"bench-incremental-{mode}.json"
            cmd = [sys.executable, str(project / "scripts" / "bench_incremental.py"), "--project", str(project), "--scenarios", "noop,edits", "--counts", a.counts, "--noop-samples", str(a.noop_samples), "--out", str(bench_out)]
            p = subprocess.run(cmd, cwd=project, text=True, capture_output=True, env=env)
            if p.returncode:
                sys.stderr.write(p.stdout[-1500:] + "\n" + p.stderr[-1500:] + "\n")
                raise SystemExit(f"bench_incremental failed: {mode}")
            results["modes"][mode] = {"mode_init_wall_s": init_wall, "mode_init": json.loads(init_rep.read_text()) if init_rep.exists() else {}, "bench": json.loads(bench_out.read_text())}
            print(f"mode {mode}: init={init_wall}s noop_median={results['modes'][mode]['bench'].get('scenarios', {}).get('noop', {}).get('median_s')}", flush=True)
    finally:
        cfgp.write_text(original)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, indent=2) + "\n")
    print(json.dumps({"out": str(out)}, indent=2))


if __name__ == "__main__":
    main()
