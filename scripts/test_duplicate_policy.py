#!/usr/bin/env python3
"""Regression test: duplicate raw occurrences are canonicalized deterministically.

Canonical occurrence = first in sorted (unit, filename, line) order. The test
builds a tiny two-unit raw fixture, runs find_duplicates, and checks the
canonical-unit map, skip keys and the update-record iterator skip behaviour.
"""
from __future__ import annotations
import json, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import full_mutations as fm


def rec(rid: str, unit: str, title: str = "") -> dict:
    return {"unitCode": unit, "type": "edanmdm", "title": title or rid,
            "content": {"descriptiveNonRepeating": {"record_ID": rid, "title": {"content": title or rid}}}}


def main() -> int:
    problems = []
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        raw = tmp / "raw" / "metadata" / "edan"
        proj = tmp / "project"
        (raw / "fsg").mkdir(parents=True)
        (raw / "nmaa").mkdir(parents=True)
        (proj / "generated").mkdir(parents=True)
        # Same duplicate id in both units; unit sort puts FSG canonical.
        (raw / "fsg" / "00.txt").write_text(json.dumps(rec("dup1", "FSG")) + "\n" + json.dumps(rec("fsg1", "FSG")) + "\n")
        (raw / "nmaa" / "00.txt").write_text(json.dumps(rec("dup1", "NMAA")) + "\n" + json.dumps(rec("nmaa1", "NMAA")) + "\n")
        out = proj / "generated" / "duplicate-skip.json"
        p = subprocess.run([sys.executable, str(ROOT / "scripts" / "find_duplicates.py"), "--raw", str(raw), "--out", str(out), "--workers", "2", "--tmp", str(tmp / "sorttmp")], text=True, capture_output=True)
        if p.returncode != 0:
            problems.append(f"find_duplicates failed: {p.stderr[-300:]}")
        else:
            skip = json.loads(out.read_text())
            canon = json.loads((proj / "generated" / "duplicate-canonical.json").read_text())
            if canon.get("dup1") != "FSG":
                problems.append(f"canonical dup1={canon.get('dup1')}, expected FSG")
            want_skip = "dup1\x00NMAA\x0000.txt\x001"
            if want_skip not in skip:
                problems.append("non-canonical NMAA duplicate occurrence missing from skip set")
            if "dup1\x00FSG\x0000.txt\x001" in skip:
                problems.append("canonical FSG occurrence incorrectly skipped")
            picked = fm.iter_raw_records(str(raw), 10, skip=fm.load_duplicate_skip(proj))
            ids = [(rid, unit) for _, rid, unit in picked]
            if ("dup1", "NMAA") in ids:
                problems.append("iter_raw_records selected non-canonical NMAA duplicate")
            if ("dup1", "FSG") not in ids:
                problems.append("iter_raw_records did not select canonical FSG duplicate")
            if dict((rid, unit) for _, rid, unit in picked).get("nmaa1") != "NMAA":
                problems.append("unique NMAA record missing or wrong unit")
    print(json.dumps({"ok": not problems, "problems": problems}, indent=2))
    return 0 if not problems else 1


if __name__ == "__main__":
    raise SystemExit(main())
