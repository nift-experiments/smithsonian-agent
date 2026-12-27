#!/usr/bin/env python3
"""Verify search index, sitemaps, internal links and accessibility structure."""
from __future__ import annotations
import argparse, glob, gzip, json, os, random, re, sqlite3, sys, time, urllib.parse
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
MODE = "agent"
BASE = "https://smithsonian.lab.nift.dev" if MODE == "faithful" else "https://smithsonian-agent.lab.nift.dev"
NS = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}


def load_json(path: Path, default=None):
    try:
        return json.loads(path.read_text())
    except Exception:
        return default


def route_counts():
    rec = 0
    pages = 0
    urls = set()
    dup = 0
    for f in sorted((ROOT / "generated" / "routes" / "units").glob("*.jsonl")):
        with f.open() as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                r = json.loads(line)
                u = r.get("url")
                if u:
                    if u in urls:
                        dup += 1
                    urls.add(u)
                if f.name == "pages.jsonl":
                    pages += 1
                else:
                    rec += 1
    return rec, pages, urls, dup


def verify_search() -> dict:
    t0 = time.perf_counter()
    legacy = ROOT / "generated" / "search.sqlite"
    shard_root = ROOT / "generated" / "search-shards"
    sharded = (shard_root / "manifest.json").exists()
    prep = load_json(ROOT / "generated" / "prepare-report.json", {}) or {}
    problems = []
    info = {"architecture": "sharded" if sharded else "single", "database": str(shard_root if sharded else legacy),
            "exists": (shard_root / "manifest.json").exists() if sharded else legacy.exists()}
    if not info["exists"]:
        problems.append("search database missing")
        return {"ok": False, "problems": problems, "info": info, "seconds": round(time.perf_counter() - t0, 3)}
    if MODE == "faithful":
        need = ["id", "url", "unit", "type", "title", "ds", "ot", "sets", "places", "dates", "names", "sci", "topics"]
    else:
        need = ["id", "url", "unit", "type", "title", "sub", "ot", "sets", "places", "topics"]
    def fts_match(conn, fts):
        try:
            return conn.execute("SELECT rowid FROM records_fts WHERE records_fts MATCH ? LIMIT 1", (fts,)).fetchone()
        except sqlite3.OperationalError:
            return None
    if sharded:
        manifest = load_json(shard_root / "manifest.json", {})
        shards = manifest.get("shards", [])
        info["shards"] = len(shards)
        for unit, ui in (manifest.get("units") or {}).items():
            for fn in ui.get("shards", []):
                if not (shard_root / "shards" / fn).exists():
                    problems.append(f"manifest unit {unit} missing sub-shard {fn}")
        info["shard_records_max"] = max((s.get("records", 0) for s in shards), default=0)
        info["database_bytes"] = manifest.get("bytes", 0)
        n = 0
        fts_count = 0
        shard_facet_sums = {}
        ids = set()
        dup_ids = 0
        cols = []
        unit_shard = {}
        for sh in shards:
            p = shard_root / "shards" / sh["file"]
            if not p.exists():
                problems.append(f"missing shard {sh['file']}")
                continue
            conn = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
            rows = conn.execute("SELECT id FROM records").fetchall()
            for (rid,) in rows:
                if rid in ids:
                    dup_ids += 1
                else:
                    ids.add(rid)
            n += len(rows)
            fts_count += conn.execute("SELECT count(*) FROM records_fts").fetchone()[0]
            for fk, fs in conn.execute("SELECT kind, sum(count) FROM facets GROUP BY kind").fetchall():
                shard_facet_sums[fk] = shard_facet_sums.get(fk, 0) + int(fs or 0)
            if not cols:
                cols = [r[1] for r in conn.execute("PRAGMA table_info(records)").fetchall()]
            unit_shard.setdefault(sh["unit"], []).append(p)
            conn.close()
        info["records"] = n
        info["fts_count"] = fts_count
        info["duplicate_ids"] = dup_ids
        if fts_count != n:
            problems.append(f"FTS row count {fts_count} != records {n}")
        expected = int(prep.get("records", 0))
        info["expected_records"] = expected
        if expected and n != expected:
            problems.append(f"search record count {n} != prepared records {expected}")
        if dup_ids:
            problems.append(f"{dup_ids} duplicate search ids")
        fconn = sqlite3.connect(f"file:{shard_root / 'facets.sqlite'}?mode=ro", uri=True)
        facets = {k: v for k, v in fconn.execute("SELECT kind, sum(count) FROM facets GROUP BY kind").fetchall()}
        fconn.close()
        info["facet_sums"] = facets
        info["shard_facet_sums"] = shard_facet_sums
        for fk, fv in facets.items():
            if shard_facet_sums.get(fk, 0) != fv:
                problems.append(f"central facet {fk} sum {fv} != per-shard sum {shard_facet_sums.get(fk, 0)}")
        for fk in ("unit", "type"):
            if shard_facet_sums.get(fk, 0) != n:
                problems.append(f"shard facet {fk} sum {shard_facet_sums.get(fk, 0)} != records {n}")
        if facets.get("unit") != n:
            problems.append(f"unit facet sum {facets.get('unit')} != records {n}")
        if facets.get("type") != n:
            problems.append(f"type facet sum {facets.get('type')} != records {n}")
        sample_ids = []
        routes = sorted((ROOT / "generated" / "routes" / "units").glob("*.jsonl"))
        for f in routes:
            if f.name == "pages.jsonl":
                continue
            with f.open() as fh:
                for i, line in enumerate(fh):
                    if i >= 3:
                        break
                    sample_ids.append(json.loads(line)["id"])
            if len(sample_ids) >= 60:
                break
        tested = hits = 0
        for name in sample_ids[:20]:
            cp = ROOT / "generated" / "data" / "routes" / (name + ".json")
            if not cp.exists():
                continue
            ctx = json.loads(cp.read_text())
            tokens = re.findall(r"[A-Za-z0-9\u00c0-\uffff]{3,}", str(ctx.get("t") or ""))[:2]
            if not tokens:
                continue
            fts = " AND ".join(f'"{t.replace(chr(34), chr(34)*2)}"*' for t in tokens)
            unit = str(ctx.get("u") or "")
            cands = unit_shard.get(unit, [])
            found = False
            for cand in cands:
                if not cand.exists():
                    continue
                conn = sqlite3.connect(f"file:{cand}?mode=ro", uri=True)
                row = fts_match(conn, fts)
                conn.close()
                if row:
                    found = True
                    break
            if cands:
                tested += 1
                if found:
                    hits += 1
        info["sample_fts_queries"] = tested
        info["sample_fts_hits"] = hits
        if tested and hits == 0:
            problems.append("no sample FTS queries returned a hit")
        info["columns"] = cols
    else:
        db = legacy
        conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        n = conn.execute("SELECT count(*) FROM records").fetchone()[0]
        fts_count = conn.execute("SELECT count(*) FROM records_fts").fetchone()[0]
        info["records"] = n
        info["fts_count"] = fts_count
        info["database_bytes"] = db.stat().st_size
        if fts_count != n:
            problems.append(f"FTS row count {fts_count} != records {n}")
        expected = int(prep.get("records", 0))
        info["expected_records"] = expected
        if expected and n != expected:
            problems.append(f"search record count {n} != prepared records {expected}")
        dup_ids = conn.execute("SELECT count(*) - count(DISTINCT id) FROM records").fetchone()[0]
        info["duplicate_ids"] = dup_ids
        if dup_ids:
            problems.append(f"{dup_ids} duplicate search ids")
        facets = {k: v for k, v in conn.execute("SELECT kind, sum(count) FROM facets GROUP BY kind").fetchall()}
        info["facet_sums"] = facets
        info["shard_facet_sums"] = shard_facet_sums
        for fk, fv in facets.items():
            if shard_facet_sums.get(fk, 0) != fv:
                problems.append(f"central facet {fk} sum {fv} != per-shard sum {shard_facet_sums.get(fk, 0)}")
        for fk in ("unit", "type"):
            if shard_facet_sums.get(fk, 0) != n:
                problems.append(f"shard facet {fk} sum {shard_facet_sums.get(fk, 0)} != records {n}")
        if facets.get("unit") != n:
            problems.append(f"unit facet sum {facets.get('unit')} != records {n}")
        if facets.get("type") != n:
            problems.append(f"type facet sum {facets.get('type')} != records {n}")
        sample_ids = []
        for f in sorted((ROOT / "generated" / "routes" / "units").glob("*.jsonl")):
            if f.name == "pages.jsonl":
                continue
            with f.open() as fh:
                for i, line in enumerate(fh):
                    if i >= 3:
                        break
                    sample_ids.append(json.loads(line)["id"])
            if len(sample_ids) >= 60:
                break
        tested = hits = 0
        for name in sample_ids[:20]:
            cp = ROOT / "generated" / "data" / "routes" / (name + ".json")
            if not cp.exists():
                continue
            ctx = json.loads(cp.read_text())
            tokens = re.findall(r"[A-Za-z0-9\u00c0-\uffff]{3,}", str(ctx.get("t") or ""))[:2]
            if not tokens:
                continue
            fts = " AND ".join(f'"{t.replace(chr(34), chr(34)*2)}"*' for t in tokens)
            if fts_match(conn, fts):
                hits += 1
            tested += 1
        info["sample_fts_queries"] = tested
        info["sample_fts_hits"] = hits
        if tested and hits == 0:
            problems.append("no sample FTS queries returned a hit")
        cols = [r[1] for r in conn.execute("PRAGMA table_info(records)").fetchall()]
        info["columns"] = cols
        conn.close()
    for c in need:
        if c not in cols:
            problems.append(f"missing search column {c}")
    return {"ok": not problems, "problems": problems, "info": info, "seconds": round(time.perf_counter() - t0, 3)}

