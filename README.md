# Smithsonian Open Access — agent-optimised migration experiment

Unofficial Nift Labs migration of public Smithsonian Open Access collection metadata into a static catalogue evaluated with **official Nift v4.23.0**. Not affiliated with or endorsed by the Smithsonian Institution.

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

- Agent routes: `/r/<shard>/<record_ID>` for records; `/u`, `/u/<unit>`, `/search`, `/about`, `/rights`, `/developers`; no collection pages. Home is tracked as `/` so `nift build /` is a genuine root target.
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

## Supplementary validation campaign (v4.21)

- Rebuilt both full search indices from the pinned snapshot without static output regeneration: agent 630.8 s / 19.00 GB; faithful 669.0 s / 18.22 GB.
- Diagnosed and improved search: facet-derived exact filter counts and all/none filter elimination, IDs-first count skipping, 32-worker shard fan-out with 2 read-only connections/shard and backlog 128, facet (kind,count) index. 43/43 response payloads match baseline exactly in both modes.
- Agent warm single-client p50 fell 52.9 → 25.1 ms, mean 336 → 229 ms; narrow-query p95 199 → 121 ms; filter p95 1,895 → 249 ms. Broad multi-million-match queries remain ~1.3–1.9 s p95 and are reported separately.
- Mixed concurrency: 64-client throughput 6.1 → 18.9 req/s agent and 6.1 → 24.0 req/s faithful with zero errors; baseline was pool/lock limited at ~200–260% CPU, candidate reached ~490–530% CPU at ~0.6 GB RSS.
- Genuine settled no-ops on complete 102,519-record projects (5 samples, zero rebuilt): agent 0.276–0.322 s; faithful 0.186–0.237 s; 3 dirty pages rebuilt 3 pages; targeted rebuild 0.015–0.018 s. Full-scale settled no-op and exhaustive second-round Go verification remain queued for the next v4.22 full publication; old full 293–296 s values were not settled no-ops.
- Search negative controls (missing record/FTS, missing FTS row, stale facet, missing shard) all fail verification; baseline passes; full search checks pass for both modes.
- Serving on 100k projects: zero errors in all workloads; mixed static+search p99 ~18 ms (cached API workload) with ~9.6–10.0k req/s.
- v4.20 vs v4.21 paired targeted record after warm-up: equal median 0.1406 s wall / 0.1353 s internal; earlier 159 vs 191 ms difference is cache/warm-state/methodology noise.
- Supplementary host/volume torn down (HTTP 404); estimated total campaign cost US$8.66. Details: `docs/V422-HANDOVER-SUPPLEMENT.md` and `investigation/evidence/opt-supp/`.

## v4.22 optimisation round

Official v4.22.0 full rebuild completed for both migrations (VM fallback): agent 97 min build / 142 min complete pipeline; faithful 91 min build / 127 min complete pipeline; genuine full settled no-ops verified 0 rebuilt (median 149 s agent / 227 s faithful). All 50k renderer/mode matrix outputs matched; 100k edits/add/delete clean. See `docs/V422-ROUND.md`, `investigation/evidence/v422/` and the updated report. Full-corpus add/delete remains uncertified after a >10 min targeted post-mutation build; do not initiate full builds casually.

## v4.23 engineering round

Official Nift v4.23.0 binary (SHA-256 `0cc22a835dc22474f8b38bbfccf24e72a770856741715495fc9756d45088d2a9`) evaluated on the unchanged pinned 17,356,747-record Smithsonian snapshot on Sydney `g6-standard-6` (6 shared vCPU, 16 GiB RAM, 1 TiB ext4, 134M inodes). See `docs/V423-ROUND.md`, `investigation/evidence/v423/` and the updated lab report.

- Faithful full build (VM fallback): 4,743.4 s (79.1 min), 13,294 MiB peak RSS; search 662.4 s; sitemaps 101.9 s; full verification PASS (1,294.6 s). Agent full build: 8,180.5 s under shared-host contention, 12,355 MiB peak RSS; search 990.4 s; sitemaps 155.5 s; full verification PASS (1,790.7 s).
- Global validation improved about 2× over v4.22 historical baselines: faithful settled warm no-op median 129.1 s (109.5–140.2 s, n=3), status median 114.1 s; agent no-op median 157.7 s, status median 159.5 s; resident memory ~1.4–1.8 GiB. Final completion status is ~6–9 µs per page at 17.36M, versus ~1–2 µs at 0.5–5M; the 10M subset jumps to ~7.7 µs/page on the same 16 GiB host, consistent with metadata working-set cache pressure. 32/64 GiB hosts and larger/dedicated/newer CPU plans were blocked by Linode account plan limits and remain untested.
- Migration-side publication fixes: faithful now uses `nift track --batch` net-delta overlay and batched route rewrites; both migrations skip tracked-registry scans for base/collection routing, commit `optional-content: true` and preserve/create the content-root layout, and the snapshot index/diff tool is 2.6× faster / 50× lower RSS (394.9 s / 5.47 GiB -> 150.2 s / 109 MiB full index).
- Full-corpus batch additions/deletions are now CERTIFIED for both migrations at 1/10/100/1,000/10,000 records with all stage timings, route/search/sitemap checks and restoration to 17,356,747 records. Overlay growth and explicit compaction (~50 s / ~7.1 GiB) were measured; compaction is scheduled maintenance rather than per-update.
- Core regression recorded for follow-up: v4.23 targeted record builds on the full compact-cache project take ~5.1 s / 3.2 GiB versus v4.22 ~0.034 s / 10.8 MiB; 100k v4.22 vs v4.23 targeted edit 0.020 s vs 0.064 s. Nift core was not modified.
- VM templating produced byte-identical inputs/outputs and was 1.7–2.0× faster than legacy on 100k subsets; `modified` remains the default incremental mode with `hybrid` recommended for portable/agent caches. Thread scaling on 6 vCPU saturated at ~6 threads.
