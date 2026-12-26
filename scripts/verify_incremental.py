#!/usr/bin/env python3
"""Fixture suite: clean vs incremental correctness, invalidation, recovery, escaping."""
from __future__ import annotations
import argparse, copy, hashlib, json, os, shutil, sqlite3, subprocess, sys, tempfile, time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
MODE = "agent"
NIFT = os.environ.get("NIFT_BIN", "/root/bin/nift")
RAW = os.environ.get("SMITHSONIAN_RAW", "/data/raw/metadata/edan")


def sha_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def manifest(root: Path) -> dict:
    out = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            out[str(p.relative_to(root))] = sha_bytes(p.read_bytes())
    return out


def run(cmd: list[str], cwd: Path, env=None, check=True, timeout=600):
    e = dict(os.environ)
    e["NIFT_BIN"] = NIFT
    if env:
        e.update(env)
    t = time.perf_counter()
    p = subprocess.run(cmd, cwd=cwd, text=True, capture_output=True, env=e, timeout=timeout)
    rec = {"cmd": cmd, "rc": p.returncode, "seconds": round(time.perf_counter() - t, 3), "stdout": p.stdout[-800:], "stderr": p.stderr[-800:]}
    if check and p.returncode != 0:
        sys.stderr.write(p.stdout[-2000:] + "\n" + p.stderr[-2000:] + "\n")
        raise SystemExit(f"command failed ({p.returncode}): {' '.join(cmd)}")
    return rec


def search_path(proj: Path) -> Path:
    shard_root = proj / "generated" / "search-shards"
    if (shard_root / "manifest.json").exists():
        return shard_root
    return proj / "generated" / "search.sqlite"


def search_conns(path: Path):
    if path.is_dir():
        manifest = json.loads((path / "manifest.json").read_text())
        for sh in manifest["shards"]:
            yield sqlite3.connect(f"file:{path / 'shards' / sh['file']}?mode=ro", uri=True)
    else:
        yield sqlite3.connect(path)


def search_fts_count(proj: Path, query: str) -> int:
    n = 0
    for conn in search_conns(search_path(proj)):
        try:
            n += conn.execute("SELECT count(*) FROM records_fts WHERE records_fts MATCH ?", (query,)).fetchone()[0]
        except sqlite3.OperationalError:
            pass
        conn.close()
    return n


def search_id_count(proj: Path, rec_id: str) -> int:
    n = 0
    for conn in search_conns(search_path(proj)):
        n += conn.execute("SELECT count(*) FROM records WHERE id=?", (rec_id,)).fetchone()[0]
        conn.close()
    return n


def dump_search(db: Path):
    if db.is_dir():
        rows = []
        facets = {}
        fts_count = 0
        manifest = json.loads((db / "manifest.json").read_text())
        for sh in manifest["shards"]:
            conn = sqlite3.connect(f"file:{db / 'shards' / sh['file']}?mode=ro", uri=True)
            if MODE == "faithful":
                cols = ["id", "url", "unit", "type", "title", "ds", "ot", "sets", "places", "dates", "names", "sci", "topics"]
            else:
                cols = ["id", "url", "unit", "type", "title", "sub", "ot", "sets", "places", "topics"]
            rows.extend(conn.execute("SELECT " + ",".join(cols) + " FROM records ORDER BY id").fetchall())
            for k, v, c in conn.execute("SELECT kind, value, count FROM facets").fetchall():
                facets[(k, v)] = facets.get((k, v), 0) + c
            fts_count += conn.execute("SELECT count(*) FROM records_fts").fetchone()[0]
            conn.close()
        rows.sort(key=lambda r: r[0])
        facet_list = sorted((k, v, c) for (k, v), c in facets.items() if c)
        return {"rows": rows, "facets": facet_list, "fts_count": fts_count}
    conn = sqlite3.connect(db)
    if MODE == "faithful":
        cols = ["id", "url", "unit", "type", "title", "ds", "ot", "sets", "places", "dates", "names", "sci", "topics"]
    else:
        cols = ["id", "url", "unit", "type", "title", "sub", "ot", "sets", "places", "topics"]
    rows = conn.execute("SELECT " + ",".join(cols) + " FROM records ORDER BY id").fetchall()
    facets = conn.execute("SELECT kind, value, count FROM facets ORDER BY kind, value").fetchall()
    fts_count = conn.execute("SELECT count(*) FROM records_fts").fetchone()[0]
    conn.close()
    return {"rows": rows, "facets": facets, "fts_count": fts_count}
