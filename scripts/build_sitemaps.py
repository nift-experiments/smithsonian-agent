#!/usr/bin/env python3
"""Generate compliant, deterministic sharded sitemap files from route inventories."""
from __future__ import annotations
import argparse, gzip, json, os, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ROUTES = ROOT / "generated" / "routes" / "units"
OUT = ROOT / "public"
BASE = os.environ.get("SITE_BASE", "https://smithsonian-agent.lab.nift.dev").rstrip("/")
MAX = 50000


def esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;").replace("'", "&apos;")


def write_sitemap(path: Path, urls: list[str]) -> None:
    with path.open("wb") as raw:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw, compresslevel=6, mtime=0) as f:
            f.write(b'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n')
            for u in urls:
                f.write(f"<url><loc>{esc(u)}</loc></url>\n".encode("utf-8"))
            f.write(b"</urlset>\n")


def read_urls(path: Path) -> list[str]:
    urls = []
    if not path.exists():
        return urls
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
                urls.append(BASE + u)
    return urls


def build_unit(unit: str, written: list[str]) -> int:
    f = ROUTES / f"{unit}.jsonl"
    urls = read_urls(f)
    count = 0
    for i in range(0, max(1, len(urls)), MAX):
        part = urls[i:i + MAX]
        if not part:
            break
        name = f"sitemap-u-{unit}-{i//MAX+1:03d}.xml.gz"
        write_sitemap(OUT / name, part)
        written.append(name)
        count += len(part)
    return count


def build_pages(written: list[str]) -> int:
    urls = read_urls(ROUTES / "pages.jsonl")
    count = 0
    for i in range(0, max(1, len(urls)), MAX):
        part = urls[i:i + MAX]
        if not part:
            break
        name = f"sitemap-pages-{i//MAX+1:03d}.xml.gz"
        write_sitemap(OUT / name, part)
        written.append(name)
        count += len(part)
    return count


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--units", default="")
    ap.add_argument("--pages", action="store_true")
    a = ap.parse_args()
    t0 = time.perf_counter()
    OUT.mkdir(parents=True, exist_ok=True)
    ROUTES.mkdir(parents=True, exist_ok=True)
    only_units = [u.strip() for u in a.units.split(",") if u.strip()]
    incremental = bool(only_units) or a.pages
    if incremental:
        for u in only_units:
            for old in OUT.glob(f"sitemap-u-{u}-*.xml.gz"):
                old.unlink()
        if a.pages:
            for old in OUT.glob("sitemap-pages-*.xml.gz"):
                old.unlink()
    else:
        for old in OUT.glob("sitemap-*.xml.gz"):
            old.unlink()
    existing = sorted(p.name for p in OUT.glob("sitemap-*.xml.gz")) if incremental else []
    written = []
    urls_written = 0
    if not incremental:
        urls_written += build_pages(written)
        for f in sorted(ROUTES.glob("*.jsonl")):
            if f.name == "pages.jsonl":
                continue
            unit = f.stem
            urls_written += build_unit(unit, written)
    else:
        if a.pages:
            urls_written += build_pages(written)
        for u in only_units:
            urls_written += build_unit(u, written)
    names = sorted(set(existing + written))
    idx = OUT / "sitemap-index.xml"
    with idx.open("w", encoding="utf-8") as f:
        f.write('<?xml version="1.0" encoding="UTF-8"?>\n<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n')
        for name in names:
            f.write(f"<sitemap><loc>{esc(BASE)}/{esc(name)}</loc></sitemap>\n")
        f.write("</sitemapindex>\n")
    robots = OUT / "robots.txt"
    robots.write_text(f"User-agent: *\nDisallow: /api/\nSitemap: {BASE}/sitemap-index.xml\n", encoding="utf-8")
    total_size = sum((OUT / n).stat().st_size for n in names)
    total_urls = 0
    if not incremental:
        total_urls = urls_written
    else:
        total_urls = None
    report = {
        "base": BASE, "mode": "incremental" if incremental else "full",
        "units": only_units, "pages": bool(a.pages),
        "urls_written": urls_written, "total_urls": total_urls,
        "sitemap_files": len(names), "index_bytes": idx.stat().st_size,
        "total_bytes": total_size, "seconds": round(time.perf_counter() - t0, 3),
    }
    (ROOT / "generated" / "sitemap-report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
