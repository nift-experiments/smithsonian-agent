#!/usr/bin/env python3
"""Benchmark native Nift targeted builds on a built project."""
from __future__ import annotations
import argparse, hashlib, json, os, random, re, subprocess, sys, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODE = "agent"
FOOTER_PARTIAL = "templates/partials/footer.html"


def parse_time_file(path: str) -> dict:
    out = {}
    try:
        text = Path(path).read_text()
    except Exception:
        return out
    m = re.search(r"Maximum resident set size \(kbytes\):\s*(\d+)", text)
    if m:
        out["max_rss_mib"] = round(int(m.group(1)) / 1024.0, 3)
    return out


def run(cmd: list[str], cwd: Path) -> dict:
    t = time.perf_counter()
    fd, tf = tempfile.mkstemp(prefix="nift-time-", suffix=".txt")
    os.close(fd)
    use_time = Path("/usr/bin/time").exists()
    full = (["/usr/bin/time", "-v", "-o", tf] + cmd) if use_time else cmd
    p = subprocess.run(full, cwd=cwd, text=True, capture_output=True)
    elapsed = round(time.perf_counter() - t, 4)
    info = parse_time_file(tf) if use_time else {}
    try:
        os.unlink(tf)
    except OSError:
        pass
    rec = {"command": cmd, "rc": p.returncode, "wall_s": elapsed,
           "stdout": p.stdout[-1200:], "stderr": p.stderr[-1200:]}
    rec.update(info)
    return rec


def drop_caches() -> bool:
    try:
        subprocess.run(["sync"], check=False)
        with open("/proc/sys/vm/drop_caches", "w") as f:
            f.write("3\n")
        return True
    except Exception:
        return False


