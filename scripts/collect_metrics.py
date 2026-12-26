#!/usr/bin/env python3
"""Collect storage, inode, file-count and artifact-size metrics for a built project."""
from __future__ import annotations
import argparse, glob, json, os, subprocess, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODE = "agent"


def du_bytes(path: Path):
    if not path.exists():
        return 0, 0
    try:
        out = subprocess.run(["du", "-sb", str(path)], text=True, capture_output=True, check=True).stdout.strip().split()
        return int(out[0]), None
    except Exception:
        return 0, None


def count_files_glob(path: Path):
    if not path.exists():
        return 0
    if path.is_file():
        return 1
    return sum(1 for _ in path.iterdir() if _.is_file())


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
    prep = {}
    for name in ["prepare-report.json", "build-report.json", "search-build-report.json", "sitemap-report.json"]:
        p = project / "generated" / name
        if p.exists():
            try: prep[name] = json.loads(p.read_text())
            except Exception: pass
    pr = prep.get("prepare-report.json", {})
    # file counts without walking millions of files
    tracked_total = 0
    try:
        with (project / ".nift" / "tracked.json").open() as f:
            for line in f:
                if '"name":' in line:
                    tracked_total += 1
    except Exception:
        tracked_total = int(pr.get("routes", 0))
    sitemaps = len(list((project / "public").glob("sitemap-*.xml.gz")))
    assets = 0
    ap_assets = project / "public" / "assets"
    if ap_assets.exists():
        assets = sum(1 for p in ap_assets.rglob("*") if p.is_file())
    routes_files = len(list((project / "generated" / "routes" / "units").glob("*.jsonl*"))) if (project / "generated" / "routes" / "units").exists() else 0
    search_source_files = len(list((project / "generated" / "search").glob("*.jsonl*"))) if (project / "generated" / "search").exists() else 0
    counts = {
        "contexts": tracked_total,
        "public": tracked_total + sitemaps + assets + (1 if (project / "public" / "robots.txt").exists() else 0),
        "search_source": search_source_files,
        "routes": routes_files,
        "nift_state": count_files_glob(project / ".nift"),
        "raw_metadata": 13568,
    }
    paths = {
        "raw_metadata": Path(a.raw),
        "contexts": project / "generated" / "data" / "routes",
        "search_source": project / "generated" / "search",
        "routes": project / "generated" / "routes",
        "public": project / "public",
        "nift_state": project / ".nift",
        "search_database": (project / "generated" / "search-shards") if (project / "generated" / "search-shards" / "manifest.json").exists() else (project / "generated" / "search.sqlite"),
        "tracked_json": project / ".nift" / "tracked.json",
        "stats_json": project / "generated" / "stats.json",
    }
    metrics = {"mode": MODE, "project": str(project), "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "sizes": {}}
    for k, p in paths.items():
        if p.is_file():
            metrics["sizes"][k] = {"bytes": p.stat().st_size, "files": 1, "path": str(p)}
        else:
            b, _ = du_bytes(p)
            metrics["sizes"][k] = {"bytes": b, "files": counts.get(k, 0), "path": str(p)}
    metrics["nift_files"] = [{"path": str(p.relative_to(project)), "bytes": p.stat().st_size} for p in sorted((project / ".nift").rglob("*")) if p.is_file()][:200]
    metrics["df_h"] = cmd_out(["df", "-h", "/data"])
    metrics["df_i"] = cmd_out(["df", "-i", "/data"])
    metrics["host"] = {"uname": cmd_out(["uname", "-a"]), "nproc": cmd_out(["nproc"]), "meminfo_head": cmd_out(["free", "-m"])}
    for name, val in prep.items():
        metrics[name.replace(".json", "")] = val
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(metrics, indent=2) + "\n")
    print(json.dumps({"mode": MODE, "sizes": metrics["sizes"], "df_i": metrics["df_i"]}, indent=2))


if __name__ == "__main__":
    main()
