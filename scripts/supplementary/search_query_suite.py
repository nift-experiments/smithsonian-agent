#!/usr/bin/env python3
"""Deterministic HTTP query suite for Smithsonian search diagnostics."""
from __future__ import annotations
import json, random
from pathlib import Path

COMMON = [
    ("common_specimen", {"q": "specimen"}),
    ("common_portrait", {"q": "portrait"}),
    ("common_photograph", {"q": "photograph"}),
    ("common_smithsonian", {"q": "smithsonian"}),
    ("multi_blue_whale", {"q": "blue whale"}),
    ("multi_civil_war", {"q": "civil war"}),
    ("multi_native_american", {"q": "native american"}),
    ("uncommon_okapi", {"q": "okapi"}),
    ("uncommon_coelacanth", {"q": "coelacanth"}),
    ("zero_zzzz", {"q": "zzzznotfoundxyz"}),
    ("broad_page2", {"q": "specimen", "page": "2"}),
    ("broad_page10", {"q": "specimen", "page": "10"}),
    ("broad_per_page50", {"q": "specimen", "per_page": "50"}),
]

def build_queries(project: Path) -> list[dict]:
    out = [{"name": n, "params": p, "kind": n.split("_")[0]} for n, p in COMMON]
    routes = [f for f in sorted((Path(project) / "generated" / "routes" / "units").glob("*.jsonl")) if f.name != "pages.jsonl"]
    sample_ids = []
    if routes:
        step = max(1, len(routes) // 12)
        for f in routes[::step]:
            with f.open(encoding="utf-8") as fh:
                for i, line in enumerate(fh):
                    if i >= 3:
                        break
                    try:
                        r = json.loads(line)
                    except Exception:
                        continue
                    rid = str(r.get("id") or "")
                    if rid and rid not in sample_ids:
                        sample_ids.append(rid)
                        break
            if len(sample_ids) >= 12:
                break
    # deterministic diverse sample of route/row ids; route suffix is raw record id
    for i, rid in enumerate(sample_ids[:8]):
        raw = rid.rsplit("/", 1)[-1]
        out.append({"name": f"exact_identifier_{i}", "params": {"q": raw}, "kind": "exact"})
    for i, rid in enumerate(sample_ids[:8]):
        raw = rid.rsplit("/", 1)[-1]
        out.append({"name": f"identifier_page_{i}", "params": {"q": raw, "page": "1", "per_page": "10"}, "kind": "exact_page"})
    # titles from contexts corresponding to route names
    got = 0
    for rid in sample_ids:
        cp = Path(project) / "generated" / "data" / "routes" / (rid + ".json")
        if not cp.exists():
            continue
        try:
            ctx = json.loads(cp.read_text())
        except Exception:
            continue
        title = str(ctx.get("t") or "").strip()
        words = [w for w in title.replace("/", " ").split() if len(w) >= 3][:2]
        if words and got < 8:
            out.append({"name": f"title_{got}", "params": {"q": " ".join(words)}, "kind": "title"})
            got += 1
    # filters; use deterministic unit/type values
    out += [
        {"name": "filter_unit_botany", "params": {"unit": "NMNHBOTANY"}, "kind": "filter"},
        {"name": "filter_type_component", "params": {"type": "ead_component"}, "kind": "filter"},
        {"name": "filter_unit_botany_specimen", "params": {"unit": "NMNHBOTANY", "q": "specimen"}, "kind": "filtered_q"},
        {"name": "filter_type_portrait_obj", "params": {"type": "edanmdm", "q": "portrait"}, "kind": "filtered_q"},
        {"name": "filter_underscore_unit", "params": {"unit": "SLA_SRO"}, "kind": "filter"},
        {"name": "filter_underscore_unit_q", "params": {"unit": "SLA_SRO", "q": "photograph"}, "kind": "filtered_q"},
    ]
    return out

MIXED_NAMES = ["title_1", "title_3", "exact_identifier_0", "exact_identifier_4", "identifier_page_0",
               "multi_blue_whale", "multi_civil_war", "uncommon_okapi", "zero_zzzz", "common_portrait",
               "filter_unit_botany", "filter_type_component", "filter_unit_botany_specimen",
               "filter_underscore_unit", "filter_underscore_unit_q", "broad_page2"]
BROAD_NAMES = ["common_specimen", "common_smithsonian", "common_photograph", "broad_page2", "broad_page10", "broad_per_page50"]

def select_queries(project: Path, name: str = "mixed") -> list[dict]:
    qs = build_queries(project)
    wanted = set(BROAD_NAMES if name == "broad" else MIXED_NAMES)
    out = [q for q in qs if q["name"] in wanted]
    return out or qs

if __name__ == "__main__":
    import argparse
    ap=argparse.ArgumentParser(); ap.add_argument('--project', type=Path, required=True); a=ap.parse_args()
    qs=build_queries(a.project)
    print(json.dumps(qs, indent=2))
