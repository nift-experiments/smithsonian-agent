#!/usr/bin/env python3
"""Generate compliant, deterministic sharded sitemap files from route inventories.

Base shards are assigned by a stable hash of the route id so that a delete can
rewrite only the shard containing that URL. New URLs are appended to per-unit
delta shards; deleting a URL checks delta shards first and then its stable base
shard. This keeps incremental add/delete publication small without changing the
public URL set or sitemap contract.
"""
from __future__ import annotations
import argparse, gzip, json, os, re, time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ROUTES = ROOT / "generated" / "routes" / "units"
OUT = ROOT / "public"
STATE = ROOT / "generated" / "sitemap-state.json"
BASE = os.environ.get("SITE_BASE", "https://smithsonian-agent.lab.nift.dev").rstrip("/")
MODE = "agent"
MAX = 50000
TARGET = 42000


def esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;").replace("'", "&apos;")


def fnv32a(s: str) -> int:
    h = 2166136261
    for b in s.encode("utf-8"):
        h ^= b
        h = (h * 16777619) & 0xffffffff
    return h


def slugify(s: str) -> str:
    s = str(s).lower().strip()
    out = re.sub(r"[^a-z0-9]+", "-", s).strip("-")
    if not out:
        out = "item"
    if len(out) > 90:
        out = out[:90].strip("-")
    return out


def route_id_url(rid: str, unit: str) -> tuple[str, str]:
    if MODE == "agent":
        name = f"r/{fnv32a(rid) & 0xff:02x}/{rid}"
    else:
        name = f"object/{slugify(unit)}/{rid}"
    return name, "/" + name


def write_sitemap(path: Path, urls: list[str]) -> None:
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("wb") as raw:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw, compresslevel=6, mtime=0) as f:
            f.write(b'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n')
            for u in urls:
                f.write(f"<url><loc>{esc(u)}</loc></url>\n".encode("utf-8"))
            f.write(b"</urlset>\n")
    os.replace(tmp, path)


def read_sitemap(path: Path) -> list[str]:
    urls = []
    if not path.exists():
        return urls
    with gzip.open(path, "rt", encoding="utf-8", errors="replace") as f:
        text = f.read()
    for m in re.finditer(r"<loc>([^<]+)</loc>", text):
        u = m.group(1)
        for a, b in (("&amp;", "&"), ("&lt;", "<"), ("&gt;", ">"), ("&quot;", '"'), ("&apos;", "'")):
            u = u.replace(a, b)
        urls.append(u)
    return urls


def load_routes(path: Path) -> list[tuple[str, str]]:
    out = []
    if not path.exists():
        return out
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                continue
            u = r.get("url") or ""
            if u:
                out.append((str(r.get("id") or u), BASE + u))
    return out


def load_state() -> dict:
    try:
        return json.loads(STATE.read_text())
    except Exception:
        return {"version": 2, "base": BASE, "max_urls": MAX, "target_urls": TARGET, "units": {}, "pages": {}}


def save_state(st: dict) -> None:
    st["version"] = 2
    st["base"] = BASE
    st["max_urls"] = MAX
    st["target_urls"] = TARGET
    tmp = STATE.with_name(STATE.name + ".tmp")
    tmp.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_text(json.dumps(st, indent=2, sort_keys=True) + "\n")
    os.replace(tmp, STATE)


def shard_name(prefix: str, idx: int, delta: bool = False) -> str:
    return f"{prefix}-d{idx:03d}.xml.gz" if delta else f"{prefix}-{idx:03d}.xml.gz"


def full_prefix(kind: str, unit: str = "") -> tuple[str, Path]:
    if kind == "pages":
        return "sitemap-pages", ROUTES / "pages.jsonl"
    return f"sitemap-u-{unit}", ROUTES / f"{unit}.jsonl"


