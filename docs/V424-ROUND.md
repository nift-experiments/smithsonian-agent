> **Corrigendum (final correctness and reliability round).** The current snapshot has 13,568 objects / 48,803,123,483 bytes, 17,364,719 raw occurrences and **17,359,996 unique records**; the earlier 17,356,747 / 17,361,470 / 48,790,489,839 headline came from an older acquisition. The duplicate/search explanation below is superseded: there are zero raw unitCode/bucket mismatches; 4,723 cross-bucket duplicate IDs were selected non-canonically. See [V424-FINAL-ROUND.md](V424-FINAL-ROUND.md), `investigation/evidence/v424-final/`, and the corrected public report for the root cause, fixes, 16/32/64/90 GiB memory series, full-corpus cancellation and maintenance results.

# Smithsonian Open Access v4.24 engineering and hardware scaling round

Official release: **Nift v4.24.0**, Linux x86_64 archive SHA-256 `704d397fd8b7c1a41c6f0eb39b211e19b94f6b0acac6b208bacb10f297f2e642`, extracted executable SHA-256 `43f8c7767b05923360f1ea9abf7c6754eb75179188ad608fa379af79aa637b92`. Nift core was not modified.

Pinned dataset: `ol_dump`/EDAN `metadata/edan/` snapshot, 17,361,470 raw records / **17,356,747 unique identifiers**, 52 units, 48,790,489,839 bytes, aggregate SHA-256 `73b3843c6ca1dfcfa9ef1b89217406e1caaf3f4718268b19c77230218bf93689`.

## Host and infrastructure limits

- One temporary Linode: `g8-dedicated-32-8` (8 dedicated vCPUs, AMD EPYC 9845, 32 GiB RAM, us-sea) plus 1 TiB ext4 data volume (`-i 4096`, noatime). Instance US$0.42/h, volume US$0.14027/h.
- Larger plans **rejected by Linode account plan limits** in both us-sea and ap-southeast (Sydney): `g8-dedicated-32-16`, `g8-dedicated-64-32`, `g8-dedicated-128-32`, `g7-dedicated-32-16`, `g7-highmem-8`. Exact API responses are in `investigation/evidence/v424/plan-probe*.json`.
- Therefore the requested 16/32-vCPU and 64/128 GiB experiments were not possible; max deployable was 8 dedicated vCPUs / 32 GiB.

## Full builds and full pipeline

| Mode | Prepare | Nift full build | Full-build peak RSS | Search build | Sitemaps | Complete pipeline |
|---|---:|---:|---:|---:|---:|---:|
| Faithful | 685.9 s · 4.75 GiB | 4,465.5 s (74.4 min) | 15,184.7 MiB (14.83 GiB) | 439.4 s | 143.9 s | 5,734.7 s (95.6 min) |
| Agent | 915.9 s · 5.30 GiB | 4,669.3 s (77.8 min) | 13,608.5 MiB (13.29 GiB) | 427.6 s | 125.9 s | 6,138.8 s (102.3 min) |

- Full builds used `NIFT_VM_TEMPLATES=fallback` and `build-threads: -1` (8 threads on this host). Faithful complete verification passed in 1,197.7 s / 7,127 MiB (fast-files structural/counting verifier over every context, route and output + 240-record sample + search/sitemap/a11y checks). Agent verification outcome is recorded in `agent-verify.json` in the evidence set.
- v4.23 historical full builds ran on 6 shared vCPUs / 16 GiB: faithful 4,743.4 s / 13,294 MiB, agent 8,180.5 s / 12,355 MiB (agent under host contention). Cross-campaign wall/RSS comparisons are not controlled A/B measurements.
- The 44% full-build memory reduction measured on the 5M engineering fixture did **not** translate at 17.36M: measured peak process RSS remained 14.83 GiB faithful / 13.29 GiB agent (sampled tree peaks 15.6 / 13.65 GiB; cgroup peaks 25.5 / 16.0 GB including file cache). Full builds still pressure a 16 GiB host.

## Global incremental validation and memory

Clean authoritative settled no-op on the complete projects, 8 dedicated vCPUs / 32 GiB:

