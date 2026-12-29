#!/usr/bin/env python3
"""Apply change events through preparation, Nift build, search and sitemaps."""
from __future__ import annotations
import argparse, hashlib, json, os, re, shutil, subprocess, sys, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NIFT = os.environ.get("NIFT_BIN", "nift")
MODE = "agent"
STATE = ROOT / "generated" / "incremental-state.json"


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


def run(cmd: list[str]) -> dict:
    t = time.perf_counter()
    with tempfile.TemporaryFile() as out:
        p = subprocess.Popen(cmd, cwd=ROOT, stdout=out, stderr=subprocess.STDOUT)
        _, status, ru = os.wait4(p.pid, 0)
        rc = os.waitstatus_to_exitcode(status)
        p.returncode = rc
        out.seek(0)
        text = out.read().decode("utf-8", "replace")
    elapsed = round(time.perf_counter() - t, 4)
    if rc:
        sys.stderr.write(text[-3000:] + "\n")
        raise SystemExit(f"command failed ({rc}): {' '.join(cmd)}")
    return {"command": cmd, "seconds": elapsed, "max_rss_mib": round(ru.ru_maxrss / 1024.0, 3), "stdout_tail": text[-1000:], "stderr_tail": ""}


def ensure_prepare_binary() -> Path:
    src = ROOT / "scripts" / "prepare_go"
    binp = ROOT / ".build" / "prepare-go"
    sources = list(src.glob("*.go")) + [src / "go.mod"]
    newest = max(p.stat().st_mtime_ns for p in sources if p.exists())
    if not binp.exists() or binp.stat().st_mtime_ns < newest:
        binp.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["go", "build", "-buildvcs=false", "-o", str(binp), "."], cwd=src, check=True)
    return binp


def shared_fingerprint() -> str:
    h = hashlib.sha256()
    tpl = ROOT / "templates"
    for p in sorted(tpl.rglob("*")):
        if p.is_file():
            h.update(str(p.relative_to(ROOT)).encode())
            h.update(b"\0")
            h.update(p.read_bytes())
            h.update(b"\0")
    cfg = ROOT / ".nift" / "config.json"
    if cfg.exists():
        h.update(b".nift/config.json\0")
        h.update(cfg.read_bytes())
    return h.hexdigest()


def load_events(paths: list[str]) -> list[dict]:
    events = []
    for p in paths:
        obj = json.loads(Path(p).read_text())
        if isinstance(obj, dict):
            events.append(obj)
        elif isinstance(obj, list):
            events.extend(obj)
        else:
            raise SystemExit(f"invalid event file: {p}")
    return events


def load_state() -> dict:
    try:
        return json.loads(STATE.read_text())
    except Exception:
        return {}


def save_state(state: dict) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(state, indent=2) + "\n")


def tracked_registry_stamp() -> list[int] | None:
    try:
        st = (ROOT / ".nift" / "tracked.json").stat()
        return [st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_ino, st.st_dev]
    except OSError:
        return None


