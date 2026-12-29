#!/usr/bin/env python3
"""Benchmark incremental preparation, Nift builds, search and sitemap updates."""
from __future__ import annotations
import argparse, copy, hashlib, json, os, random, re, subprocess, sys, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODE = "agent"
NIFT = os.environ.get("NIFT_BIN", "/root/bin/nift")
RAW = os.environ.get("SMITHSONIAN_RAW", "/data/raw/metadata/edan")
FOOTER = "templates/partials/footer.html"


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
    full = (["/usr/bin/time", "-v", "-o", tf] + cmd) if Path("/usr/bin/time").exists() else cmd
    p = subprocess.run(full, cwd=cwd, text=True, capture_output=True)
    elapsed = round(time.perf_counter() - t, 3)
    info = parse_time_file(tf) if Path("/usr/bin/time").exists() else {}
    try:
        os.unlink(tf)
    except OSError:
        pass
    rec = {"command": cmd, "rc": p.returncode, "seconds": elapsed, "stdout_tail": p.stdout[-600:], "stderr_tail": p.stderr[-600:]}
    rec.update(info)
    if p.returncode:
        sys.stderr.write(p.stdout[-2000:] + "\n" + p.stderr[-2000:] + "\n")
        raise SystemExit(f"command failed: {' '.join(cmd)}")
    return rec


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def page_html_path(project: Path, name: str) -> Path:
    return project / "public" / (name + ".html")


def _duplicate_skip(project: Path | None) -> set[str]:
    if project is None:
        return set()
    p = project / "generated" / "duplicate-skip.json"
    if not p.exists():
        return set()
    try:
        return set(json.loads(p.read_text()).keys())
    except Exception:
        return set()


def pick_raw_records(raw_root: str, count: int, project: Path | None = None) -> list[dict]:
    out = []
    skip = _duplicate_skip(project)
    files = sorted(p for p in Path(raw_root).glob("*/*.txt") if p.name != "index.txt")
    # prefer NMAH-like large collection-object shard for straightforward edanmdm records
    preferred = [p for p in files if p.parent.name.lower() in ("nmah", "saam", "npg", "nmaahc", "sil")]
    for p in preferred + files:
        unit_dir = p.parent.name.upper()
        try:
            with p.open(encoding="utf-8", errors="replace") as f:
                for line_no, raw_line in enumerate(f, 1):
                    line = raw_line.strip()
                    if not line:
                        continue
                    try:
                        rec = json.loads(line)
                    except Exception:
                        continue
                    if rec.get("type") != "edanmdm":
                        continue
                    c = rec.get("content", {})
                    dnr = c.get("descriptiveNonRepeating", {})
                    rid = dnr.get("record_ID")
                    if not rid:
                        continue
                    if skip and f"{rid}\x00{unit_dir}\x00{p.name}\x00{line_no}" in skip:
                        continue
                    if project is not None:
                        nm = name_for(project, rid_of(rec), unit_of(rec))
                        if not (project / "generated" / "data" / "routes" / (nm + ".json")).exists():
                            continue
                    out.append(rec)
                    if len(out) >= count:
                        return out
        except Exception:
            continue
        if len(out) >= count:
            break
    if len(out) < count:
        raise SystemExit(f"only found {len(out)} raw records, wanted {count}")
    return out


def rid_of(rec: dict) -> str:
    c = rec.get("content", {})
    dnr = c.get("descriptiveNonRepeating", {})
    return dnr.get("record_ID") or c.get("record_id") or c.get("id") or rec.get("id")


def unit_of(rec: dict) -> str:
    return str(rec.get("unitCode") or "").upper()


def route_name(rid: str) -> str:
    if MODE == "agent":
        import zlib
        h = zlib.crc32(rid.encode()) & 0xffffffff
        # Go fnv32a differs; derive shard from existing context path if present instead
        return None
    return "object/" + rid


def fnv32a(s: str) -> int:
    h = 2166136261
    for b in s.encode("utf-8"):
        h ^= b
        h = (h * 16777619) & 0xffffffff
    return h


def slugify(s: str) -> str:
    import re
    s = re.sub(r"[^a-z0-9]+", "-", str(s).lower()).strip("-")
    return s or "item"


def name_for(project: Path, rid: str, unit: str = "") -> str:
    if MODE == "faithful":
        return f"object/{slugify(unit)}/{rid}"
    return f"r/{fnv32a(rid) & 0xff:02x}/{rid}"


def make_marker(rec: dict, marker: str) -> dict:
    r = copy.deepcopy(rec)
    c = r.setdefault("content", {})
    ft = c.setdefault("freetext", {})
    ft["benchmarkNote"] = [{"label": "Benchmark note", "content": marker}]
    r["title"] = str(r.get("title") or "Record") + " " + marker
    dnr = c.get("descriptiveNonRepeating")
    if isinstance(dnr, dict):
        t = dnr.get("title")
        if isinstance(t, dict):
            t["content"] = str(t.get("content") or "") + " " + marker
    c["title"] = str(c.get("title") or "") + " " + marker
    return r