- Faithful: **103.8 s**, 2.75 GiB RSS (`global_settled_before` in targeted suite).
- Agent: **95.3 s**, 1.56 GiB RSS (`global_settled_before` in targeted suite).
- v4.23 historical on 6 shared vCPUs / 16 GiB: 129.1 s / 157.7 s. 32 GiB improves warm validation by ~19% / ~40% but does not remove the ~100 s full-corpus pass or restore linear scaling. 64/128 GiB could not be tested.
- Exploratory post-mutation/state-transition runs were noisy (~33–114 s at ~5.2–6.5 GiB RSS) and are retained raw in `agent-global.json` but excluded from the clean settled comparison; remove or compact overlays deliberately and allow state to settle before timing.
- Subset global no-ops: faithful 0.354 s at 1 thread → 0.152 s at 8 threads; agent 0.304 s → 0.152 s on 100k.

## CPU scaling on 100k subsets

Full builds (100k real-data subset; 112,230 faithful routes / 101,167 agent routes), 8-vCPU host, warm 1-thread values:

| Threads | Faithful build | Agent build | Faithful pages/s | Agent pages/s | Build RSS (faithful / agent) |
|---:|---:|---:|---:|---:|---:|
| 1 | 23.56 s | 17.91 s | 4,763 | 5,651 | 177 / 136 MiB |
| 2 | 13.32 s | 9.36 s | 8,424 | 10,814 | 146 / 114 MiB |
| 4 | 7.50 s | 5.58 s | 14,964 | 18,144 | 148 / 105 MiB |
| 8 | 5.73 s | 4.31 s | 19,575 | 23,497 | 129 / 102 MiB |
| 12 | 5.88 s | 4.31 s | 19,086 | 23,483 | 125 / 99 MiB |
| 16 | 5.89 s | 4.26 s | 19,056 | 23,736 | 123 / 99 MiB |
| 24 | 5.95 s | 4.00 s | 18,868 | 25,267 | 120 / 100 MiB |
| 32 | 5.89 s | 4.16 s | 19,056 | 24,308 | 122 / 100 MiB |

Both migrations scale well to 4–8 threads then saturate; oversubscribing 12–32 threads gives no further gain. Peak RSS stays roughly 100–180 MiB on 100k. No 16/32-core host was available for a complete-corpus scaling sweep. The first faithful 1-thread run was cold-cache (64.8 s, CPU 28.7 s); the warmed repeat is shown. Agent 1-thread showed run-to-run disk/IO variance (17.9 s warm vs 48.6 s under background writeback); the scaling endpoint (8 threads) and 4–32 thread plateau were stable.

## Targeted builds restored

Complete projects, 17.36M routes, v4.24.0, measured via the same `/usr/bin/time` harness (includes harness launch overhead; release fixture measurements show ~10 ms native):

| Operation | Faithful | Agent |
|---|---:|---:|
| Single record target (`nift build <record>`) | 51.1 ms · 10.3 MiB | 51.2 ms · 10.3 MiB |
| Root target (`nift build /`) | 51.0 ms | 51.0 ms |
| Collection page target | 51.0 ms | n/a (agent has no collection pages) |
| Institution/unit page target | 51.0 ms | n/a (not found in fixture selection) |
| 10 explicit targets | 152.5 ms | 152.3 ms |
| 100 explicit targets | 1,016.6 ms | 1,677.4 ms |
| Record edit → targeted rebuild (marker present) | 51.4 ms | 51.1 ms |
| Record restore (hash restored) | 51.2 ms | 51.1 ms |
| Record target after global validation | 152.7 ms | 152.5 ms |
| Record target after tracking mutation | 51.2 ms | 51.2 ms |
| Root target after tracking mutation | 51.1 ms | 51.0 ms |

- Same complete faithful project with v4.23 binary measured **4,051.5 ms** median (samples 10.1 s, 4.22 s, 4.05 s) at ~4.0 GiB RSS before the incompatible v4.22 binary was stopped (swapping v4.22 onto v4.24 state triggered a full metadata rebuild and was abandoned; historical v4.22 value remains 34 ms / 10.8 MiB from the v4.23 campaign).
- v4.24 therefore restores ~80× faster and ~390× lower-RSS targeted builds versus v4.23, close to the historical v4.22 target. Edit markers, restore hashes, post-global and post-tracking targeted builds all pass.

## VM templating, modes and portability

