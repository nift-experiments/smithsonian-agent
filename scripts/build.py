#!/usr/bin/env python3
"""Orchestrate prepare -> Nift build -> search index -> sitemaps with stage measurement."""
from __future__ import annotations
import argparse, json, os, re, subprocess, sys, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NIFT = os.environ.get("NIFT_BIN", "nift")
MODE = "agent"


def parse_time_file(path: str) -> dict:
    out = {}
    try:
        text = Path(path).read_text()
    except Exception:
        return out
    m = re.search(r"Maximum resident set size \(kbytes\):\s*(\d+)", text)
    if m:
        out["max_rss_mib"] = round(int(m.group(1)) / 1024.0, 3)
    m = re.search(r"Elapsed \(wall clock\) time \(h:mm:ss or m:ss\):\s*([^\n]+)", text)
    if m:
        out["time_elapsed"] = m.group(1).strip()
    return out


def run(cmd: list[str], stage: str) -> dict:
    t = time.perf_counter()
    fd, tf = tempfile.mkstemp(prefix="nift-time-", suffix=".txt")
    os.close(fd)
    use_time = Path("/usr/bin/time").exists()
    full = (["/usr/bin/time", "-v", "-o", tf] + cmd) if use_time else cmd
    p = subprocess.run(full, cwd=ROOT, text=True, capture_output=True)
    elapsed = round(time.perf_counter() - t, 3)
    info = parse_time_file(tf) if use_time else {}
    try:
        os.unlink(tf)
    except OSError:
        pass
    if p.returncode:
        sys.stderr.write(p.stdout[-3000:] + "\n" + p.stderr[-3000:] + "\n")
        raise SystemExit(f"stage {stage} failed ({p.returncode}): {' '.join(cmd)}")
    rec = {"command": cmd, "seconds": elapsed, "stdout_tail": p.stdout[-800:], "stderr_tail": p.stderr[-800:]}
    rec.update(info)
    return rec


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cold", action="store_true", help="use nift build --all")
    ap.add_argument("--raw", default=os.environ.get("SMITHSONIAN_RAW", "/data/raw/metadata/edan"))
    ap.add_argument("--workers", type=int, default=0)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--skip-prepare", action="store_true")
    ap.add_argument("--skip-search", action="store_true")
    ap.add_argument("--skip-sitemaps", action="store_true")
    ap.add_argument("--prepare-changed", action="append", default=[])
    a = ap.parse_args()
    t0 = time.perf_counter()
    stages = {}
    if not a.skip_prepare:
        cmd = [sys.executable, str(ROOT / "scripts" / "prepare.py"), "--raw", a.raw]
        if a.workers:
            cmd += ["--workers", str(a.workers)]
        if a.limit:
            cmd += ["--limit", str(a.limit)]
        for c in a.prepare_changed:
            cmd += ["--changed", c]
        stages["prepare"] = run(cmd, "prepare")
    if a.cold:
        stages["nift_build"] = run([NIFT, "build", "--all"], "nift_build")
    else:
        stages["nift_build"] = run([NIFT, "build"], "nift_build")
    if not a.skip_search:
        stages["search_build"] = run([sys.executable, str(ROOT / "scripts" / "build_search.py")], "search_build")
    if not a.skip_sitemaps:
        stages["sitemaps"] = run([sys.executable, str(ROOT / "scripts" / "build_sitemaps.py")], "sitemaps")
    total = round(time.perf_counter() - t0, 3)
    report = {"mode": MODE, "seconds": total, "stages": {k: v.get("seconds") for k, v in stages.items()}, "stage_rss_mib": {k: v.get("max_rss_mib") for k, v in stages.items()}, "detail": stages}
    (ROOT / "generated" / "build-report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"seconds": total, "stages": report["stages"], "stage_rss_mib": report["stage_rss_mib"]}, indent=2))


if __name__ == "__main__":
    main()
