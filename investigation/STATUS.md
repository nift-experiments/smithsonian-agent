# Migration status — final campaign evidence

- Snapshot acquired and pinned: 17,361,470 raw records; 17,356,747 unique identifiers published; 52 units; 48,790,489,839 bytes raw JSONL; aggregate SHA-256 `73b3843c6ca1dfcfa9ef1b89217406e1caaf3f4718268b19c77230218bf93689`.
- Deterministic duplicate policy skipped 4,723 duplicate identifier occurrences; both implementations publish 17,356,747 record pages. All raw records record CC0 metadata access; media binaries are excluded.
- First campaign used locally built Nift v4.21.0 (SHA-256 `8bec4271…6b9e2`); second optimisation campaign used official released v4.21.0 (SHA-256 `38185e851a7f775480e900e30ec528f750cece7f89e18b3ad62635ae338a9795`).

## Full clean pipeline (single clean Sydney Linode per implementation)

| Stage | Faithful | Agent-optimised |
|---|---:|---:|
| Prepare (Go) | 1246.6 s · 3707 MiB | 1397.0 s · 4153 MiB |
| Nift full build (`--all`) | 9146.6 s · 10574 MiB RSS | 8171.0 s · 10974 MiB RSS |
| Search index build | 2484.6 s · 398 MiB | 2935.2 s · 360 MiB |
| Sitemaps | 103.8 s · 562 MiB | 102.4 s · 562 MiB |
| Complete pipeline | 12981.7 s (3.61 h) | 12605.7 s (3.50 h) |

- Faithful routes: `/object/<unit>/<record_ID>` plus 141,175 collection pages, institution pages and search/about/rights/developer pages. Agent routes: `/r/<shard>/<record_ID>` plus unit/search/about/rights/developer pages (no collection pages).
- Home is tracked as `/` in both implementations; `nift build /` succeeds as a genuine root target.
- Full targeted build (warm) v4.21.0: faithful homepage 0.310 s, record 0.305 s, 1,000 contiguous 1.425 s, 1,000 random 1.494 s; agent homepage 0.209 s, record 0.205 s, 1,000 contiguous 1.033 s, 1,000 random 1.135 s. Cold-cache single-page targets ~2.8–3.4 s.
- Optimised incremental edit pipeline (full project): 1-record update ~0.416 s (agent) / ~0.486 s (faithful), including preparation, targeted Nift build and search row update; 1,000-record edits ~8.8 s. Before the incremental-preparation optimisation, agent 1-record edits took 6.619 s (prepare 6.192 s) — preparation dominated until statistics/base-page rewrites were deferred for non-statistical edits.
- Additions that append `tracked.json` trigger Nift metadata-digest reconciliation (~180 s at 17.36M pages); deletions use global incremental fallback (~389 s). Global incremental scan/rebuild on 17.36M pages ~292–296 s for 2–3 rebuilt pages.
- Search: SQLite FTS5; faithful DB 18.1 GB (16.8 GiB), agent 19.3 GB (18.0 GiB); full-index uncached warm title-query p50 440 ms faithful / 219 ms agent; cold title-query p50 488 ms / 395 ms; broad terms and filter-only queries are materially slower (seconds to tens of seconds cold), see `investigation/evidence/search-*.json`. Search remains a separate dynamic service cost.
- Verification passed for both: exhaustive raw/unique/duplicate scan, tracked registry set equality (17,356,747 record entries; 141,234 pages faithful / 59 pages agent), shard-level context/output counts (0 missing, 0 extra), route inventory equality, search DB counts/facets/sample FTS, sitemap URL set equality, accessibility/semantic sample checks, and clean-vs-incremental fixture equivalence (edit/revert/add/delete/restore/shared partial/template/CSS/malicious escaping/cache recovery/deterministic rebuild).
- Portability on 100k subset: modified no-op 0.25–0.31 s, hash no-op ~3.4–4.5 s, hybrid no-op ~3.4–4.4 s; relocation, changed mtimes, missing cache, corrupted page-cache (full page-cache recovery rebuild), interrupted builds and incremental preparation recovery all tested; see `investigation/evidence/portability-*.json` and `page-cache-corruption.json`.
- Complete report: https://lab.nift.dev/sites/smithsonian/ (built after campaign closeout).

## Second optimisation campaign (official release binary)

- Official release binary SHA-256 `38185e851a7f775480e900e30ec528f750cece7f89e18b3ad62635ae338a9795`; Nift core unchanged.
- Full agent: prepare 1304 s / 3837 MiB; gzip search source 6.69 GB vs 42.52 GB; sharded search build 740 s / 19.00 GB vs 2935 s / 19.34 GB; Nift full build 6525 s / 10962 MiB vs 8171 s / 10974 MiB. Warm title p50 22.4 ms vs 219 ms; broad p50 1507 ms vs 5062 ms; filter p50 79.9 ms vs 474 ms.
- Full faithful preparation 1235 s / 4176 MiB and sharded search build 772 s / 18.22 GB completed. The second-round faithful full HTML build was stopped after 96 min at 6.45M/17.35M output files for time budget; first-campaign full faithful build/verification remains the full faithful evidence. Optimised faithful 100k build + support verification passed.
- Incremental agent 100k: 0.135 s single edit, 2.25 s for 1000 edits, 0.77 s add, 1.08 s delete; full agent edit cold 3.91 s / 1000 edits 12.36 s (warm reverts 0.32 s / 3.11 s).
- Partition sweep 16/32/64/256 on 100k: 16.8/16.3/15.8/34.4 s vs monolithic 12.5 s; rejected for full builds. Build threads 8/-1 best.
- Snapshot reconciliation 100k genuine fixture (76 updates, 13 deletes, 10 adds): index 3.66/3.76 s, streaming diff 0.30 s, apply 2.13 s, clean-vs-incremental public/search/facets/tracked/sitemap equality all true.
- Caveats: agent full build missed <90 min and <8 GiB RSS targets; faithful full build not re-completed; sharded BM25 cross-shard ordering approximate; core global reconciliation/deletion scan unchanged. Evidence: `investigation/evidence/opt-*`.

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


