#!/usr/bin/env python3
"""Find duplicate Smithsonian record identifiers and write deterministic skip keys.

Canonical occurrence is the first in sorted (unit, filename, line) order.
Skip keys use the form rid\\x00UNIT\\x00basename\\x00line (1-based), consumed by
the Go preparation engine so each unique record identifier is published once.
Uses an external sort to stay memory-bounded at full Smithsonian scale.
"""
from __future__ import annotations
import argparse, concurrent.futures, glob, json, os, re, shutil, subprocess, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAT = re.compile(rb'"record_ID"\s*:\s*"([^"]+)"|"record_id"\s*:\s*"([^"]+)"')


def extract(path: str, tmpdir: str, idx: int) -> str:
    unit = os.path.basename(os.path.dirname(path)).upper()
    base = os.path.basename(path)
    out = os.path.join(tmpdir, f"part-{idx:05d}.tsv")
    with open(path, "rb") as f, open(out, "w", encoding="utf-8") as o:
        for ln, line in enumerate(f, 1):
            if b"record_ID" not in line and b"record_id" not in line:
                continue
            rid = ""
            for m in PAT.finditer(line):
                rid = (m.group(1) or m.group(2) or b"").decode("utf-8", "replace")
                if rid:
                    break
            if rid:
                o.write(f"{rid}\t{unit.lower()}\t{base}\t{ln}\t{unit}\n")
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default=os.environ.get("SMITHSONIAN_RAW", "/data/raw/metadata/edan"))
    ap.add_argument("--out", default=str(ROOT / "generated" / "duplicate-skip.json"))
    ap.add_argument("--workers", type=int, default=min(8, os.cpu_count() or 4))
    ap.add_argument("--tmp", default=os.environ.get("SMITHSONIAN_SORT_TMP", "/data/tmp"))
    a = ap.parse_args()
    t0 = time.perf_counter()
    files = sorted(f for f in glob.glob(os.path.join(a.raw, "*", "*.txt")) if os.path.basename(f) != "index.txt")
    if not files:
        raise SystemExit(f"no raw files under {a.raw}")
    Path(a.tmp).mkdir(parents=True, exist_ok=True)
    tmpdir = tempfile.mkdtemp(prefix="smithsonian-dups-", dir=a.tmp)
    parts = []
    try:
        with concurrent.futures.ProcessPoolExecutor(max_workers=a.workers) as ex:
            futs = [ex.submit(extract, f, tmpdir, i) for i, f in enumerate(files)]
            for i, fut in enumerate(concurrent.futures.as_completed(futs), 1):
                parts.append(fut.result())
                if i % 2000 == 0:
                    print(f"extracted {i}/{len(files)} files", flush=True)
        parts.sort()
        merged = os.path.join(tmpdir, "all.tsv")
        with open(merged, "wb") as out:
            for p in parts:
                with open(p, "rb") as f:
                    shutil.copyfileobj(f, out, 1 << 20)
        sorted_path = os.path.join(tmpdir, "sorted.tsv")
        env = dict(os.environ)
        env["LC_ALL"] = "C"
        with open(merged, "rb") as src, open(sorted_path, "wb") as dst:
            subprocess.run(["sort", "-S", "2G", "-T", a.tmp, "--parallel=4", "-t", "\t", "-k1,1", "-k2,2", "-k3,3", "-k4,4n"], stdin=src, stdout=dst, check=True, env=env)
        skip = {}
        canonical = {}
        dups = 0
        total = 0
        current = None
        current_unit = ""
        first = True
        with open(sorted_path, encoding="utf-8") as f:
            for line in f:
                parts_ = line.rstrip("\n").split("\t")
                if len(parts_) != 5:
                    continue
                rid, _unit_l, base, ln, unit = parts_
                total += 1
                if rid != current:
                    current = rid
                    current_unit = unit
                    first = True
                    continue
                if first:
                    first = False
                    dups += 1
                    canonical[rid] = current_unit
                skip[f"{rid}\x00{unit}\x00{base}\x00{ln}"] = True
        out_path = Path(a.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(skip, separators=(",", ":"), sort_keys=True))
        canon_path = out_path.parent / "duplicate-canonical.json"
        canon_path.write_text(json.dumps(canonical, separators=(",", ":"), sort_keys=True))
        report = {"files": len(files), "occurrences": total, "duplicate_ids": dups, "skip_entries": len(skip), "canonical_units": len(canonical), "seconds": round(time.perf_counter() - t0, 3), "raw": a.raw}
        out_path.with_suffix(".report.json").write_text(json.dumps(report, indent=2) + "\n")
        print(json.dumps(report, indent=2), flush=True)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    main()
