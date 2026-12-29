#!/usr/bin/env python3
"""Regression test for search facet accounting on absent/ghost rows.

The v4.23 campaign found that delete/update events for rows not stored in a
search shard could decrement facet counters from the event payload. Facet
deltas must come only from rows actually present in (or inserted into) the
shard. This test exercises both the faithful and agent SQLite record schemas
through the project's own build_search/update_search modules.
"""
from __future__ import annotations
import importlib, json, sqlite3, sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_search
import update_search


def payload(rid: str, unit: str = "AAA") -> dict:
    if build_search.MODE == "agent":
        return {"id": rid, "url": "/r/00/" + rid, "u": unit, "ty": "edanmdm", "t": "Title " + rid,
                "sub": "Subtitle", "ot": ["Object"], "sets": ["Set A"], "places": ["Place"], "topics": ["Topic"],
                "text": "text " + rid}
    return {"id": rid, "url": "/object/aaa/" + rid, "u": unit, "ty": "edanmdm", "t": "Title " + rid,
            "ds": "Description", "ot": ["Object"], "sets": ["Set A"], "places": ["Place"],
            "dates": "1900", "names": "Name", "sci": "SciName", "topics": ["Topic"], "text": "text " + rid}


def main() -> int:
    conn = sqlite3.connect(":memory:")
    build_search.create_schema(conn)
    deltas = {k: Counter() for k in update_search.FACET_KINDS}
    next_rid = [0]
    # Insert a real row (as would occur on add).
    ch_add = {"op": "add", "id": "real.1", "unit": "AAA", "new": payload("real.1")}
    update_search.apply_change(conn, next_rid, ch_add, deltas)
    update_search.apply_facets(conn, deltas)
    # Ghost delete: payload claims facets/unit, but the row is not in this shard.
    ghost_deltas = {k: Counter() for k in update_search.FACET_KINDS}
    ch_ghost = {"op": "delete", "id": "ghost.1", "unit": "AAA", "old": payload("ghost.1")}
    update_search.apply_change(conn, next_rid, ch_ghost, ghost_deltas)
    update_search.apply_facets(conn, ghost_deltas)
    records = conn.execute("SELECT count(*) FROM records").fetchone()[0]
    facets = {k: v for k, v in conn.execute("SELECT kind, sum(count) FROM facets GROUP BY kind").fetchall()}
    problems = []
    if records != 1:
        problems.append(f"records={records}, expected 1")
    for kind in ("unit", "type"):
        if facets.get(kind) != records:
            problems.append(f"facet {kind}={facets.get(kind)}, expected {records}")
    if facets.get("ot") != 1:
        problems.append(f"facet ot={facets.get('ot')}, expected 1")
    if any(v < 0 for v in facets.values()):
        problems.append(f"negative facet counts: {facets}")
    report = {"ok": not problems, "mode": build_search.MODE, "records": records, "facets": facets,
              "ghost_deltas": {k: dict(v) for k, v in ghost_deltas.items() if v}, "problems": problems}
    print(json.dumps(report, indent=2))
    return 0 if not problems else 1


if __name__ == "__main__":
    raise SystemExit(main())
