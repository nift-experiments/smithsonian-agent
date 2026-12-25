#!/usr/bin/env python3
"""Cache portability and recovery tests for modified, hash and hybrid incremental modes."""
from __future__ import annotations
import argparse, copy, hashlib, json, os, random, shutil, signal, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODE = "agent"
NIFT = os.environ.get("NIFT_BIN", "/root/bin/nift")


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def tree_manifest(root: Path) -> dict:
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[str(p.relative_to(root))] = sha(p)
    return out


def run(cmd, cwd, check=True, timeout=600):
    t = time.perf_counter()
    p = subprocess.run(cmd, cwd=cwd, text=True, capture_output=True, timeout=timeout)
    rec = {"cmd": cmd, "rc": p.returncode, "seconds": round(time.perf_counter() - t, 3), "stdout": p.stdout[-500:], "stderr": p.stderr[-500:]}
    if check and p.returncode != 0:
        sys.stderr.write(p.stdout[-1500:] + "\n" + p.stderr[-1500:] + "\n")
        raise SystemExit(f"command failed: {' '.join(cmd)}")
    return rec


def make_event(project: Path, rid: str, unit: str, record: dict, marker: str | None, name: str):
    r = copy.deepcopy(record)
    if marker:
        c = r.setdefault("content", {})
        c.setdefault("freetext", {})["portabilityMarker"] = [{"label": "Portability marker", "content": marker}]
        r["title"] = str(r.get("title") or "") + " " + marker
        c["title"] = str(c.get("title") or "") + " " + marker
        dnr = c.get("descriptiveNonRepeating")
        if isinstance(dnr, dict) and isinstance(dnr.get("title"), dict):
            dnr["title"]["content"] = str(dnr["title"].get("content") or "") + " " + marker
    p = project / "generated" / f"port-{name}.json"
    p.write_text(json.dumps([{"op": "update", "id": rid, "unit": unit, "record": r}]))
    return p


def pick_record(project: Path):
    routes = sorted((project / "generated" / "routes" / "units").glob("*.jsonl"))
    for f in routes:
        if f.name == "pages.jsonl":
            continue
        with f.open() as fh:
            for line in fh:
                if not line.strip():
                    continue
                r = json.loads(line)
                name = r["id"]
                cp = project / "generated" / "data" / "routes" / (name + ".json")
                if not cp.exists():
                    continue
                ctx = json.loads(cp.read_text())
                if ctx.get("ty") == "edanmdm":
                    return name, ctx
    raise SystemExit("no edanmdm record found")