def invalidation_signature() -> dict:
    sig = {}
    for p in sorted((ROOT / "templates").rglob("*")):
        if p.is_file():
            sig[str(p.relative_to(ROOT))] = hashlib.sha256(p.read_bytes()).hexdigest()[:16]
    cfg = ROOT / ".nift" / "config.json"
    if cfg.exists():
        sig[".nift/config.json"] = hashlib.sha256(cfg.read_bytes()).hexdigest()[:16]
    return sig


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--event", action="append", default=[], help="change-event JSON file (repeatable)")
    ap.add_argument("--strategy", choices=["auto", "targeted", "full"], default="auto")
    ap.add_argument("--skip-build", action="store_true")
    ap.add_argument("--skip-search", action="store_true")
    ap.add_argument("--skip-sitemaps", action="store_true")
    ap.add_argument("--max-targeted", type=int, default=1000)
    ap.add_argument("--max-age", type=float, default=21600.0)
    ap.add_argument("--decide-only", action="store_true")
    ap.add_argument("--report-out", default=str(ROOT / "generated" / "incremental-report.json"))
    a = ap.parse_args()
    os.environ.setdefault("GOGC", "400")
    t0 = time.perf_counter()
    events = load_events(a.event) if a.event else []
    ops = [str(e.get("op", "")) for e in events]
    has_delete = "delete" in ops
    state = load_state()
    fp = shared_fingerprint()
    inv = invalidation_signature()
    prev_inv = state.get("invalidation", {})
    changed_shared = sorted(k for k in set(inv) | set(prev_inv) if inv.get(k) != prev_inv.get(k))
    stages = {}
    saved_stamp = state.get("tracked_registry_stamp")
    external_registry_change = saved_stamp is not None and saved_stamp != tracked_registry_stamp()
    if a.decide_only:
        reasons = []
        if external_registry_change:
            reasons.append("tracked_registry_changed_externally")
        if a.strategy == "full":
            reasons.append("explicit_full")
        if not state.get("shared_fingerprint") and a.strategy != "targeted":
            reasons.append("no_trusted_state")
        elif state.get("shared_fingerprint") != fp:
            reasons.append("shared_dependency_changed")
        if changed_shared:
            reasons.append("changed_shared_files:" + ",".join(changed_shared))
        if state.get("targeted_since_full", 0) >= a.max_targeted:
            reasons.append("max_targeted_reached")
        if state and time.time() - float(state.get("last_full_epoch", 0)) > a.max_age:
            reasons.append("reconcile_age_reached")
        print(json.dumps({"decision_only": True, "strategy": "full" if reasons else "targeted", "fallback_reasons": reasons, "events": len(events), "ops": sorted(set(ops)), "changed_shared": changed_shared}, indent=2))
        return
    affected = []
    deleted = []
    if events:
        prep_cmd = [str(ensure_prepare_binary()), "--root", str(ROOT), "--mode", MODE]
        for e in a.event:
            prep_cmd += ["--changed", str(Path(e).resolve())]
        stages["prepare"] = run(prep_cmd)
        try:
            prep = json.loads((ROOT / "generated" / "incremental-prepare-report.json").read_text())
        except Exception:
            prep = {}
        affected = [str(x) for x in prep.get("affected_names", [])]
        deleted = [str(x) for x in prep.get("deleted_names", [])]
        batch_path = ROOT / "generated" / "tracked-batch.jsonl"
        content_root = ROOT / "content"
        content_root_existed = content_root.exists()
        if batch_path.exists() and batch_path.stat().st_size > 0:
            stages["tracking_registry"] = run([NIFT, "track", "--batch", str(batch_path)])
            if not content_root_existed and content_root.exists():
                # Preserve the optional-content layout of the existing build
                # state: track --batch materialises empty content files, which
                # would otherwise make the previously absent content root
                # appear and invalidate every page's absent-dependency record.
                shutil.rmtree(content_root, ignore_errors=True)
        post_registry_stamp = tracked_registry_stamp()
    else:
        prep = {}
        post_registry_stamp = tracked_registry_stamp()
    reasons = []
    if a.strategy == "full":
        reasons.append("explicit_full")
    if external_registry_change:
        reasons.append("tracked_registry_changed_externally")
    if prep.get("needs_full_fallback"):
        reasons.append("prepare_requested_fallback")
    if events and not affected:
        reasons.append("no_exact_targets")
    if changed_shared and events:
        if a.strategy == "targeted" and not has_delete and not any(r.startswith("changed_shared") for r in reasons):
            # targeted mode cannot reconcile shared template invalidation by itself
            pass
        if not any(r.startswith("changed_shared") for r in reasons):
            reasons.append("shared_dependency_changed:" + ",".join(changed_shared))
    if len(affected) != len(set(affected)):
        affected = list(dict.fromkeys(affected))
    if not state.get("shared_fingerprint"):
        if a.strategy == "targeted":
            pass
        else:
            reasons.append("no_trusted_state")
    elif state.get("shared_fingerprint") != fp:
        if not any(r.startswith("changed_shared") for r in reasons):
            reasons.append("shared_dependency_changed")
    if state.get("targeted_since_full", 0) >= a.max_targeted:
        reasons.append("max_targeted_reached")
    if state and time.time() - float(state.get("last_full_epoch", 0)) > a.max_age:
        reasons.append("reconcile_age_reached")
    if a.strategy == "targeted":
        reasons = [r for r in reasons if r not in ("no_trusted_state", "max_targeted_reached")]
    decision = "full" if reasons else "targeted"
    if not a.skip_build:
        if decision == "targeted":
            stages["nift_build"] = run([NIFT, "build", *affected])
        else:
            stages["nift_build"] = run([NIFT, "build"])
        stages["nift_build"]["mode"] = decision
        stages["nift_build"]["targets"] = len(affected) if decision == "targeted" else 0
    # search update only for record changes
    changes_file = ROOT / "generated" / "changes.jsonl"
    if not a.skip_search and events and changes_file.exists() and changes_file.stat().st_size > 0:
        t_s = time.perf_counter()
        import update_search
        sr = update_search.apply(changes_file, ROOT / "generated" / "search-shards", ROOT / "generated" / "search-incremental-report.json")
        stages["search_update"] = {"command": ["in-process", "update_search.apply"], "seconds": round(time.perf_counter() - t_s, 4), "changes": sr.get("changes")}
    # Incremental sitemap update: rewrite only shards containing changed URLs,
    # while page-route shards (small) are rebuilt from the current inventory.
    # Unit/name moves rebuild only the affected unit sitemaps from route inventory.
    moved_units = list((prep or {}).get("route_move_units") or []) if events else []
    has_add_delete = any(op in ("add", "delete") for op in ops)
    if not a.skip_sitemaps and (has_add_delete or moved_units):
        if has_add_delete:
            cmd = [sys.executable, str(ROOT / "scripts" / "build_sitemaps.py")]
            for ep in a.event:
                cmd += ["--event", str(Path(ep).resolve())]
            cmd += ["--pages"]
            stages["sitemaps"] = run(cmd)
        if moved_units:
            cmd = [sys.executable, str(ROOT / "scripts" / "build_sitemaps.py"), "--units", ",".join(moved_units)]
            r = run(cmd)
            if "sitemaps" in stages:
                stages["sitemaps_units"] = r
            else:
                stages["sitemaps"] = r
    # state
    if not a.skip_build:
        state = {
            "strategy": decision, "events": len(events), "affected": len(affected),
            "shared_fingerprint": fp, "invalidation": inv,
            "tracked_registry_stamp": post_registry_stamp,
            "last_success_epoch": time.time(),
            "targeted_since_full": (0 if decision == "full" else int(state.get("targeted_since_full", 0)) + 1),
            "last_full_epoch": (time.time() if decision == "full" else float(state.get("last_full_epoch", time.time()))),
        }
        if not events:
            state["targeted_since_full"] = state.get("targeted_since_full", 0)
        save_state(state)
    total = round(time.perf_counter() - t0, 3)
    report = {
        "mode": MODE, "events": len(events), "ops": sorted(set(ops)), "strategy_requested": a.strategy,
        "decision": decision, "fallback_reasons": reasons, "changed_shared": changed_shared,
        "affected_names": affected, "deleted_names": deleted,
        "targets": len(affected) if decision == "targeted" else 0,
        "seconds": total, "stages": {k: v.get("seconds") for k, v in stages.items()},
        "stage_rss_mib": {k: v.get("max_rss_mib") for k, v in stages.items()},
        "detail": stages,
    }
    Path(a.report_out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.report_out).write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({k: report[k] for k in ("events", "decision", "fallback_reasons", "changed_shared", "targets", "seconds", "stages", "stage_rss_mib")}, indent=2))


if __name__ == "__main__":
    main()