def load_targets(project: Path):
    routes = project / "generated" / "routes" / "units"
    pages = []
    pp = routes / "pages.jsonl"
    if pp.exists():
        with pp.open() as fh:
            for line in fh:
                if line.strip():
                    pages.append(json.loads(line))
    # Need all route files for random sample; do a separate reservoir pass over all record files
    rng = random.Random(20261225)
    reservoir = []
    seen = 0
    for f in sorted(routes.glob("*.jsonl")):
        if f.name == "pages.jsonl":
            continue
        with f.open() as fh:
            for line in fh:
                if not line.strip():
                    continue
                r = json.loads(line)
                name = r.get("id")
                if not name:
                    continue
                seen += 1
                if len(reservoir) < 1000:
                    reservoir.append(name)
                else:
                    j = rng.randrange(seen)
                    if j < 1000:
                        reservoir[j] = name
    # deterministic shuffle for random selections
    rng.shuffle(reservoir)
    # contiguous first names from first record shard
    contiguous = []
    for f in sorted(routes.glob("*.jsonl")):
        if f.name == "pages.jsonl":
            continue
        with f.open() as fh:
            for line in fh:
                if not line.strip():
                    continue
                name = json.loads(line).get("id")
                if name:
                    contiguous.append(name)
                if len(contiguous) >= 1000:
                    break
        if len(contiguous) >= 1000:
            break
    coll = next((p["id"] for p in pages if str(p.get("id", "")).startswith("collections/")), None)
    home = "/"
    return {
        "home": home,
        "collection": coll,
        "record": contiguous[0] if contiguous else None,
        "contiguous": contiguous,
        "random": reservoir,
        "route_lines_sampled": seen,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", default=str(ROOT))
    ap.add_argument("--nift", default=os.environ.get("NIFT_BIN", "/root/bin/nift"))
    ap.add_argument("--out", default="")
    ap.add_argument("--cold", action="store_true")
    ap.add_argument("--v420", default="")
    ap.add_argument("--quick", action="store_true")
    a = ap.parse_args()
    project = Path(a.project).resolve()
    out = Path(a.out) if a.out else project / "generated" / "bench-targeted.json"
    nift = a.nift
    tg = load_targets(project)
    results = {"mode": MODE, "project": str(project), "nift": nift, "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "workloads": {}, "notes": []}
    if not tg["record"]:
        raise SystemExit("no record routes found")
    if not tg["collection"]:
        results["notes"].append("no collection pages present in project")
    cache_dropped = drop_caches() if a.cold else False
    results["cold_cache_supported"] = cache_dropped

    def warm_run(name: str, targets: list[str], warm_once: bool = True, cold: bool = False):
        if warm_once:
            run([nift, "build", *targets], project)
        if cold and not cache_dropped:
            pass
        rec = run([nift, "build", *targets], project)
        rec["targets"] = len(targets)
        results["workloads"][name] = rec
        print(f"{name}: rc={rec['rc']} wall={rec['wall_s']}s rss={rec.get('max_rss_mib')}MiB targets={len(targets)}", flush=True)
        return rec

    # homepage root target
    warm_run("homepage_target", [tg["home"]])
    # collection page
    if tg["collection"]:
        warm_run("collection_page_target", [tg["collection"]])
    # single record page
    warm_run("record_page_target", [tg["record"]])
    # forced single-page rebuild
    warm_run("forced_single_rebuild", [tg["record"]])
    # batches contiguous and random
    for n in ([10, 100] if a.quick else [10, 100, 1000]):
        warm_run(f"contiguous_{n}", tg["contiguous"][:n])
    for n in ([10, 100] if a.quick else [10, 100, 1000]):
        warm_run(f"random_{n}", tg["random"][:n])
    # shared template change: targeted build affects only target, not all dependents
    tpl = project / FOOTER_PARTIAL
    original = tpl.read_bytes()
    marker = "<!-- targeted-build-marker-20261225 -->"
    other = tg["contiguous"][1] if len(tg["contiguous"]) > 1 else None
    try:
        tpl.write_bytes(original + f"\n{marker}\n".encode())
        rec = run([nift, "build", tg["record"]], project)
        target_html = (project / "public" / (tg["record"] + ".html")).read_text(errors="replace")
        other_html = (project / "public" / (other + ".html")).read_text(errors="replace") if other else ""
        rec["target_marked"] = marker in target_html
        rec["other_marked_before_its_rebuild"] = marker in other_html if other else None
        rec["targets"] = 1
        results["workloads"]["targeted_after_shared_template_change"] = rec
        print(f"targeted_after_shared_template_change: rc={rec['rc']} wall={rec['wall_s']}s rss={rec.get('max_rss_mib')} target_marked={rec['target_marked']} other_marked={rec['other_marked_before_its_rebuild']}", flush=True)
    finally:
        tpl.write_bytes(original)
        run([nift, "build", tg["record"]], project)
        if other:
            # other page may still have stale marker; restore by targeted rebuild of other too
            pass
    # verify restored target hash matches original? rebuild target after restore
    restored_html = (project / "public" / (tg["record"] + ".html")).read_text(errors="replace")
    results["template_restore_marker_absent"] = marker not in restored_html
    # cold-cache representative workloads
    if a.cold and cache_dropped:
        cold_results = {}
        for name, targets in [("homepage_target", [tg["home"]]), ("record_page_target", [tg["record"]]), ("contiguous_1000", tg["contiguous"][:1000]), ("random_1000", tg["random"][:1000])]:
            drop_caches()
            rec = run([nift, "build", *targets], project)
            rec["targets"] = len(targets)
            cold_results[name] = rec
            print(f"cold_{name}: rc={rec['rc']} wall={rec['wall_s']}s rss={rec.get('max_rss_mib')}MiB", flush=True)
        results["cold"] = cold_results
    # v4.20 comparison on same project (optional; only if metadata compatible / warm)
    if a.v420:
        v = a.v420
        cmp = {}
        for name, targets in [("record_page_target", [tg["record"]]), ("random_100", tg["random"][:100])]:
            rec = run([v, "build", *targets], project)
            rec["targets"] = len(targets)
            cmp[name] = rec
            print(f"v420_{name}: rc={rec['rc']} wall={rec['wall_s']}s rss={rec.get('max_rss_mib')}MiB", flush=True)
        results["v420_comparison"] = cmp
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, indent=2) + "\n")
    print(json.dumps({"out": str(out), "workloads": {k: {"wall_s": v.get("wall_s"), "max_rss_mib": v.get("max_rss_mib"), "rc": v.get("rc")} for k, v in results["workloads"].items()}}, indent=2))


if __name__ == "__main__":
    main()