def build_full_kind(st: dict, kind: str, unit: str = "") -> tuple[list[str], int]:
    prefix, route_file = full_prefix(kind, unit)
    entries = load_routes(route_file)
    for old in OUT.glob(prefix + "-*.xml.gz"):
        old.unlink()
    written: list[str] = []
    if not entries:
        return written, 0
    n = max(1, (len(entries) + TARGET - 1) // TARGET)
    buckets = [[] for _ in range(n)]
    for rid, url in entries:
        buckets[fnv32a(rid) % n].append(url)
    for i, b in enumerate(buckets):
        if not b:
            continue
        b.sort()
        name = shard_name(prefix, i + 1)
        write_sitemap(OUT / name, b)
        written.append(name)
    rec = {"n_base": n, "count": len(entries), "base_count": len(entries), "open": [], "next_delta": 0}
    if kind == "pages":
        st["pages"] = rec
    else:
        st.setdefault("units", {})[unit] = rec
    return written, len(entries)


def build_unit(unit: str, written: list[str], st: dict) -> int:
    w, count = build_full_kind(st, "unit", unit)
    written.extend(w)
    return count


def build_pages(written: list[str], st: dict) -> int:
    w, count = build_full_kind(st, "pages")
    written.extend(w)
    return count


def ensure_capacity(st: dict, kind: str, unit: str, prefix: str, rec: dict, need: int) -> dict:
    # ensure there is a delta shard with room
    while need > 0:
        if rec["open"] and rec["open"][-1]["count"] < MAX:
            return rec
        idx = len(rec["open"]) + 1
        rec["open"].append({"name": shard_name(prefix, idx, delta=True), "count": 0})
        need = max(0, need - MAX)
        if len(rec["open"]) > 100000:
            raise SystemExit("too many delta shards")
        # only create one shard per call unless earlier full
        if rec["open"][-1]["count"] < MAX:
            return rec
    return rec


def read_shard_urls(path: Path) -> list[str]:
    return read_sitemap(path)



def _process_shard(args):
    path_s, adds, deletes, sort_result = args
    path = Path(path_s)
    urls = read_sitemap(path) if path.exists() else []
    present = set(urls)
    removed = 0
    for u in deletes:
        if u in present:
            present.discard(u)
            removed += 1
    for u in adds:
        present.add(u)
    out = sorted(present) if sort_result else list(present)
    if out:
        write_sitemap(path, out)
    elif path.exists():
        path.unlink()
    return path_s, len(out), removed


def update_events(st: dict, event_paths: list[str]) -> tuple[list[str], int, int]:
    adds: dict[str, list[tuple[str, str]]] = {}
    deletes: dict[str, list[tuple[str, str]]] = {}
    requested_units: set[str] = set()
    for ep in event_paths:
        try:
            obj = json.loads(Path(ep).read_text())
        except Exception:
            continue
        events = obj if isinstance(obj, list) else [obj]
        for e in events:
            op = str(e.get("op") or "")
            rid = str(e.get("id") or "")
            unit = str(e.get("unit") or "")
            if not rid or not unit or op not in ("add", "delete"):
                continue
            name, url = route_id_url(rid, unit)
            slug = slugify(unit)
            requested_units.add(slug)
            (adds if op == "add" else deletes).setdefault(slug, []).append((name, BASE + url))
    written: list[str] = []
    urls_written = 0
    changed_shards = 0
    jobs: dict[tuple[str, str, str], dict] = {}
    # (slug, kind, shard_name) -> job dict; kind is 'base' or 'open'
    def add_job(slug, kind, name, path, adds_list, deletes_list):
        key = (slug, kind, name)
        j = jobs.get(key)
        if j is None:
            j = {"path": str(path), "adds": [], "deletes": [], "slug": slug, "kind": kind, "name": name, "sort": True}
            jobs[key] = j
        j["adds"].extend(adds_list)
        j["deletes"].extend(deletes_list)
        return j

    for slug in sorted(requested_units):
        prefix = f"sitemap-u-{slug}"
        rec = st.get("units", {}).get(slug)
        unit_adds = adds.get(slug, [])
        unit_deletes = deletes.get(slug, [])
        if not rec or not rec.get("n_base"):
            w, count = build_full_kind(st, "unit", slug)
            written.extend(w); urls_written += count; changed_shards += len(w)
            continue
        n_base = int(rec["n_base"])
        rec.setdefault("open", [])
        rec.setdefault("next_delta", len(rec["open"]))
        # Load open shards once when locating deletions (they are bounded).
        open_sets = {}
        if unit_deletes:
            for ent in rec["open"]:
                p = OUT / ent["name"]
                open_sets[ent["name"]] = set(read_sitemap(p)) if p.exists() else set()
        for rid, url in unit_deletes:
            placed = False
            for ent in rec["open"]:
                sset = open_sets.get(ent["name"])
                if sset and url in sset:
                    sset.discard(url)
                    add_job(slug, "open", ent["name"], OUT / ent["name"], [], [url])
                    placed = True
                    break
            if placed:
                continue
            idx = fnv32a(rid) % n_base
            nm = shard_name(prefix, idx + 1)
            add_job(slug, "base", nm, OUT / nm, [], [url])
        # Assign additions to delta shards with room.
        if unit_adds:
            pending_counts = {e["name"]: int(e.get("count", 0)) for e in rec["open"]}
            for rid, url in unit_adds:
                if not rec["open"] or pending_counts.get(rec["open"][-1]["name"], 0) >= MAX:
                    idx = int(rec.get("next_delta", len(rec["open"]))) + 1
                    rec["next_delta"] = idx
                    nm = shard_name(prefix, idx, delta=True)
                    rec["open"].append({"name": nm, "count": 0})
                    pending_counts[nm] = 0
                ent = rec["open"][-1]
                add_job(slug, "open", ent["name"], OUT / ent["name"], [url], [])
                pending_counts[ent["name"]] = pending_counts.get(ent["name"], 0) + 1
    # Execute shard rewrites (parallel for large batches, sequential for small).
    job_items = list(jobs.items())
    results = {}
    if len(job_items) > 1:
        workers = min(8, os.cpu_count() or 4, len(job_items))
        with ProcessPoolExecutor(max_workers=workers) as ex:
            futs = {ex.submit(_process_shard, (j["path"], sorted(set(j["adds"])), sorted(set(j["deletes"])), True)): key
                    for key, j in job_items}
            from concurrent.futures import as_completed
            for fut in as_completed(futs):
                key = futs[fut]
                results[key] = fut.result()
    else:
        for key, j in job_items:
            results[key] = _process_shard((j["path"], sorted(set(j["adds"])), sorted(set(j["deletes"])), True))
    # Reconcile state from worker results.
    # First subtract base deletions actually removed.
    for (slug, kind, name), (path_s, count, removed) in results.items():
        rec = st.setdefault("units", {}).setdefault(slug, {})
        if kind == "base":
            rec["base_count"] = max(0, int(rec.get("base_count", 0)) - removed)
        out_name = Path(path_s).name
        if kind == "open":
            ent = next((e for e in rec.get("open", []) if e["name"] == out_name), None)
            if ent is not None:
                ent["count"] = count
        elif path_s and OUT and Path(path_s).exists():
            # base shard rewritten
            pass
        if kind == "base":
            # base shards may be removed when empty; nothing to add to index listing here (index uses glob)
            pass
        if count > 0:
            written.append(out_name)
        urls_written += count
        changed_shards += 1
    # Deduplicate written names; index will glob public anyway.
    for slug in sorted(requested_units):
        rec = st.get("units", {}).get(slug)
        if rec and "n_base" in rec:
            rec["count"] = int(rec.get("base_count", 0)) + sum(int(e.get("count", 0)) for e in rec.get("open", []))
    return sorted(set(written)), urls_written, changed_shards

def write_index(st: dict) -> tuple[list[str], int, int]:
    names = sorted(p.name for p in OUT.glob("sitemap-*.xml.gz"))
    idx = OUT / "sitemap-index.xml"
    tmp = idx.with_name(idx.name + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        f.write('<?xml version="1.0" encoding="UTF-8"?>\n<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n')
        for name in names:
            f.write(f"<sitemap><loc>{esc(BASE)}/{esc(name)}</loc></sitemap>\n")
        f.write("</sitemapindex>\n")
    os.replace(tmp, idx)
    robots = OUT / "robots.txt"
    robots.write_text(f"User-agent: *\nDisallow: /api/\nSitemap: {BASE}/sitemap-index.xml\n", encoding="utf-8")
    total_size = sum((OUT / n).stat().st_size for n in names)
    return names, idx.stat().st_size, total_size


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--units", default="")
    ap.add_argument("--pages", action="store_true")
    ap.add_argument("--event", action="append", default=[])
    a = ap.parse_args()
    t0 = time.perf_counter()
    OUT.mkdir(parents=True, exist_ok=True)
    ROUTES.mkdir(parents=True, exist_ok=True)
    st = load_state() if (a.event or a.units or a.pages) else {"units": {}, "pages": {}}
    only_units = [u.strip() for u in a.units.split(",") if u.strip()]
    delta_mode = bool(a.event)
    incremental = bool(only_units) or a.pages or delta_mode
    written: list[str] = []
    urls_written = 0
    changed_shards = 0
    if delta_mode:
        w, n, c = update_events(st, a.event)
        written.extend(w); urls_written += n; changed_shards += c
        if a.pages:
            n2 = build_pages(written, st)
            urls_written += n2; changed_shards += 1
    elif incremental:
        if a.pages:
            urls_written += build_pages(written, st)
        for u in only_units:
            urls_written += build_unit(u, written, st)
    else:
        st = {"version": 2, "base": BASE, "max_urls": MAX, "target_urls": TARGET, "units": {}, "pages": {}}
        for old in OUT.glob("sitemap-*.xml.gz"):
            old.unlink()
        urls_written += build_pages(written, st)
        for f in sorted(ROUTES.glob("*.jsonl")):
            if f.name == "pages.jsonl":
                continue
            urls_written += build_unit(f.stem, written, st)
    # State is authoritative for base shard layout. If a single unit/page rebuild
    # was requested via the legacy flags without an existing state, rebuild full
    # so state and files agree.
    save_state(st)
    names, index_size, total_size = write_index(st)
    report = {
        "base": BASE, "mode": "incremental" if incremental else "full",
        "delta": delta_mode, "events": len(a.event),
        "units": only_units, "pages": bool(a.pages),
        "urls_written": urls_written, "affected_shards": changed_shards,
        "total_urls": urls_written if not incremental else None,
        "sitemap_files": len(names), "index_bytes": index_size,
        "total_bytes": total_size, "seconds": round(time.perf_counter() - t0, 3),
    }
    (ROOT / "generated" / "sitemap-report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