100k subset, same 8-vCPU host:

| Mode | Legacy build (t=8) | VM build (t=8) | Leg/VM RSS | Parity | VM targeted | Edit/restore |
|---|---:|---:|---:|---|---:|---|
| Faithful | 12.63 s | 5.77 s | 127 / 126 MiB | identical, 112,232 files, 0 mismatches | 51.3 ms | PASS / PASS |
| Agent | 13.99 s | 4.41 s | 102 / 100 MiB | identical, 101,169 files, 0 mismatches | 51.1 ms | PASS / PASS |

VM full-build scaling (threads): faithful 23.57 / 12.51 / 7.35 / 5.77 s at 1/2/4/8; agent 17.61 / 9.34 / 5.47 / 4.41 s. VM is ~1.5–2.2× faster than legacy at t=8 and remains byte-identical.

Incremental modes on 100k (noop median; 1 / 100 / 1,000-record edit pipeline):

| Mode | modified | hash | hybrid |
|---|---|---|---|
| Faithful | 0.092 s; 0.08 / 0.24 / 1.32 s | 5.156 s; 0.10 / 0.25 / 1.66 s | 0.630 s; 0.09 / 0.37 / 2.72 s |
| Agent | 0.130 s; 0.20 / 0.23 / 1.11 s | 3.782 s; 0.08 / 0.26 / 1.50 s | 0.541 s; 0.08 / 0.26 / 1.52 s |

Portability and recovery on 10k subsets (all modes, both migrations): relocation preserves hashes; changed context mtimes rebuild in modified but not hash/hybrid; missing caches and corrupted metadata recover; interrupted builds resume; incremental preparation markers restore. Exact figures are in `portability-*.json`. Full 17.36M relocation was not rerun.

## Full-corpus update pipeline and 100k batch/snapshot cycles

Full complete agent project, 1–10,000 record updates (prepare → track --batch → targeted Nift → search update; restore afterwards):

| Records | Update wall | Prepare | Nift | Search | Marked | Restore wall | Restored hashes |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 2.75 s | 0.04 s | 0.08 s | 2.52 s | 1/1 | 0.10 s | 1/1 |
| 10 | 5.64 s | 0.06 s | 0.17 s | 5.34 s | 10/10 | 0.25 s | 10/10 |
| 100 | 64.20 s | 3.48 s | 1.21 s | 59.42 s | 100/100 | 0.86 s | 98/100 |
| 1,000 | 12.06 s | 4.58 s | 5.11 s | 2.24 s | 1,000/1,000 | 1.92 s | 981/1,000 |
| 10,000 | 51.22 s | 17.90 s | 22.43 s | 10.42 s | 10,000/10,000 | 12.14 s | 9,818/10,000 |

- All update markers were applied; all marker strings were removed on restore. Hash-restoration counts are exact for 1/10 and 98–98.2% for larger batches (a small tail differed from pre-edit byte hashes despite markers being absent; this is reported rather than rounded up). No update event is included in these times for sitemap changes (URL set unchanged).
- 100k subset batch additions/deletions, both modes, 1/10/100/1,000/10,000 records: all verified (outputs/contexts/search/sitemap URL sets), with batch-summary timings. 10,000 additions faithful total 10.08 s (prepare 2.47, track 0.58, Nift 1.91, search 3.91, **sitemaps 0.79 s**) and deletes 4.59 s (**sitemaps 0.31 s**); agent 10,000 additions 7.32 s, deletions 3.23 s, sitemaps 0.65 s / 0.17 s across the same shard sets; all verification checks passed. The first single-record add in each mode incurred a ~35 s state-reconciliation fallback (36.0 s faithful / 35.6 s agent); subsequent batch adds took 0.6–10.1 s. New stable-hash base + delta sitemap shards avoid rewriting every unit sitemap on a small change. v4.23 full-corpus 10,000 additions spent 90.6 s in sitemap regeneration; a complete-corpus v4.24 10,000-event sitemap timing was not isolated because full-corpus batch deletion was not rerun.
- Weekly-style snapshot reconciliation on 100k subsets (100 updates + 10 adds + 5 deletes, 115 events): both modes index/diff/apply/restore with **0 problems**; full output hashes, routes, search/facets and sitemap URL sets restored. Full-corpus 115/1,100-event cycles remain certified in v4.23 historical evidence; v4.24 full-corpus snapshot cycle was not rerun on the 32 GiB host.

