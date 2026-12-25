#!/usr/bin/env python3
"""Collect storage, inode, file-count and artifact-size metrics for a built project."""
from __future__ import annotations
import argparse, json, os, subprocess, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODE = "agent"


def du_bytes(path: Path):
    if not path.exists():
        return 0, 0
    total = 0
    files = 0
    for root, dirs, fs in os.walk(path):
        for fn in fs:
            p = os.path.join(root, fn)
            try:
                st = os.stat(p, follow_symlinks=False)
                total += st.st_size
                files += 1
            except OSError:
                pass
    return total, files


def cmd_out(cmd):
    try:
        return subprocess.run(cmd, text=True, capture_output=True).stdout.strip()
    except Exception:
        return ""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", default=str(ROOT))
    ap.add_argument("--raw", default="/data/raw/metadata/edan")
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    project = Path(a.project).resolve()
    out = Path(a.out) if a.out else project / "generated" / "metrics.json"
    paths = {
        "raw_metadata": Path(a.raw),
        "contexts": project / "generated" / "data" / "routes",
        "search_source": project / "generated" / "search",
        "routes": project / "generated" / "routes",
        "public": project / "public",
        "nift_state": project / ".nift",
        "search_database": project / "generated" / "search.sqlite",
        "tracked_json": project / ".nift" / "tracked.json",
        "stats_json": project / "generated" / "stats.json",
    }
    metrics = {"mode": MODE, "project": str(project), "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "sizes": {}}
    for k, p in paths.items():
        if p.is_file():
            metrics["sizes"][k] = {"bytes": p.stat().st_size, "files": 1, "path": str(p)}
        else:
            b, n = du_bytes(p)
            metrics["sizes"][k] = {"bytes": b, "files": n, "path": str(p)}
    # nift metadata files
    nift_files = []
    for p in sorted((project / ".nift").rglob("*")):
        if p.is_file():
            nift_files.append({"path": str(p.relative_to(project)), "bytes": p.stat().st_size})
    metrics["nift_files"] = nift_files
    # df -i / -h for data volume
    metrics["df_h"] = cmd_out(["df", "-h", "/data"])
    metrics["df_i"] = cmd_out(["df", "-i", "/data"])
    metrics["host"] = {"uname": cmd_out(["uname", "-a"]), "nproc": cmd_out(["nproc"]), "meminfo_head": cmd_out(["free", "-m"])}
    for name in ["build-report.json", "prepare-report.json", "search-build-report.json", "sitemap-report.json"]:
        p = project / "generated" / name
        if p.exists():
            try:
                metrics[name.replace(".json", "")] = json.loads(p.read_text())
            except Exception:
                pass
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(metrics, indent=2) + "\n")
    print(json.dumps({k: v for k, v in metrics.items() if k in ("mode", "sizes", "df_i")}, indent=2))


if __name__ == "__main__":
    main()
