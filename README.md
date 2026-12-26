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
  ├─ generated/search/<unit>.jsonl.gz
  ├─ .nift/tracked.json
  └─ generated/changes.jsonl
        │
        ├─ Nift v4.21.0 → public/ static HTML (compact record/institution pages)
        ├─ build_search.py → generated/search-shards/ (per-unit SQLite FTS5 shards, manifest, global facets)
        ├─ search_server.py → /api/search (unit-routed parallel shard queries)
        ├─ incremental.py → direct Go prepare + targeted Nift build + in-process shard update
        ├─ snapshot_reconcile.py → weekly raw-snapshot index/diff → add/update/delete events
        └─ build_sitemaps.py → deterministic per-unit sitemap shards
```

- Agent routes: `/r/<shard>/<record_ID>` for records; `/u`, `/u/<unit>`, `/search`, `/about`, `/rights`, `/developers`; no collection pages. Home is tracked as `/` so `nift build /` is a genuine root target. Home is tracked as `/` so `nift build /` is a genuine root target.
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
python3 scripts/build_search.py --workers 6
python3 scripts/build_sitemaps.py

# Weekly snapshot reconciliation (build baseline index once, then compare new snapshot)
python3 scripts/snapshot_reconcile.py index --raw /data/raw/metadata/edan --out generated/snapshot-index.sqlite --workers 6
python3 scripts/snapshot_reconcile.py diff --old generated/snapshot-index.sqlite --new generated/snapshot-new.sqlite --new-raw /data/new-snapshot --events-out generated/snapshot-events.json
python3 scripts/incremental.py --event generated/snapshot-events.json

# Optional partitioned full builds (shared templates/contexts/public output)
python3 scripts/partition_build.py init --root . --shards 64 --threads 1
NIFT_BIN=/root/bin/nift python3 scripts/partition_build.py build-all --root . --workers 6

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

## Second optimisation campaign

The second campaign re-ran the pipeline on the official released v4.21.0 binary (SHA-256 `38185e85…`) with project-side changes only: gzip-compressed per-unit search source, compacted agent contexts, sharded per-unit SQLite FTS5 search indexes with exact counts/facets and unit-routed queries, direct Go preparation and in-process touched-shard search updates for incremental runs, build-thread/partition tuning, and a deterministic snapshot reconciliation tool.

- **Full agent corpus:** preparation 1,305 s / 3,837 MiB (baseline 1,397 s / 4,153 MiB), gzip search source 6.69 GB (baseline 42.52 GB, −84%), sharded search build 740 s / 19.00 GB (baseline 2,935 s / 19.34 GB, 4.0× faster), Nift full build 6,525 s / 10,962 MiB (baseline 8,171 s / 10,974 MiB, 1.25× faster; peak RSS above the 8 GiB aspirational target).
- **Search API full agent (sharded):** warm title p50 22.4 ms vs 219 ms baseline; broad p50 1,507 ms vs 5,062 ms; filter p50 79.9 ms vs 474 ms; server warm RSS 174 MiB vs 224 MiB.
- **Full faithful preparation/search:** preparation 1,235 s / 4,176 MiB, sharded search build 772 s / 18.22 GB (baseline 2,484 s / 18.06 GB). The faithful full HTML rebuild was attempted (6.45M/17.35M files after 96 min) and stopped for campaign time budget; the first campaign's complete faithful full build/verification remains the full faithful evidence, while an optimised faithful 100k build/verification passed.
- **Incremental (agent 100k):** 1-record edit 0.135 s (prepare 0.032 / Nift 0.016 / search 0.019); 1,000-record edit 2.25 s; add 0.77 s; delete reconciliation 1.08 s. Full-agent first edit cold 3.91 s (revert warm 0.32 s), 1,000 edits cold 12.36 s (revert warm 3.11 s).
- **Build tuning (100k):** Nift build threads 8/-1 = 12.5–12.6 s vs 66.1 s at 1, 34.0 s at 2, 18.5 s at 4; 16/32/64/256-way partitions = 16.8/16.3/15.8/34.4 s, rejected for full builds.
- **Snapshot reconciliation (100k genuine fixture):** 76 in-place updates, 13 deletions, 10 additions; deterministic index builds 3.66/3.76 s, streaming SQL diff 0.30 s, incremental apply 2.13 s; public diff 0, sitemaps/search/facets/tracked equality true.
- **Correctness:** both faithful and agent incremental fixtures pass after the changes (sharded search update, add/delete/restore, escaping, shared invalidation, cache recovery); full agent `verify_support --all` passes; snapshot reconciliation clean-vs-incremental equality passes. Remaining caveats: core Nift global reconciliation/deletion cost, full-agent build >90 min and >8 GiB peak RSS targets missed, full faithful build not re-completed in this round, and cross-shard BM25 ordering is approximate. Full details and raw evidence: `investigation/evidence/opt-*` and the published report.

## First campaign measured results

- Full clean pipeline (single Sydney Linode, 6 shared vCPU / 16 GiB, 1 TiB ext4 volume with 134M inodes):
  - Faithful: prepare 1246.6 s · 3707 MiB; Nift full 9146.6 s · 10,574 MiB RSS; search 2484.6 s · 398 MiB; sitemaps 103.8 s; complete 12,981.7 s.
  - Agent-optimised: prepare 1397.0 s · 4153 MiB; Nift full 8171.0 s · 10,974 MiB RSS; search 2935.2 s · 360 MiB; sitemaps 102.4 s; complete 12,605.7 s.
- Warm v4.21.0 targeted builds: faithful homepage 0.310 s / record 0.305 s / 1,000 random targets 1.494 s at 286 MiB RSS; agent homepage 0.209 s / record 0.205 s / 1,000 random targets 1.135 s at 284 MiB RSS. Cold single-record builds ~2.8–3.4 s.
- Optimised incremental edit pipeline (full project): faithful 1-record update 0.486 s, agent 0.416 s; 1,000-record edits 8.65 s / 8.84 s. Results from before the preparation optimisation (6.6 s per one-record agent edit) are retained in evidence.
- Verification: PASS for both (17,356,747 unique IDs; exhaustive tracked/route inventory; shard-level context/output counts 0 missing/0 extra; deterministic stratified content sample; search/sitemap/a11y; incremental fixture edit/revert/add/delete/shared partial/template/CSS/escaping/cache recovery).
- Report: https://lab.nift.dev/sites/smithsonian/ · evidence: `investigation/evidence/`.