## v4.24 engineering and hardware scoping round

Official Nift v4.24.0 binary (archive SHA-256 `704d397fd8b7c1a41c6f0eb39b211e19b94f6b0acac6b208bacb10f297f2e642`, executable SHA-256 `43f8c7767b05923360f1ea9abf7c6754eb75179188ad608fa379af79aa637b92`) evaluated on the unchanged pinned 17,356,747-record Smithsonian snapshot on a single Linode `g8-dedicated-32-8` (8 dedicated vCPUs, 32 GiB RAM, 1 TiB ext4, us-sea) plus 100k/10k real-data subsets. See `docs/V424-ROUND.md`, `investigation/evidence/v424/` and the updated lab report.

- Full builds (VM fallback): faithful 4,465.5 s (74.4 min) / 14.83 GiB peak RSS; search 439.4 s; sitemaps 143.9 s; complete pipeline 95.6 min; full verification PASS (1,197.7 s / 7.13 GiB). Agent 4,669.3 s (77.8 min) / 13.29 GiB peak RSS; search 427.6 s; sitemaps 125.9 s; complete pipeline 102.3 min. The 44% 5M-fixture memory reduction did not translate at 17.36M; full builds still pressure a 16 GiB host.
- Global settled no-op on 32 GiB: faithful 103.8 s / 2.75 GiB; agent 95.3 s / 1.56 GiB (v4.23: 129.1 / 157.7 s on 16 GiB). The memory cliff improved but is not solved; 64–128 GiB and 16–32 vCPU plans were rejected by Linode account plan limits in us-sea and Sydney (exact responses in `plan-probe*.json`). A net-zero tracking overlay still disables the clean low-memory path (~105–114 s, ~5–6.5 GiB).
- Targeted builds restored on both complete projects: single record/root/collection ~51–102 ms at ~10 MiB RSS; 10 targets ~152 ms; 100 targets 1.0–1.7 s; edit/restore markers and hashes pass; after global validation and tracking mutations still ~51 ms. v4.23 on the same complete faithful project measured 4.05 s / ~4.0 GiB; historical v4.22 34 ms / 10.8 MiB. v4.22-on-v4.24-state comparison was abandoned after triggering an incompatible metadata rebuild.
- 100k subset CPU scaling: faithful 23.56/13.32/7.50/5.73 s and agent 17.91/9.36/5.58/4.31 s at 1/2/4/8 threads, saturating by 8 threads (12–32 oversubscribed gave no gain); RSS 100–180 MiB. VM produced byte-identical output (112,232 / 101,169 files, 0 mismatches) and was ~1.5–2.2× faster than legacy; both migrations passed modes and portability checks on 100k/10k subsets.
- Complete agent project: 1–10,000 record updates measured in 2.75–64.2 s (10,000: prepare 17.9 s, Nift 22.4 s, search 10.4 s, wall 51.2 s; restore 12.1 s); all 10,000/10,000 markers restored, 9,818/10,000 exact pre-edit hashes (small unexplained tail reported). 100k subset batch additions/deletions 1–10,000 both modes verified with stable-shard sitemap updates (10,000 adds: faithful 10.08 s, agent 7.32 s; sitemaps <0.8 s); first-add state reconciliation ~35 s. 100k subset 115-event snapshot reconciliation cycles passed 0 problems both modes; full-corpus v4.24 snapshot cycles beyond updates were not rerun.
- Graceful cancellation on 100k subsets at 10/50/90%: signal-to-exit 119–369 ms, preserved completed pages, resumed only remaining pages, zero unnecessary rebuilds; combined time ~full build. Full 17.36M cancellation not rerun; release evidence includes 1M.
- Search facet-accounting regression test passes both schemas. Fixed `build_sitemaps.py` delta `--pages` return unpacking and `bench_incremental.py` fixture selection during round. Agent full structural verification passed (17,359,996 records, 59 pages, 0 missing/extra); final search/sitemap/accessibility support checks passed after rebuilding the search index from maintained source (438.1 s; final `agent-verify.json` rc=0). The rebuild cleared a test-mutation extra row and 203 FSG→NMAA rows moved by update events where record unitCode differed from S3 bucket directory.
- All campaign Linodes/volumes deleted and verified HTTP 404 (instance 115100765, volume 20080900); estimated cost US$5.79 for 10.34 h; lifecycle in `investigation/evidence/v424/lifecycle-summary.json` and lab report.