def raw_record_for(rid: str, raw_root: str):
    import glob
    for p in sorted(glob.glob(os.path.join(raw_root, "*", "*.txt"))):
        with open(p, errors="replace") as f:
            for line in f:
                if rid in line:
                    try:
                        r = json.loads(line)
                    except Exception:
                        continue
                    c = r.get("content", {})
                    dnr = c.get("descriptiveNonRepeating", {}) if isinstance(c, dict) else {}
                    if (dnr.get("record_ID") or c.get("record_id") or c.get("id")) == rid:
                        return r
    raise SystemExit(f"raw record not found: {rid}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True, help="built source project to copy (use a 100k subset for speed)")
    ap.add_argument("--raw", default="/data/raw/metadata/edan")
    ap.add_argument("--workdir", default="/data/portability")
    ap.add_argument("--out", default="")
    ap.add_argument("--modes", default="modified,hash,hybrid")
    a = ap.parse_args()
    src = Path(a.project).resolve()
    work = Path(a.workdir)
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    out = Path(a.out) if a.out else work / "bench-portability.json"
    base_manifest = tree_manifest(src / "public")
    target_name, target_ctx = pick_record(src)
    target_rid = target_ctx["rid"]
    target_unit = target_ctx["u"]
    raw = raw_record_for(target_rid, a.raw)
    results = {"mode": MODE, "source_project": str(src), "target": target_name, "modes": {}, "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    for mode in [m.strip() for m in a.modes.split(",") if m.strip()]:
        proj = work / f"{mode}-project"
        shutil.copytree(src, proj, symlinks=True)
        cfg_path = proj / ".nift" / "config.json"
        cfg = json.loads(cfg_path.read_text())
        cfg["config"]["incremental-mode"] = mode
        cfg_path.write_text(json.dumps(cfg))
        # establish mode-specific metadata/output baseline with full build
        r = {"initial_full": run([NIFT, "build", "--all"], proj)}
        r["warm_noop"] = run([NIFT, "build"], proj)
        # relocate preserving timestamps (rename directory)
        moved = work / f"{mode}-relocated"
        shutil.move(str(proj), str(moved))
        r["relocated_noop"] = run([NIFT, "build"], moved)
        r["relocated_target_build"] = run([NIFT, "build", target_name], moved)
        r["relocated_output_hash_matches"] = sha(moved / "public" / (target_name + ".html")) == base_manifest.get(target_name + ".html")
        # change mtimes on all context files without changing content
        ctx_dir = moved / "generated" / "data" / "routes"
        t0 = time.perf_counter()
        count = 0
        for root, _, files in os.walk(ctx_dir):
            for fn in files:
                if fn.endswith(".json"):
                    os.utime(os.path.join(root, fn), None)
                    count += 1
        r["mtime_touch"] = {"files": count, "seconds": round(time.perf_counter() - t0, 3)}
        r["changed_mtimes_build"] = run([NIFT, "build"], moved)
        r["changed_mtimes_output_hashes_match"] = all(sha(moved / "public" / k) == v for k, v in list(base_manifest.items())[:50])
        # missing outputs recovery
        missing = []
        for k in list(base_manifest.keys()):
            if k.endswith(".html") and not k.startswith("sitemap"):
                missing.append(k)
                if len(missing) >= 5:
                    break
        for k in missing:
            (moved / "public" / k).unlink()
        r["missing_outputs_build"] = run([NIFT, "build"], moved)
        r["missing_outputs_restored"] = all((moved / "public" / k).exists() and sha(moved / "public" / k) == base_manifest[k] for k in missing)
        # missing cache files
        cache_files = [p for p in (moved / ".nift").rglob("*") if p.is_file() and p.name not in ("config.json", ".lock")]
        backups = {}
        for p in cache_files:
            if p.name == "tracked.json":
                continue
            if "cache" in p.name.lower() or p.parent.name == "public" or p.name.startswith("page-cache") or p.name in ("delta.bin", "tracked-cache-v2.bin"):
                backups[p] = p.read_bytes()
        if not backups:
            for p in cache_files:
                if p.name not in ("tracked.json", "config.json", ".lock"):
                    backups[p] = p.read_bytes()
        removed = []
        for p in backups:
            p.unlink()
            removed.append(str(p.relative_to(moved)))
        r["removed_cache_files"] = removed[:10]
        r["missing_cache_build"] = run([NIFT, "build"], moved)
        r["missing_cache_target_ok"] = (moved / "public" / (target_name + ".html")).exists()
        # corrupt metadata recovery (corrupt a cache file if one exists)
        corrupt_out = {}
        cand = [p for p in (moved / ".nift").rglob("*") if p.is_file() and p.name not in ("config.json", "tracked.json", ".lock") and p.parent.name != "public"]
        if cand:
            p = cand[0]
            bak = p.read_bytes()
            try:
                p.write_bytes(b"CORRUPT-METADATA\x00\x01" * 8)
                rr = run([NIFT, "build"], moved, check=False)
                corrupt_out = {"file": str(p.relative_to(moved)), "rc": rr["rc"], "seconds": rr["seconds"], "recovered": rr["rc"] == 0, "stderr_tail": rr["stderr"][-300:]}
            finally:
                p.write_bytes(bak)
        r["corrupted_metadata"] = corrupt_out
        # interrupted build then recovery: touch contexts, start build, terminate quickly
        for root, _, files in os.walk(ctx_dir):
            for fn in files:
                if fn.endswith(".json"):
                    os.utime(os.path.join(root, fn), None)
        proc = subprocess.Popen([NIFT, "build"], cwd=moved, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        time.sleep(0.25)
        interrupted = proc.poll() is None
        if interrupted:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except Exception:
                proc.kill()
        r["interrupted_build"] = {"still_running_at_terminate": interrupted, "rc": proc.returncode}
        r["interrupted_recovery_build"] = run([NIFT, "build"], moved)
        r["interrupted_recovery_target_ok"] = (moved / "public" / (target_name + ".html")).exists() and sha(moved / "public" / (target_name + ".html")) == base_manifest[target_name + ".html"]
        # incremental data preparation recovery: update target with marker, then revert
        marker = f"PORTABILITY-{mode}-20261225"
        ev = make_event(moved, target_rid, target_unit, raw, marker, "marker")
        env = dict(os.environ); env["NIFT_BIN"] = NIFT; env["SMITHSONIAN_RAW"] = a.raw
        rep = moved / "generated" / "portability-inc.json"
        p = subprocess.run([sys.executable, str(moved / "scripts" / "incremental.py"), "--event", str(ev), "--report-out", str(rep)], cwd=moved, text=True, capture_output=True, env=env)
        ok_marker = p.returncode == 0 and marker in (moved / "public" / (target_name + ".html")).read_text(errors="replace")
        ev2 = make_event(moved, target_rid, target_unit, raw, None, "revert")
        p2 = subprocess.run([sys.executable, str(moved / "scripts" / "incremental.py"), "--event", str(ev2), "--report-out", str(rep)], cwd=moved, text=True, capture_output=True, env=env)
        ok_restore = p2.returncode == 0 and sha(moved / "public" / (target_name + ".html")) == base_manifest[target_name + ".html"]
        r["incremental_prepare_recovery"] = {"marker_ok": ok_marker, "restore_ok": ok_restore, "update_rc": p.returncode, "revert_rc": p2.returncode}
        results["modes"][mode] = r
        print(f"{mode}: noop={r['warm_noop']['seconds']}s relocated={r['relocated_noop']['seconds']}s changed_mtimes={r['changed_mtimes_build']['seconds']}s missing_cache={r['missing_cache_build']['seconds']}s interrupted_recovery={r['interrupted_recovery_build']['seconds']}s", flush=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, indent=2) + "\n")
    print(json.dumps({"out": str(out)}, indent=2))


if __name__ == "__main__":
    main()
