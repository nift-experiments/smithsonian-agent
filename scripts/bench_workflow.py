#!/usr/bin/env python3
"""Demonstrate a realistic agent development loop with native targeted builds."""
from __future__ import annotations
import argparse, copy, json, os, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODE = "agent"
NIFT = os.environ.get("NIFT_BIN", "/root/bin/nift")


def run(cmd, cwd, env=None):
    e = dict(os.environ); e["NIFT_BIN"] = NIFT
    if env: e.update(env)
    t = time.perf_counter()
    p = subprocess.run(cmd, cwd=cwd, text=True, capture_output=True, env=e)
    return {"cmd": cmd, "rc": p.returncode, "seconds": round(time.perf_counter() - t, 4), "stdout_tail": p.stdout[-500:], "stderr_tail": p.stderr[-500:]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", default=str(ROOT))
    ap.add_argument("--raw", default="/data/raw/metadata/edan")
    ap.add_argument("--out", default="")
    ap.add_argument("--skip-gate", action="store_true")
    a = ap.parse_args()
    project = Path(a.project).resolve()
    out = Path(a.out) if a.out else project / "generated" / "bench-workflow.json"
    # pick a real record from a raw file
    rec = None
    for p in sorted(Path(a.raw).glob("*/00.txt")):
        with p.open(errors="replace") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except Exception:
                    continue
                c = r.get("content", {})
                dnr = c.get("descriptiveNonRepeating", {}) if isinstance(c, dict) else {}
                if r.get("type") == "edanmdm" and dnr.get("record_ID"):
                    rec = r
                    break
        if rec: break
    if rec is None:
        raise SystemExit("no raw record")
    rid = rec["content"]["descriptiveNonRepeating"]["record_ID"]
    unit = str(rec.get("unitCode") or "").upper()
    if MODE == "faithful":
        import re
        name = "object/" + (re.sub(r"[^a-z0-9]+", "-", unit.lower()).strip("-") or "item") + "/" + rid
    else:
        h = 2166136261
        for b in rid.encode():
            h ^= b; h = (h * 16777619) & 0xffffffff
        name = f"r/{h & 0xff:02x}/{rid}"
    evdir = project / "generated" / "workflow-events"
    evdir.mkdir(parents=True, exist_ok=True)
    res = {"mode": MODE, "target": name, "rid": rid, "unit": unit, "steps": []}

    def event(marker):
        r = copy.deepcopy(rec)
        if marker:
            c = r.setdefault("content", {})
            c.setdefault("freetext", {})["workflowNote"] = [{"label": "Workflow note", "content": marker}]
            r["title"] = str(r.get("title") or "") + " " + marker
            dnr = c.get("descriptiveNonRepeating")
            if isinstance(dnr, dict) and isinstance(dnr.get("title"), dict):
                dnr["title"]["content"] = str(dnr["title"].get("content") or "") + " " + marker
            c["title"] = str(c.get("title") or "") + " " + marker
        p = evdir / (f"ev-{marker or 'original'}.json")
        p.write_text(json.dumps([{"op": "update", "id": rid, "unit": unit, "record": r}]))
        return p

    def inc(marker, label):
        p = event(marker)
        rep = project / "generated" / f"workflow-{label}.json"
        r = run([sys.executable, str(project / "scripts" / "incremental.py"), "--event", str(p), "--report-out", str(rep)], project, env={"SMITHSONIAN_RAW": a.raw})
        data = json.loads(rep.read_text()) if rep.exists() else {}
        html = (project / "public" / (name + ".html")).read_text(errors="replace") if (project / "public" / (name + ".html")).exists() else ""
        return r, data, html

    # step 1 inspect source and templates
    t0 = time.perf_counter()
    ctx = (project / "generated" / "data" / "routes" / (name + ".json")).read_text()[:4000]
    tpl = (project / "templates" / ("record.html" if MODE == "agent" else "partials/record_body.html")).read_text()
    res["steps"].append({"step": "inspect source context and template", "seconds": round(time.perf_counter() - t0, 4), "context_chars_read": len(ctx), "template_chars_read": len(tpl)})
    # step 2 edit record and targeted build (iteration 1)
    r, data, html = inc("AGENT-WORKFLOW-ITER-1", "iter1")
    res["steps"].append({"step": "edit record + incremental targeted build (iteration 1)", "wall_s": r["seconds"], "decision": data.get("decision"), "targets": data.get("targets"), "stages": data.get("stages"), "marker_present": "AGENT-WORKFLOW-ITER-1" in html, "inspect_chars": len(html)})
    # step 3 correct marker (iteration 2)
    r2, data2, html2 = inc("AGENT-WORKFLOW-ITER-2", "iter2")
    res["steps"].append({"step": "correct record + incremental targeted build (iteration 2)", "wall_s": r2["seconds"], "decision": data2.get("decision"), "targets": data2.get("targets"), "stages": data2.get("stages"), "marker_present": "AGENT-WORKFLOW-ITER-2" in html2 and "AGENT-WORKFLOW-ITER-1" not in html2})
    # step 4 revert and targeted build
    r3, data3, html3 = inc(None, "revert")
    res["steps"].append({"step": "revert record + targeted build", "wall_s": r3["seconds"], "decision": data3.get("decision"), "targets": data3.get("targets"), "marker_absent": "AGENT-WORKFLOW" not in html3})
    # step 5 broader incremental gate (global no-op)
    if not a.skip_gate:
        gate = run([NIFT, "build"], project)
        res["steps"].append({"step": "broader incremental verification gate (global nift build)", "wall_s": gate["seconds"], "rc": gate["rc"]})
    else:
        res["steps"].append({"step": "broader incremental verification gate (measured separately as global no-op)", "wall_s": None, "rc": None})
    res["total_iteration_wait_s"] = round(sum((s.get("wall_s") or s.get("seconds") or 0) for s in res["steps"]), 3)
    res["note"] = "Targeted feedback updates only requested pages; global incremental build is the deployment readiness gate. No token-savings or live-agent productivity claim is made."
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, indent=2) + "\n")
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