def write_events(project: Path, name: str, events: list) -> Path:
    d = project / "generated" / "bench-events"
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{name}.json"
    p.write_text(json.dumps(events))
    return p


def run_incremental(project: Path, events: list, name: str, skip_search=False, skip_sitemaps=False) -> dict:
    ev = write_events(project, name, events)
    report = project / "generated" / f"incremental-{name}.json"
    cmd = [sys.executable, str(project / "scripts" / "incremental.py"), "--event", str(ev), "--report-out", str(report)]
    if skip_search:
        cmd.append("--skip-search")
    if skip_sitemaps:
        cmd.append("--skip-sitemaps")
    env = dict(os.environ)
    env["NIFT_BIN"] = NIFT
    t = time.perf_counter()
    p = subprocess.run(cmd, cwd=project, text=True, capture_output=True, env=env)
    wall = round(time.perf_counter() - t, 3)
    if p.returncode:
        sys.stderr.write(p.stdout[-3000:] + "\n" + p.stderr[-3000:] + "\n")
        raise SystemExit(f"incremental {name} failed ({p.returncode})")
    rep = json.loads(report.read_text()) if report.exists() else {}
    rep["pipeline_wall_s"] = wall
    rep["stdout_tail"] = p.stdout[-500:]
    return rep


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", default=str(ROOT))
    ap.add_argument("--raw", default=RAW)
    ap.add_argument("--out", default="")
    ap.add_argument("--counts", default="1,10,100,1000")
    ap.add_argument("--scenarios", default="edits,noop,add-delete,css")
    ap.add_argument("--full-dirty-count", type=int, default=0)
    ap.add_argument("--noop-samples", type=int, default=3)
    a = ap.parse_args()
    project = Path(a.project).resolve()
    out = Path(a.out) if a.out else project / "generated" / "bench-incremental.json"
    scenarios = [x.strip() for x in a.scenarios.split(",") if x.strip()]
    counts = [int(x) for x in a.counts.split(",") if x.strip()]
    results = {"mode": MODE, "project": str(project), "nift": NIFT, "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "scenarios": {}}
    # establish trusted state if absent
    if not (project / "generated" / "incremental-state.json").exists():
        rep = run_incremental(project, [], "init-state", skip_search=True, skip_sitemaps=True)
        results["init_state"] = rep
    # no-op global incremental build (3 samples)
    if "noop" in scenarios:
        samples = []
        for i in range(a.noop_samples):
            r = run([NIFT, "build"], project)
            r["run"] = i + 1
            samples.append(r)
            print(f"noop {i+1}: wall={r['seconds']}s rss={r.get('max_rss_mib')}", flush=True)
        results["scenarios"]["noop"] = {"samples": samples, "median_s": sorted(x["seconds"] for x in samples)[len(samples)//2]}
    # edit workloads
    if "edits" in scenarios:
        maxn = max(counts)
        raw_records = pick_raw_records(a.raw, maxn + 5, project)
        edit_results = {}
        for n in counts:
            recs = raw_records[:n]
            markers = [f"BENCHMARK-EDIT-{n}-{i}-20261225" for i in range(n)]
            events = [{"op": "update", "id": rid_of(r), "unit": unit_of(r), "record": make_marker(r, markers[i])} for i, r in enumerate(recs)]
            names = [name_for(project, rid_of(r), unit_of(r)) for r in recs]
            before_hash = {nm: sha(page_html_path(project, nm)) for nm in names}
            rep = run_incremental(project, events, f"edit-{n}")
            markers_found = 0
            for nm, mk in zip(names, markers):
                if mk in page_html_path(project, nm).read_text(errors="replace"):
                    markers_found += 1
            # revert
            revert_events = [{"op": "update", "id": rid_of(r), "unit": unit_of(r), "record": r} for r in recs]
            rep_rev = run_incremental(project, revert_events, f"revert-{n}")
            restored = 0
            for nm in names:
                if sha(page_html_path(project, nm)) == before_hash[nm]:
                    restored += 1
            # verify revert marker absent
            marker_absent = sum(1 for nm, mk in zip(names, markers) if mk not in page_html_path(project, nm).read_text(errors="replace"))
            item = {"records": n, "update": rep, "revert": rep_rev, "markers_found": markers_found, "restored_hashes": restored, "marker_absent_after_revert": marker_absent}
            edit_results[str(n)] = item
            print(f"edit {n}: update wall={rep.get('pipeline_wall_s')}s stages={rep.get('stages')} markers={markers_found}/{n}; revert wall={rep_rev.get('pipeline_wall_s')}s restored={restored}/{n}", flush=True)
        results["scenarios"]["edits"] = edit_results
    if "add-delete" in scenarios:
        rec = pick_raw_records(a.raw, 1, project)[0]
        added = copy.deepcopy(rec)
        added_rid = "benchmark_added_20261225"
        c = added.setdefault("content", {})
        c.setdefault("descriptiveNonRepeating", {})["record_ID"] = added_rid
        if isinstance(c.get("descriptiveNonRepeating"), dict):
            c["descriptiveNonRepeating"]["title"] = {"label": "Title", "content": "Benchmark added record 20261225"}
        c["title"] = "Benchmark added record 20261225"
        added["title"] = "Benchmark added record 20261225"
        added["url"] = f"edanmdm:{added_rid}"
        added["unitCode"] = unit_of(rec) or "NMAH"
        added = make_marker(added, "BENCHMARK-ADD-20261225")
        name = name_for(project, added_rid, unit_of(added))
        add_rep = run_incremental(project, [{"op": "add", "id": added_rid, "unit": unit_of(added), "record": added}], "add")
        affected_add = add_rep.get("affected_names") or []
        if affected_add:
            name = affected_add[0]
        add_html = page_html_path(project, name)
        add_ok = add_html.exists() and "BENCHMARK-ADD-20261225" in add_html.read_text(errors="replace")
        del_rep = run_incremental(project, [{"op": "delete", "id": added_rid, "unit": unit_of(added)}], "delete")
        del_ok = not add_html.exists()
        results["scenarios"]["add_delete"] = {"add": add_rep, "delete": del_rep, "add_html_exists_and_marked": add_ok, "delete_output_removed": del_ok, "name": name}
        print(f"add wall={add_rep.get('pipeline_wall_s')}s ok={add_ok}; delete wall={del_rep.get('pipeline_wall_s')}s removed={del_ok}", flush=True)
    if "css" in scenarios:
        css = project / "public" / "assets" / ("smithsonian.css" if MODE == "faithful" else "agent.css")
        original = css.read_bytes()
        marker = "\n/* benchmark-css-marker-20261225 */\n"
        try:
            t0 = time.perf_counter()
            css.write_bytes(original + marker.encode())
            wall = round(time.perf_counter() - t0, 4)
            served = marker in css.read_text()
            r = run([NIFT, "build"], project)
            results["scenarios"]["css"] = {"css_edit_wall_s": wall, "marker_present_static": served, "noop_nift_after_css_s": r["seconds"], "note": "CSS is a static asset in public/assets; pages reference it via @path and do not inline it, so no page rebuild is required."}
            print(f"css: static edit {wall}s marker={served} noop={r['seconds']}s", flush=True)
        finally:
            css.write_bytes(original)
    if "shared" in scenarios:
        shared = {}
        partial = project / "templates" / "partials" / "footer.html"
        orig = partial.read_bytes()
        marker = "BENCH-SHARED-PARTIAL-20261225"
        try:
            partial.write_bytes(orig + f"\n<!-- {marker} -->\n".encode())
            rep = run_incremental(project, [], "shared-partial")
            tgt_rec = pick_raw_records(a.raw, 1, project)[0]; tgt = project / "public" / (name_for(project, rid_of(tgt_rec), unit_of(tgt_rec)) + ".html")
            shared["partial_edit"] = {"report": rep, "marker_in_target": marker in tgt.read_text(errors="replace") if tgt.exists() else False}
        finally:
            partial.write_bytes(orig)
            rep2 = run_incremental(project, [], "shared-partial-restore")
            shared["partial_restore"] = {"report": rep2, "marker_absent": marker not in tgt.read_text(errors="replace") if tgt.exists() else False}
        tpl = project / "templates" / "record.html" if MODE == "agent" else project / "templates" / "partials" / "record_body.html"
        orig_t = tpl.read_bytes()
        marker2 = "BENCH-SHARED-TEMPLATE-20261225"
        try:
            tpl.write_bytes(orig_t + f"\n<!-- {marker2} -->\n".encode())
            rep = run_incremental(project, [], "shared-template")
            shared["template_edit"] = {"report": rep, "marker_in_target": marker2 in tgt.read_text(errors="replace") if tgt.exists() else False}
        finally:
            tpl.write_bytes(orig_t)
            rep2 = run_incremental(project, [], "shared-template-restore")
            shared["template_restore"] = {"report": rep2, "marker_absent": marker2 not in tgt.read_text(errors="replace") if tgt.exists() else False}
        results["scenarios"]["shared"] = shared
        print("shared partial/template full invalidation measured", flush=True)
    if a.full_dirty_count > 0:
        # mark all existing contexts touched then compare incremental vs forced full
        ctx_dir = project / "generated" / "data" / "routes"
        t0 = time.perf_counter()
        touched = 0
        for root, _, files in os.walk(ctx_dir):
            for fn in files:
                if fn.endswith(".json"):
                    p = os.path.join(root, fn)
                    os.utime(p, None)
                    touched += 1
        touch_s = round(time.perf_counter() - t0, 3)
        r_inc = run([NIFT, "build"], project)
        r_full = run([NIFT, "build", "--all"], project)
        results["scenarios"]["fully_dirty"] = {"touched_contexts": touched, "touch_s": touch_s, "incremental": r_inc, "forced_full": r_full}
        print(f"dirty: touched={touched} inc={r_inc['seconds']}s full={r_full['seconds']}s", flush=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, indent=2) + "\n")
    print(json.dumps({"out": str(out)}, indent=2))


if __name__ == "__main__":
    main()
