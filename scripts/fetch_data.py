#!/usr/bin/env python3
"""Acquire a pinned snapshot of Smithsonian Open Access EDAN metadata.

Source: public anonymous S3 bucket smithsonian-open-access (us-west-2),
s3://smithsonian-open-access/metadata/edan/<unit>/<part>.txt JSON Lines.
Metadata only: no media binaries, no API key, no museum endpoints scraped.
"""
from __future__ import annotations

import argparse, concurrent.futures, hashlib, json, os, re, sys, time, urllib.parse, urllib.request
from pathlib import Path

BASE = "https://smithsonian-open-access.s3-us-west-2.amazonaws.com/"
UA = "NiftLabs-Migration-Research/1.0 (Smithsonian Open Access metadata snapshot; https://nift.dev)"
DEFAULT_DEST = "/data/raw"
DEFAULT_PREFIX = "metadata/edan/"


def get(url: str, attempts: int = 6) -> bytes:
    last = None
    for a in range(attempts):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=180) as r:
                return r.read()
        except Exception as e:
            last = e
            time.sleep(min(30, 2 ** a))
    raise RuntimeError(f"GET failed: {url}: {last}")


def list_bucket(prefix: str) -> list[dict]:
    objs = []
    tok = None
    while True:
        q = {"list-type": "2", "prefix": prefix}
        if tok:
            q["continuation-token"] = tok
        xml = get(BASE + "?" + urllib.parse.urlencode(q)).decode()
        for blk in re.findall(r"<Contents>(.*?)</Contents>", xml, re.S):
            key = re.search(r"<Key>([^<]+)</Key>", blk).group(1)
            size = int(re.search(r"<Size>(\d+)</Size>", blk).group(1))
            etag = re.search(r"<ETag>([^<]+)</ETag>", blk).group(1).strip('"&quot;')
            lm = re.search(r"<LastModified>([^<]+)</LastModified>", blk).group(1)
            objs.append({"key": key, "size": size, "etag": etag, "last_modified": lm})
        m = re.search(r"<NextContinuationToken>([^<]+)</NextContinuationToken>", xml)
        if not m:
            break
        tok = m.group(1)
    return objs


def download_one(args):
    obj, root = args
    key = obj["key"]
    dst = root / key
    if dst.exists() and dst.stat().st_size == obj["size"]:
        h = hashlib.sha256()
        with dst.open("rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return {**obj, "sha256": h.hexdigest(), "resumed": True}
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(dst.suffix + ".part")
    h = hashlib.sha256()
    n = 0
    req = urllib.request.Request(BASE + key, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=600) as r, tmp.open("wb") as f:
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
            h.update(chunk)
            n += len(chunk)
    if n != obj["size"]:
        raise RuntimeError(f"size mismatch {key}: {n} != {obj['size']}")
    os.replace(tmp, dst)
    return {**obj, "sha256": h.hexdigest(), "resumed": False}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dest", default=os.environ.get("SMITHSONIAN_DATA_ROOT", DEFAULT_DEST))
    ap.add_argument("--workers", type=int, default=48)
    ap.add_argument("--prefix", default=DEFAULT_PREFIX)
    ap.add_argument("--validate-only", action="store_true")
    a = ap.parse_args()
    root = Path(a.dest)
    root.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    objs = [o for o in list_bucket(a.prefix) if o["key"].endswith(".txt") and not o["key"].endswith("/index.txt")]
    listing = {"source": BASE, "prefix": a.prefix, "objects": len(objs), "bytes": sum(o["size"] for o in objs), "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "files": objs}
    (root / "listing.json").write_text(json.dumps(listing, indent=1) + "\n")
    print(f"listed {len(objs)} files, {listing['bytes']} bytes in {time.perf_counter()-t0:.1f}s", flush=True)
    if a.validate_only:
        manifest_path = root / "manifest.json"
        if not manifest_path.exists():
            raise SystemExit("manifest.json missing; run full acquisition first")
        manifest = json.loads(manifest_path.read_text())
        if manifest.get("objects") != len(objs) or manifest.get("bytes") != listing["bytes"]:
            raise SystemExit("snapshot inventory mismatch")
        bad = []
        for f in manifest["files"]:
            p = root / f["key"]
            if not p.exists() or p.stat().st_size != f["size"]:
                bad.append(f["key"])
        if bad:
            raise SystemExit(f"{len(bad)} missing/size-mismatched files, first: {bad[0]}")
        print(json.dumps({"ok": True, "objects": manifest["objects"], "bytes": manifest["bytes"]}, indent=2))
        return
    t1 = time.perf_counter()
    done = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=a.workers) as ex:
        for i, res in enumerate(ex.map(download_one, [(o, root) for o in objs]), 1):
            done.append(res)
            if i % 500 == 0 or i == len(objs):
                got = sum(d["size"] for d in done)
                print(f"{i}/{len(objs)} files {got/1e9:.2f} GB {time.perf_counter()-t1:.1f}s", flush=True)
    manifest = {"source": BASE, "prefix": a.prefix, "objects": len(done), "bytes": sum(d["size"] for d in done), "seconds": round(time.perf_counter() - t1, 3), "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "files": done}
    (root / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n")
    print(json.dumps({k: v for k, v in manifest.items() if k != "files"}, indent=1))


if __name__ == "__main__":
    main()