def slugify(s: str) -> str:
    import re
    s = re.sub(r"[^a-z0-9]+", "-", str(s).lower()).strip("-")
    return s or "item"


def route_name(rid: str, unit: str = "") -> str:
    if MODE == "faithful":
        return f"object/{slugify(unit)}/{rid}"
    h = 2166136261
    for b in rid.encode("utf-8"):
        h ^= b
        h = (h * 16777619) & 0xffffffff
    return f"r/{h & 0xff:02x}/{rid}"


def pick_fixture_records(count=60):
    out = []
    units = ["saam", "nmah", "npg", "aaa", "naa", "nmnhbotany", "sil"]
    per = max(3, count // len(units))
    for u in units:
        p = Path(RAW) / u / "00.txt"
        if not p.exists():
            continue
        got = 0
        with p.open(encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except Exception:
                    continue
                out.append(r)
                got += 1
                if got >= per:
                    break
    return out


def rid_of(r):
    c = r.get("content", {})
    dnr = c.get("descriptiveNonRepeating", {}) if isinstance(c, dict) else {}
    return dnr.get("record_ID") or c.get("record_id") or c.get("id") or r.get("id")


def unit_of(rec):
    return str(rec.get("unitCode") or "").upper()


def make_event(op, rec, rid=None, unit=None, marker=None):
    r = copy.deepcopy(rec) if rec is not None else None
    if r is not None and marker:
        c = r.setdefault("content", {})
        ft = c.setdefault("freetext", {})
        ft["fixtureMarker"] = [{"label": "Fixture marker", "content": marker}]
        r["title"] = str(r.get("title") or "Record") + " " + marker
        dnr = c.get("descriptiveNonRepeating")
        if isinstance(dnr, dict) and isinstance(dnr.get("title"), dict):
            dnr["title"]["content"] = str(dnr["title"].get("content") or "") + " " + marker
        c["title"] = str(c.get("title") or "") + " " + marker
    if rid is None and r is not None:
        rid = rid_of(r)
    if unit is None and r is not None:
        unit = str(r.get("unitCode") or "").upper()
    return {"op": op, "id": rid, "unit": unit, "record": r}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workdir", default="/data/fixture-" + MODE)
    ap.add_argument("--records", type=int, default=70)
    a = ap.parse_args()
    t0 = time.perf_counter()
    work = Path(a.workdir)
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    # raw fixture
    raw = work / "raw"
    recs = pick_fixture_records(a.records)
    by_unit = {}
    for r in recs:
        u = str(r.get("unitCode") or "UNKNOWN").lower()
        by_unit.setdefault(u, []).append(r)
    for u, rs in by_unit.items():
        (raw / u).mkdir(parents=True, exist_ok=True)
        with (raw / u / "00.txt").open("w") as f:
            for r in rs:
                f.write(json.dumps(r) + "\n")
    proj = work / "project"
    proj.mkdir()
    for item in ["scripts", "templates"]:
        src = REPO / item
        dst = proj / item
        if src.is_dir():
            shutil.copytree(src, dst)
    (proj / "public" / "assets").mkdir(parents=True, exist_ok=True)
    if (REPO / "public" / "assets").is_dir():
        shutil.copytree(REPO / "public" / "assets", proj / "public" / "assets", dirs_exist_ok=True)
    (proj / ".nift").mkdir()
    (proj / "generated").mkdir()
    (proj / ".nift" / "config.json").write_text(json.dumps({"config": {"content-dir": "content/", "content-ext": ".html", "output-dir": "public/", "output-ext": ".html", "default-template": "templates/template.html", "build-threads": 4, "incremental-mode": "modified", "optional-content": True, "minify-exts": []}}))
    # remove generated/old public artifacts from copied repo if any
    for p in list((proj / "public").glob("*.html")):
        p.unlink()
    for p in (proj / "generated").iterdir():
        if p.is_dir():
            shutil.rmtree(p)
        else:
            p.unlink()
    # prepare/build clean
    env = {"SMITHSONIAN_RAW": str(raw), "SMITHSONIAN_AUTO_DUPLICATES": "1"}
    prep = run([sys.executable, str(proj / "scripts" / "prepare.py"), "--raw", str(raw), "--workers", "4"], proj, env=env)
    bld = run([NIFT, "build", "--all"], proj)
    run([sys.executable, str(proj / "scripts" / "build_search.py")], proj)
    run([sys.executable, str(proj / "scripts" / "build_sitemaps.py")], proj)
    # init trusted incremental state
    empty = proj / "generated" / "empty-events.json"
    empty.write_text("[]")
    run([sys.executable, str(proj / "scripts" / "incremental.py"), "--event", str(empty), "--skip-search", "--skip-sitemaps"], proj, env=env)
    clean_pub = manifest(proj / "public")
    clean_search = dump_search(search_path(proj))
    clean_tracked = sorted(json.loads((proj / ".nift" / "tracked.json").read_text())["tracked"], key=lambda x: x["name"])
    checks = {}
    problems = []

    def check(name, cond, detail=""):
        checks[name] = {"ok": bool(cond), "detail": detail}
        if not cond:
            problems.append(f"{name}: {detail}")

    def inc(events, name, skip_search=False, skip_sitemaps=False):
        p = proj / "generated" / f"ev-{name}.json"
        p.write_text(json.dumps(events))
        rep = proj / "generated" / f"rep-{name}.json"
        cmd = [sys.executable, str(proj / "scripts" / "incremental.py"), "--event", str(p), "--report-out", str(rep)]
        if skip_search:
            cmd.append("--skip-search")
        if skip_sitemaps:
            cmd.append("--skip-sitemaps")
        run(cmd, proj, env=env)
        return json.loads(rep.read_text())

    def sitemap_urls(root: Path):
        import gzip
        from xml.etree import ElementTree as ET
        ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
        urls = set()
        for p in root.glob("sitemap-*.xml.gz"):
            try:
                with gzip.open(p, "rb") as f:
                    tree = ET.parse(f)
                for u in tree.getroot().findall("s:url", ns):
                    loc = u.find("s:loc", ns)
                    if loc is not None and loc.text:
                        urls.add(loc.text)
            except Exception:
                pass
        return urls

    clean_sitemap_urls = sitemap_urls(proj / "public")

    def same_public_except(ignore=()):
        cur = manifest(proj / "public")
        ignore = set(ignore)
        def is_sitemap(k):
            return k.startswith("sitemap-") or k == "sitemap-index.xml"
        a = {k: v for k, v in clean_pub.items() if k not in ignore and not is_sitemap(k)}
        b = {k: v for k, v in cur.items() if k not in ignore and not is_sitemap(k)}
        missing = sorted(set(a) - set(b))
        extra = sorted(set(b) - set(a))
        changed = sorted(k for k in set(a) & set(b) if a[k] != b[k])
        sm_ok = sitemap_urls(proj / "public") == clean_sitemap_urls
        return (not missing and not extra and not changed and sm_ok), {"missing": missing[:5], "extra": extra[:5], "changed": changed[:5], "sitemap_urls_equal": sm_ok}

    def tracked_equals_clean():
        cur = sorted(json.loads((proj / ".nift" / "tracked.json").read_text())["tracked"], key=lambda x: x["name"])
        return cur == clean_tracked

    def search_equals_clean():
        return dump_search(search_path(proj)) == clean_search

    # pick a record object with a safe record id
    target = next(r for r in recs if rid_of(r))
    rid = rid_of(target)
    name = route_name(rid, str(target.get("unitCode") or ""))
    html_path = proj / "public" / (name + ".html")
    marker = "FIXTURE-EDIT-MARKER-20261225"

    # 1 edit + revert
    rep = inc([make_event("update", target, marker=marker)], "edit")
    check("edit_targeted", rep.get("decision") == "targeted", json.dumps(rep.get("fallback_reasons")))
    check("edit_marker_present", marker in html_path.read_text(errors="replace"))
    hit = search_fts_count(proj, '"FIXTURE" AND "EDIT"')
    check("edit_search_updated", hit >= 1, f"hits={hit}")
    rep_r = inc([make_event("update", target)], "revert")
    ok, detail = same_public_except()
    check("edit_revert_public_equal", ok, json.dumps(detail))
    check("edit_revert_search_equal", search_equals_clean())
    check("edit_revert_tracked_equal", tracked_equals_clean())

    # 2 add + delete
    added = copy.deepcopy(target)
    new_rid = "fixture_added_20261225"
    c = added.setdefault("content", {})
    dnr = c.setdefault("descriptiveNonRepeating", {})
    dnr["record_ID"] = new_rid
    dnr["title"] = {"label": "Title", "content": "Fixture added record"}
    c["title"] = "Fixture added record"
    added["title"] = "Fixture added record"
    added["url"] = f"edanmdm:{new_rid}"
    added["unitCode"] = str(target.get("unitCode") or "NMAH").upper()
    added = make_event("add", added, rid=new_rid, marker="FIXTURE-ADD-MARKER")["record"]
    add_name = route_name(new_rid, str(added.get("unitCode") or ""))
    rep = inc([make_event("add", added, rid=new_rid)], "add")
    affected = rep.get("affected_names") or []
    if affected:
        add_name = affected[0]
    add_html = proj / "public" / (add_name + ".html")
    check("add_output_marked", add_html.exists() and "FIXTURE-ADD-MARKER" in add_html.read_text(errors="replace"))
    check("add_context_exists", (proj / "generated" / "data" / "routes" / (add_name + ".json")).exists())
    sitemap_has_add = any(("fixture_added_20261225" in gzip_read_text(p)) for p in (proj / "public").glob("sitemap-*.xml.gz"))
    check("add_sitemap_contains", sitemap_has_add)
    rep_d = inc([make_event("delete", None, rid=new_rid, unit=str(added.get("unitCode") or "NMAH").upper())], "delete-added")
    check("delete_output_removed", not add_html.exists())
    ok, detail = same_public_except()
    check("add_delete_public_equal", ok, json.dumps(detail))
    check("add_delete_search_equal", search_equals_clean())
    check("add_delete_tracked_equal", tracked_equals_clean())

    # 3 delete existing and restore
    rep = inc([make_event("delete", None, rid=rid, unit=str(target.get("unitCode") or "").upper())], "delete-existing")
    check("delete_existing_output_removed", not html_path.exists())
    hit = search_id_count(proj, name)
    check("delete_existing_search_removed", hit == 0)
    rep = inc([make_event("add", target)], "restore-existing")
    ok, detail = same_public_except()
    check("delete_restore_public_equal", ok, json.dumps(detail))
    check("delete_restore_search_equal", search_equals_clean())
    check("delete_restore_tracked_equal", tracked_equals_clean())

    # 4 malicious metadata escaping
    evil = copy.deepcopy(target)
    evil_rid = "fixture_evil_20261225"
    ec = evil.setdefault("content", {})
    edn = ec.setdefault("descriptiveNonRepeating", {})
    edn["record_ID"] = evil_rid
    evil_title = 'Fixture <script>alert("xss")</script> & <b>bold</b>'
    edn["title"] = {"label": "Title", "content": evil_title}
    ec["title"] = evil_title
    evil["title"] = evil_title
    evil["url"] = f"edanmdm:{evil_rid}"
    evil["unitCode"] = str(target.get("unitCode") or "NMAH").upper()
    ec.setdefault("freetext", {})["evilNote"] = [{"label": "Evil", "content": "<img src=x onerror=alert(1)>"}]
    rep = inc([make_event("add", evil, rid=evil_rid)], "evil")
    evil_name = (rep.get("affected_names") or [route_name(evil_rid, str(evil.get("unitCode") or ""))])[0]
    evil_html = (proj / "public" / (evil_name + ".html")).read_text(errors="replace")
    check("escaping_script_escaped", "<script>alert" not in evil_html and "&lt;script&gt;" in evil_html)
    check("escaping_img_escaped", "<img src=x" not in evil_html and "&lt;img" in evil_html)
    inc([make_event("delete", None, rid=evil_rid, unit=str(evil.get("unitCode") or "").upper())], "delete-evil")
    ok, detail = same_public_except()
    check("evil_delete_public_equal", ok, json.dumps(detail))
    check("evil_delete_search_equal", search_equals_clean())

    # 5 shared partial invalidation
    footer = proj / "templates" / "partials" / "footer.html"
    original_footer = footer.read_bytes()
    footer_marker = "FIXTURE-FOOTER-MARKER-20261225"
    try:
        footer.write_bytes(original_footer + f"\n<!-- {footer_marker} -->\n".encode())
        rep = inc([], "shared-footer")
        check("shared_partial_fallback_full", rep.get("decision") == "full", str(rep.get("fallback_reasons")))
        check("shared_partial_marker_in_record", footer_marker in html_path.read_text(errors="replace"))
        home = proj / "public" / "index.html"
        check("shared_partial_marker_in_home", footer_marker in home.read_text(errors="replace"))
    finally:
        footer.write_bytes(original_footer)
        inc([], "shared-footer-restore")
    ok, detail = same_public_except()
    check("shared_partial_restore_public_equal", ok, json.dumps(detail))

    # 6 record template edit
    tpl = proj / "templates" / "record.html" if MODE == "agent" else proj / "templates" / "partials" / "record_body.html"
    original_tpl = tpl.read_bytes()
    tpl_marker = "FIXTURE-TEMPLATE-MARKER-20261225"
    try:
        tpl.write_bytes(original_tpl + f"\n<!-- {tpl_marker} -->\n".encode())
        rep = inc([], "shared-template")
        check("template_fallback_full", rep.get("decision") == "full", str(rep.get("fallback_reasons")))
        check("template_marker_in_record", tpl_marker in html_path.read_text(errors="replace"))
    finally:
        tpl.write_bytes(original_tpl)
        inc([], "shared-template-restore")
    ok, detail = same_public_except()
    check("template_restore_public_equal", ok, json.dumps(detail))

    # 7 CSS edit is static; no Nift rebuild required
    css = proj / "public" / "assets" / ("smithsonian.css" if MODE == "faithful" else "agent.css")
    original_css = css.read_bytes()
    css_marker = "/* FIXTURE-CSS-MARKER-20261225 */"
    try:
        css.write_bytes(original_css + ("\n" + css_marker + "\n").encode())
        check("css_edit_immediate", css_marker in css.read_text())
        r = run([NIFT, "build"], proj)
        check("css_noop_clean", r["rc"] == 0)
    finally:
        css.write_bytes(original_css)

    # 8 missing output recovery
    html_path.unlink()
    run([NIFT, "build"], proj)
    clean_key = name + ".html"
    ok_missing = html_path.exists() and (clean_key not in clean_pub or sha_bytes(html_path.read_bytes()) == clean_pub[clean_key])
    check("missing_output_rebuilt", ok_missing, f"exists={html_path.exists()} key={clean_key} cur={sha_bytes(html_path.read_bytes()) if html_path.exists() else None} clean={clean_pub.get(clean_key)}")

    # 9 missing Nift cache recovery (if a consolidated cache file exists)
    cache_candidates = [p for p in (proj / ".nift").rglob("*") if p.is_file() and p.name not in ("config.json", "tracked.json", ".lock")]
    removed_cache = []
    for p in cache_candidates:
        try:
            p.unlink()
            removed_cache.append(str(p.relative_to(proj)))
        except Exception:
            pass
    run([NIFT, "build"], proj)
    check("cache_removed_recovered", all((proj / "public" / (n + ".html")).exists() for n in [route_name(rid_of(r), unit_of(r)) for r in recs[:5]]), f"removed={removed_cache[:5]}")

    # 10 deterministic clean rebuild equivalence: remove public and build --all again
    shutil.rmtree(proj / "public")
    (proj / "public" / "assets").mkdir(parents=True)
    shutil.copytree(REPO / "public" / "assets", proj / "public" / "assets", dirs_exist_ok=True)
    run([NIFT, "build", "--all"], proj)
    run([sys.executable, str(proj / "scripts" / "build_sitemaps.py")], proj)
    ok, detail = same_public_except()
    check("clean_rebuild_deterministic", ok, json.dumps(detail))

    # final logical tracked/search equality after cache recovery
    check("final_tracked_equal", tracked_equals_clean())
    check("final_search_equal", search_equals_clean())
    report = {"ok": len(problems) == 0, "mode": MODE, "problems": problems, "checks": checks, "seconds": round(time.perf_counter() - t0, 3), "fixture_records": len(recs), "removed_cache": removed_cache}
    (proj / "generated" / "verify-incremental.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps({"ok": report["ok"], "problems": problems, "checks": {k: v["ok"] for k, v in checks.items()}, "seconds": report["seconds"]}, indent=2))
    if problems:
        sys.exit(1)


def gzip_read_text(p: Path) -> str:
    import gzip
    try:
        with gzip.open(p, "rt", errors="replace") as f:
            return f.read()
    except Exception:
        return ""


if __name__ == "__main__":
    main()