## Graceful cancellation

100k subsets, SIGTERM at 10%, 50%, 90% of `nift build --all`; ordinary `nift build` resume:

| Mode/point | Cancel wall | Signal→exit | Preserved | Resume wall | Rebuilt | Unnecessary | Combined | Resume RSS |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Faithful 10% | 0.91 s | 125 ms | 11,528 | 5.29 s | 100,702 | 0 | 6.21 s | 204 MiB |
| Faithful 50% | 2.91 s | 264 ms | 56,530 | 3.21 s | 55,700 | 0 | 6.13 s | 153 MiB |
| Faithful 90% | 4.96 s | 368 ms | 101,818 | 1.16 s | 10,412 | 0 | 6.11 s | 124 MiB |
| Agent 10% | 0.77 s | 119 ms | 10,487 | 4.07 s | 90,680 | 0 | 4.84 s | 155 MiB |
| Agent 50% | 4.69 s | 230 ms | 51,031 | 7.47 s | 50,136 | 0 | 12.16 s | 118 MiB |
| Agent 90% | 3.73 s | 369 ms | 92,411 | 1.05 s | 8,756 | 0 | 4.78 s | 103 MiB |

All points preserved completed pages, resumed only remaining pages (rebuilt = total routes − preserved), and recorded zero unnecessary rebuilds; `.nift/failed.json` did not appear for these clean cancellations, so pending counts were derived from total routes. Combined cancel+resume is ~the same as an uninterrupted build (not faster); recovery RSS is modest on these subsets (103–204 MiB). Full 17.36M cancellation was not run; v4.24 release evidence includes 1M cancellation/recovery.

## Correctness and defects

- Faithful full verification passed (fast-files structural/counting + 240-record content sample + search/sitemap/accessibility). Agent verify result in `agent-verify.json`.
- Search facet-accounting regression: `scripts/test_facet_accounting.py` passes in both repos (faithful and agent schemas; ghost delete/update events decrement no facets).
- `build_sitemaps.py` delta `--pages` unpacking defect found and fixed during the round; `bench_incremental.py` fixture selection now filters to records whose generated context exists. Both fixes are retained.
- Search unit accounting: 203 records whose raw record `unitCode` differs from their S3 bucket directory were moved from FSG to NMAA search shards by the update events (and remained there after the raw-record restore); the maintained search source was rebuilt completely from source (426–439 s) to restore exact baseline counts/facets. Migration update scripts should reconcile directory/record unit assignment before relying on per-unit search updates for these records. A failed batch-add test also left one temporary search row; the rebuild cleared both artifacts, and final verification then passed.
- Cross-version binary tests on v4.24 state are unsafe: running v4.22 targeted build invalidated the faithful compact metadata cache and triggered a full metadata rebuild that was stopped rather than waited out. v4.22/v4.23 comparisons use same-session v4.23 samples plus preserved historical v4.22 evidence.

## Limitations

64–128 GiB / 16–32 vCPU hardware remained account-blocked; global validation still ~95–104 s at 17M and the memory cliff is improved, not solved. Full-build memory did not fall at 17M. Broad search latency (~2.4 s p95 v4.23) was not re-optimised in v4.24. Full-corpus v4.24 additions/deletions and snapshot cycles beyond 10k updates were not all rerun; subset and complete-agent evidence scopes are stated above. Faithful maintenance/mode/VM/cancellation matrices beyond its complete build, verification, targeted and no-op measurements are 100k/10k subset evidence after the cache incident. No Smithsonian contact or endorsement; metadata only, no media binaries.

## Reproduction

`/data/projects/{faithful,agent}` were produced from the pinned snapshot using the repository scripts; keep `.nift` state out of Git. Benchmark scripts are in both repositories (`scripts/`) and in `smithsonian-v424-work/scripts/` locally; raw compact evidence is in `investigation/evidence/v424/`. All Linodes and volumes belonging to this campaign were deleted and confirmed HTTP 404 (instance 115100765, volume 20080900); estimated total infrastructure cost US$5.79 for 10.34 h on one 8-vCPU/32 GiB dedicated instance plus its 1 TiB volume.