def verify_sitemaps() -> dict:
    import html as htmlmod, re
    t0 = time.perf_counter()
    problems = []
    out = ROOT / "public"
    idx = out / "sitemap-index.xml"
    info = {"base": BASE}
    if not idx.exists():
        return {"ok": False, "problems": ["sitemap-index.xml missing"], "info": info, "seconds": 0}
    idx_text = idx.read_text(errors="replace")
    sitemap_files = []
    for loc in re.findall(r"<loc>(.*?)</loc>", idx_text):
        loc = htmlmod.unescape(loc)
        if loc.startswith(BASE + "/"):
            sitemap_files.append(loc[len(BASE) + 1:])
        else:
            problems.append(f"sitemap loc outside base: {loc}")
    rec, pages, route_urls, route_dup = route_counts()
    expected_urls = {BASE + u for u in route_urls}
    url_set = set()
    total_urls = 0
    dup = 0
    bad_xml = 0
    missing_samples = []
    extra_samples = []
    for name in sitemap_files:
        p = out / name
        if not p.exists():
            problems.append(f"sitemap file missing: {name}")
            continue
        try:
            with gzip.open(p, "rb") as f:
                data = f.read().decode("utf-8", "replace")
        except Exception as e:
            bad_xml += 1
            problems.append(f"invalid sitemap {name}: {e}")
            continue
        if not data.rstrip().endswith("</urlset>"):
            bad_xml += 1
            problems.append(f"incomplete sitemap {name}")
        for loc in re.findall(r"<loc>(.*?)</loc>", data):
            loc = htmlmod.unescape(loc)
            total_urls += 1
            if loc in url_set:
                dup += 1
            else:
                url_set.add(loc)
            if loc not in expected_urls and len(extra_samples) < 2:
                extra_samples.append(loc)
            if not loc.startswith(BASE + "/") and len(problems) < 10:
                problems.append(f"url outside base: {loc}")
    missing_count = len(expected_urls - url_set)
    extra_count = len(url_set - expected_urls)
    info.update({"sitemap_files": len(sitemap_files), "urls": total_urls, "unique_urls": len(url_set),
                 "duplicate_urls": dup, "route_urls": len(route_urls), "route_records": rec,
                 "route_pages": pages, "route_duplicate_urls": route_dup, "bad_xml": bad_xml,
                 "missing_urls": missing_count, "extra_urls": extra_count})
    if missing_count:
        problems.append(f"{missing_count} routes missing from sitemaps")
    if extra_count:
        problems.append(f"{extra_count} sitemap URLs not in route inventory, e.g. {extra_samples}")
    if dup:
        problems.append(f"{dup} duplicate sitemap URLs")
    sample = sorted(url_set)[:20] + sorted(url_set)[-20:]
    missing_files = 0
    for u in sample:
        rel = urllib.parse.unquote(u[len(BASE):])
        if rel == "/" or rel == "":
            p = out / "index.html"
        else:
            p = out / rel.lstrip("/")
            if not p.exists():
                p = Path(str(p) + ".html")
        if not p.exists():
            missing_files += 1
            problems.append(f"sitemap URL has no output file: {rel}")
    info["sample_url_file_checks"] = len(sample)
    info["sample_url_missing_files"] = missing_files
    return {"ok": not problems, "problems": problems[:20], "info": info, "seconds": round(time.perf_counter() - t0, 3)}


