# Smithsonian Open Access — agent-optimised migration experiment

Unofficial Nift Labs migration of public Smithsonian Open Access collection metadata into a static catalogue built with **Nift v4.21.0**. Not affiliated with or endorsed by the Smithsonian Institution.

## Scope

- Pinned public snapshot of the Smithsonian Open Access EDAN metadata repository (anonymous S3 bucket `smithsonian-open-access`, prefix `metadata/edan/`): 13,568 JSON Lines files, 48,790,489,839 bytes.
- **17,361,470** raw records; **17,356,747** unique record identifiers published across **52** Smithsonian units (`edanmdm` 14,533,668; `ead_component` 2,800,929; `ead_collection` 26,873). 4,723 duplicate identifier occurrences are skipped deterministically.
- All metadata records carry CC0 access statements. Media binaries are **never** downloaded, stored, re-hosted or hotlinked; media metadata and usage statements are preserved as text only.
- Compact static pages preserve identifiers, descriptive and archival metadata, collection relationships, institution navigation, rights/attribution and a local SQLite FTS5 search service.

## Architecture

```
Smithsonian Open Access S3 metadata JSONL (pinned, outside Git)
        │
        ▼
native Go preparation engine (scripts/prepare_go)
  deterministic deduplication, compact preformatted contexts, per-unit route/search shards,
  statistics and base pages, incremental change events
  ├─ generated/data/routes/r/<shard>/<record_id>.json
  ├─ generated/routes/units/<unit>.jsonl + pages.jsonl
  ├─ generated/search/<unit>.jsonl
  ├─ .nift/tracked.json
  └─ generated/changes.jsonl
        │
        ├─ Nift v4.21.0 → public/ static HTML (compact record/institution pages)
        ├─ build_search.py → generated/search.sqlite (SQLite FTS5 + facets)
        ├─ search_server.py → /api/search
        └─ build_sitemaps.py → deterministic per-unit sitemap shards
```

- Faithful routes: `/r/<shard>/<record_ID>` for records; `/institutions`, `/institutions/<unit>`, `/collections/<unit>/<slug>-<hash>`, `/search`, `/about`, `/rights`, `/developers`. Home is tracked as `/` so `nift build /` is a genuine root target.
- Search is isolated behind `/api/search`; static record pages remain directly browsable without JavaScript.

## Reproduce

Requirements: Go ≥ 1.22, Python ≥ 3.11, Linux, official Nift v4.21.0 binary (`NIFT_BIN`). Raw snapshot lives outside Git at `/data/raw` (`SMITHSONIAN_RAW=/data/raw/metadata/edan`).

```sh
python3 scripts/fetch_data.py --dest /data/raw --workers 48
python3 scripts/fetch_data.py --dest /data/raw --validate-only
python3 scripts/find_duplicates.py --raw /data/raw/metadata/edan --out generated/duplicate-skip.json

# Complete clean publication pipeline (prepare → Nift → search → sitemaps)
NIFT_BIN=/root/bin/nift python3 scripts/build.py --cold --raw /data/raw/metadata/edan --workers 6

# Stage by stage
python3 scripts/prepare.py --raw /data/raw/metadata/edan --workers 6
NIFT_BIN=/root/bin/nift /root/bin/nift build --all
python3 scripts/build_search.py
python3 scripts/build_sitemaps.py

# Verification and benchmarks
python3 scripts/verify.py --raw /data/raw/metadata/edan --sample 240
python3 scripts/verify_support.py --all
python3 scripts/verify_incremental.py --raw /data/raw/metadata/edan
NIFT_BIN=/root/bin/nift python3 scripts/bench_targeted.py --cold
NIFT_BIN=/root/bin/nift python3 scripts/bench_incremental.py --raw /data/raw/metadata/edan
NIFT_BIN=/root/bin/nift python3 scripts/bench_modes.py
python3 scripts/bench_search.py --cold
python3 scripts/bench_serving.py
python3 scripts/bench_portability.py --project /data/projects/100k
python3 scripts/collect_metrics.py
```

Raw snapshots, generated contexts, HTML outputs and search databases are not committed to Git. Acquisition manifests, analysis, verification and benchmark evidence are retained in `investigation/evidence/`.

## Licensing and rights

Source code is AGPL-3.0-or-later. Upstream metadata belongs to the Smithsonian Institution and its contributing units and is released as Open Access metadata under recorded CC0 terms. Media binaries are excluded. See `docs/DATA-AND-RIGHTS.md`, `docs/UPSTREAM-AND-FEASIBILITY.md` and `ATTRIBUTION.md`.

## Results

See `investigation/evidence/`, `HANDOVER.md` and the published report at https://lab.nift.dev/sites/smithsonian/.
