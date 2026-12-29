#!/usr/bin/env python3
"""Regression test: incremental search updates move rows/facets across unit shards."""
from __future__ import annotations
import json, sqlite3, sys, tempfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_search
import update_search


def payload(ident: str, unit: str, marker: str = "") -> dict:
    if getattr(build_search, "MODE", "") == "agent":
        return {"id": ident, "url": "/r/00/" + ident, "u": unit, "ty": "edanmdm", "t": "Title " + ident + " " + marker,
                "sub": "Sub", "ot": ["Object"], "sets": [], "places": [], "topics": [], "text": "text " + ident}
    return {"id": ident, "url": "/object/" + unit.lower() + "/" + ident, "u": unit, "ty": "edanmdm",
            "t": "Title " + ident + " " + marker, "ds": "Desc", "ot": ["Object"], "sets": [], "places": [],
            "dates": "", "names": "", "sci": "", "topics": [], "text": "text " + ident}


def make_root(tmp: Path) -> Path:
    root = tmp / "search-shards"
    (root / "shards").mkdir(parents=True)
    manifest = {"units": {u: {"shards": [f"{u}.sqlite"], "parts": 1, "assignment": "crc32(id)%parts"} for u in ("FSG", "NMAA")}}
    (root / "manifest.json").write_text(json.dumps(manifest))
    for u in ("FSG", "NMAA"):
        con = sqlite3.connect(root / "shards" / f"{u}.sqlite")
        build_search.create_schema(con)
        con.commit(); con.close()
    return root


def run_changes(root: Path, changes: list[dict], tmp: Path, tag: str) -> dict:
    cp = tmp / f"{tag}.jsonl"
    cp.write_text("".join(json.dumps(c) + "\n" for c in changes))
    return update_search.apply(cp, root)


def counts(root: Path):
    out = {}
    for u in ("FSG", "NMAA"):
        con = sqlite3.connect(root / "shards" / f"{u}.sqlite")
        n = con.execute("SELECT count(*) FROM records").fetchone()[0]
        ids = [r[0] for r in con.execute("SELECT id FROM records ORDER BY id")]
        facets = {k: v for k, v in con.execute("SELECT kind, sum(count) FROM facets GROUP BY kind")}
        con.close()
        out[u] = {"records": n, "ids": ids, "facets": facets}
    return out


def main() -> int:
    problems = []
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td); root = make_root(tmp)
        ident = "r/ab/test_record"
        run_changes(root, [{"op": "add", "id": ident, "unit": "FSG", "new": payload(ident, "FSG")}], tmp, "add")
        c = counts(root)
        if c["FSG"]["records"] != 1 or c["NMAA"]["records"] != 0: problems.append(f"initial add counts {c}")
        # Move FSG -> NMAA in an update.
        run_changes(root, [{"op": "update", "id": ident, "unit": "FSG", "old_unit": "FSG",
                            "old": payload(ident, "FSG"), "new": payload(ident, "NMAA", "moved")}], tmp, "move")
        c = counts(root)
        if c["FSG"]["records"] != 0 or c["NMAA"]["records"] != 1: problems.append(f"after move counts {c}")
        if c["NMAA"]["facets"].get("unit") != 1 or c["NMAA"]["facets"].get("type") != 1:
            problems.append(f"after move NMAA facets {c['NMAA']['facets']}")
        if any(v for v in c["FSG"]["facets"].values()): problems.append(f"after move FSG facets not empty {c['FSG']['facets']}")
        # Restore NMAA -> FSG.
        run_changes(root, [{"op": "update", "id": ident, "unit": "FSG", "old_unit": "NMAA",
                            "old": payload(ident, "NMAA", "moved"), "new": payload(ident, "FSG")}], tmp, "restore")
        c = counts(root)
        if c["FSG"]["records"] != 1 or c["NMAA"]["records"] != 0: problems.append(f"after restore counts {c}")
        if c["FSG"]["facets"].get("unit") != 1 or c["FSG"]["facets"].get("type") != 1:
            problems.append(f"after restore FSG facets {c['FSG']['facets']}")
        # Re-applying the same add (interrupted batch retry) must be idempotent.
        run_changes(root, [{"op": "add", "id": ident, "unit": "FSG", "new": payload(ident, "FSG")}], tmp, "retry-add")
        c = counts(root)
        if c["FSG"]["records"] != 1 or c["NMAA"]["records"] != 0:
            problems.append(f"retried add produced duplicate/orphan rows {c}")
        if c["FSG"]["facets"].get("unit") != 1:
            problems.append(f"retried add double-counted facets {c['FSG']['facets']}")
        # Delete absent ghost from FSG must not create negative facets or remove row.
        run_changes(root, [{"op": "delete", "id": "ghost", "unit": "FSG"}], tmp, "ghost")
        c = counts(root)
        if c["FSG"]["records"] != 1 or any(v < 0 for v in c["FSG"]["facets"].values()):
            problems.append(f"ghost delete affected state {c}")
        # Delete the real row twice: the retry must not underflow facets.
        run_changes(root, [{"op": "delete", "id": ident, "unit": "FSG"}], tmp, "delete")
        run_changes(root, [{"op": "delete", "id": ident, "unit": "FSG"}], tmp, "delete-retry")
        c = counts(root)
        if c["FSG"]["records"] != 0 or any(v for v in c["FSG"]["facets"].values()):
            problems.append(f"delete/retry left rows or facets {c}")
    print(json.dumps({"ok": not problems, "mode": getattr(build_search, "MODE", ""), "problems": problems}, indent=2))
    return 0 if not problems else 1


if __name__ == "__main__":
    raise SystemExit(main())