def verify_a11y() -> dict:
    t0 = time.perf_counter()
    problems = []
    out = ROOT / "public"
    pages = [out / "index.html", out / "search.html", out / "about.html", out / "rights.html", out / "developers.html"]
    if MODE == "faithful":
        pages.append(out / "institutions.html")
    else:
        pages.append(out / "u.html")
    # sample record pages deterministic from routes
    recs = []
    for f in sorted((ROOT / "generated" / "routes" / "units").glob("*.jsonl")):
        if f.name == "pages.jsonl":
            continue
        with f.open() as fh:
            for i, line in enumerate(fh):
                if i >= 4:
                    break
                recs.append(json.loads(line)["id"])
        if len(recs) >= 120:
            break
    for name in recs[:60]:
        pages.append(out / (name + ".html"))
    checked = 0
    for p in pages:
        if not p.exists():
            problems.append(f"page missing: {p.relative_to(out)}")
            continue
        h = p.read_text(errors="replace")
        checked += 1
        rel = str(p.relative_to(out))
        if 'lang="en"' not in h:
            problems.append(f"{rel}: missing lang")
        if 'name="viewport"' not in h:
            problems.append(f"{rel}: missing viewport")
        if "<h1" not in h:
            problems.append(f"{rel}: missing h1")
        if 'class="skip"' not in h and 'Skip to content' not in h:
            problems.append(f"{rel}: missing skip link")
        if "<img" in h:
            problems.append(f"{rel}: img element present")
        if re.search(r'<script[^>]+src="https?://', h):
            problems.append(f"{rel}: remote script")
        if re.search(r'<iframe|<object|<embed', h, re.I):
            problems.append(f"{rel}: embedded object")
        if rel.startswith(("object/", "r/")):
            if "Unofficial" not in h and "unofficial" not in h:
                problems.append(f"{rel}: unofficial disclaimer missing")
            if "not affiliated" not in h.lower() and "not an official" not in h.lower():
                problems.append(f"{rel}: affiliation disclaimer missing")
            if "metadata" not in h.lower() or "licen" not in h.lower():
                problems.append(f"{rel}: rights/licence notice missing")
        # duplicate ids
        ids = re.findall(r'\sid="([^"]+)"', h)
        if len(ids) != len(set(ids)):
            problems.append(f"{rel}: duplicate element ids")
    return {"ok": not problems, "problems": problems[:30], "info": {"pages_checked": checked}, "seconds": round(time.perf_counter() - t0, 3)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--search", action="store_true")
    ap.add_argument("--sitemaps", action="store_true")
    ap.add_argument("--a11y", action="store_true")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--out", default=str(ROOT / "generated" / "verify-support-report.json"))
    a = ap.parse_args()
    do_all = a.all or not (a.search or a.sitemaps or a.a11y)
    report = {"mode": MODE, "checks": {}}
    ok = True
    for name, fn, enabled in [("search", verify_search, do_all or a.search), ("sitemaps", verify_sitemaps, do_all or a.sitemaps), ("a11y", verify_a11y, do_all or a.a11y)]:
        if not enabled:
            continue
        r = fn()
        report["checks"][name] = r
        ok = ok and r["ok"]
    report["ok"] = ok
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"ok": ok, "checks": {k: {"ok": v["ok"], "problems": v["problems"][:5]} for k, v in report["checks"].items()}}, indent=2))
    if not ok:
        sys.exit(1)


if __name__ == "__main__":
    main()
