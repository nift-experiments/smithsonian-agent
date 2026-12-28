# Smithsonian v4.23 engineering campaign — results and recommendations

Official **Nift v4.23.0**: Linux x86_64 archive SHA-256 `48bc477cf44857c3d6e801afb22d3f0665c19896a8bedc892df5c52f41b205c2`; extracted binary SHA-256 `0cc22a835dc22474f8b38bbfccf24e72a770856741715495fc9756d45088d2a9`. The binary was downloaded from the official GitHub v4.23.0 release and verified against the published `SHA256SUMS` before use. Nift core was not modified. Pinned Smithsonian snapshot unchanged: 13,568 files, 48,790,489,839 bytes, 17,361,470 raw records, 17,356,747 unique record identifiers, 52 units, aggregate SHA-256 `73b3843c6ca1dfcfa9ef1b89217406e1caaf3f4718268b19c77230218bf93689` (reacquired manifest matched the previous manifest for all 13,568 files).

## Hardware and environment

- Historical baseline and subset hosts: Sydney `g6-standard-6`, **AMD EPYC 7713 64-Core Processor** exposed as 6 vCPU (1 thread/core, 2.0 GHz nominal), 16,376,308 kB RAM (15.6 GiB), 496 MiB swap (8 GiB swapfile added for explicit compaction/recovery safety), Ubuntu 24.04.5, kernel `6.8.0-155-generic`, Go 1.22.2, Python 3.12.3.
- Attached data volume: 1 TiB ext4 formatted with `-i 8192` (134,217,728 inodes), mounted `noatime`.
- Three identical Sydney `g6-standard-6` hosts were used concurrently at different stages (B for faithful, C for agent, E for scaling/subsets) after the first host was replaced to recover prepared state. All instance types and region limited the campaign to 6 shared vCPUs / 16 GiB: attempts to create `g6-standard-8`, `g6-dedicated-8`, `g7-highmem-4`, `g8-dedicated-32-16`, `g8-dedicated-64-32` and larger plans returned Linode account plan limits (and au-mel returned a regional creation restriction). Higher core counts, dedicated CPU, newer CPU generations and 32/64 GiB RAM could therefore not be measured; this is a documented account limitation, not a Nift limitation.
- Raw network reacquisition took 479.7 s (previous campaign 257.8 s); prepare timings below are from the same 6-vCPU class as the previous v4.22 full run, with shared-CPU variance noted.

## Full-corpus v4.23 results (17,356,747 unique records)

| Stage | Faithful | Agent |
|---|---:|---:|
| Go preparation (pure) | 1,749.1 s · 3,786 MiB | 2,170.9 s · 4,173 MiB |
| Duplicate prepass included in wall time | 126.2 s | copied from faithful (skipped) |
| Nift full build (`build --all`, VM fallback) | 4,743.4 s (79.1 min) · 13,294 MiB | 8,180.5 s (136.3 min) · 12,355 MiB |
| Search index build | 662.4 s · 740 MiB | 990.4 s · 158 MiB |
| Sitemaps | 101.9 s · 569 MiB | 155.5 s · 497 MiB |
| Complete pipeline incl. prepare | 7,389.3 s (123.2 min) | 11,497.3 s (191.6 min) |
| Full verification (Go fast-files + support) | 1,294.6 s · 7,125 MiB PASS | 1,790.7 s · 6,805 MiB PASS |

Agent's full wall time was inflated by shared-host contention during its build (about 160% CPU share vs 220% for faithful); CPU time was 13,081 CPU-s (agent) vs 10,278 CPU-s (faithful). Historical v4.22 faithful full build was 5,444.0 s / 11,454 MiB, so v4.23 wall time improved ~13% while peak RSS rose ~16% (13.0 GiB vs 11.2 GiB). Both complete v4.23 output trees passed verification: every unique record identifier matched across raw, tracked registry, contexts, outputs and routes (0 missing, 0 extra, 0 bad URLs); search, sitemaps and accessibility checks passed.

### Incremental global validation — faithful and agent

| Measurement | Faithful v4.23 | Agent v4.23 | Prior v4.22 historical |
|---|---:|---:|---:|
| First global build after full publication | 261.4 s | 389.7 s | 273.1 / 191.9 s |
| Settled warm no-op (median; samples) | 129.1 s (109.5–140.2, n=3) | 157.7 s (142.4–189.5, n=3) | 227.0 / 149.1 s |
| `nift status` (median; samples) | 114.1 s (95.2–133.0, n=2) | 159.5 s (152.8–166.2, n=2) | 240.7 / 248.5 s |
| Cold-cache no-op | 140.5 s | 166.0 s | not previously measured at full scale |
| Warm no-op peak RSS | ~1.4–1.7 GiB | ~1.8 GiB | full validator ~7–11 GiB (subset/full evidence) |
| Full-corpus single-page global edit/revert | 141.3 / 170.7 s | 165.4 / 133.7 s | 194.2 s dirty global (3 pages) |
| Full-corpus 10-page global edit/revert | 180.0 / 210.7 s | 150.6 / 192.3 s | - |
| Targeted root (`/`) no-op | 5.1–6.3 s · 3.2 GB | 5.3–6.8 s · 2.7 GB | 0.31 s · ~15 MiB (v4.21 100k-scale benchmark) |
| Targeted record no-op | 5.1 s · 3.2 GB | wrong-name test only (root measured) | 0.29–0.43 s · ~10–300 MiB |

**Answer to the headline question:** v4.23's authoritative fast path roughly halves full-corpus validation time (~2×) and cuts resident memory to ~1.5–2 GiB on this corpus, but it does **not** reach the illustrative ~28 s / 1.6 µs-per-page target on a 16 GiB host. Actual warm validation is ~6.3–9.1 µs per tracked page at 17.36M pages, vs ~2.0 µs at 100k, ~0.9–1.2 µs at 0.5–5M and ~7.7 µs at 10M. Warm no-ops read ~5–7 GiB from disk per pass (`fs_inputs` 12–15M sectors), and cold no-ops are barely slower than warm at 17.36M, showing that the recursive inode/dentry working set exceeds the 16 GiB host's page cache. The 10M subset reproduces the sharp jump on the same host. More RAM (32/64 GiB, unavailable on this account) or a filesystem/route layout with a smaller metadata working set is the remaining lever; this is a memory/working-set limit, not a residual tracked-registry parse.

The 256-shard agent layout is **slower** for global validation than faithful's 52 unit directories on this host: ~1.8–1.9× wall time and ~3× system CPU (617–810 s vs 225–308 s). The v4.23 directory-fd cache avoids fd churn but 256 directories exceed the per-thread cache budget, so the 17M-dependency stat walk pays extra path resolution. Fewer, or differently bounded, route directories would help agent validation.

### Targeted-build regression (v4.23 core finding)

On the same complete faithful project, official v4.22.0 targeted a record in **0.034 s / 10.8 MiB**, while official v4.23.0 targeted the same page in **5.17 s / 3,194 MiB** (~150× slower, ~300× RSS). At 100k pages, v4.22 targeted edit was **0.020 s / 10 MiB** and v4.23 **0.064 s / 37 MiB** (3.2× slower); full 10-page targeted edit was 8.0 s. The behavior is reproducible on both migrations and appears to be a v4.23 targeted-open / authoritative-sidecar path regression for large compact-cache projects: the process loads or hashes the multi-GB page cache instead of taking the lightweight targeted fast path. This is a genuine core regression to raise for a maintenance investigation; it is preserved with numbers and the project shape here and was not patched in Nift core. Migration workarounds cannot recover sub-second targeted builds without avoiding the v4.23 compact authoritative cache.

### Incremental edit publication (full corpus)

| Workload | Faithful update / revert | Agent update / revert |
|---|---:|---:|
| 1 record (prepare + targeted Nift + search) | 8.31 s / 4.78 s | 10.99 s / 7.89 s |
| 10 records | 4.76 s / 4.79 s | 8.67 s / 6.00 s |
| 100 records | 10.23 s / 5.11 s | 11.53 s / 6.74 s |
| 1,000 records | 12.41 s / 6.29 s | 23.85 s / 8.41 s |

All markers were verified and reverted output hashes matched. Sitemaps are not touched for edits (URLs unchanged).

### Full-corpus batch additions and deletions (certified)

Both migrations now use **`nift track --batch`** with net-delta overlay (the faithful migration was brought to parity with agent), batched route-file rewrites once per touched unit, and a routed-page map so base/collection page existence is checked against `pages.jsonl` rather than scanning the 1.8 GB tracked registry. This removes the previous per-event full route rewrite and full tracked-registry scans. Test records were real Smithsonian records cloned from **published contexts in the canonical directory unit**; noncanonical duplicate occurrences were excluded by the new harness filter.

| Count | Faithful add / delete-added | Agent add / delete-added |
|---:|---|---|
| 1 | 15.8 / 18.5 s | 38.6 / 18.2 s |
| 10 | 24.8 / 23.4 s | 31.2 / 26.2 s |
| 100 | 112.9 / 141.3 s | 223.5 / 179.8 s |
| 1,000 | 117.9 / 114.5 s | 214.7 / 168.4 s |
| 10,000 | 184.3 / 122.0 s | 250.7 / 219.2 s |

All operations passed verification (0 missing outputs/contexts, expected markers, search cleanup, route/sitemap consistency); statistics returned exactly to 17,356,747 records and 141,149 collection names. For faithful 10,000 adds, stages were prepare 19.9 s, tracking 19.8 s, Nift targeted build 28.5 s, search update 24.5 s, sitemaps 90.6 s. Incremental sitemap regeneration is now the dominant stage for broad updates because each touched unit's shards are rebuilt; targeting touched sitemap parts or deferring sitemap maintenance is the clearest next migration-side optimisation.

Real-page deletion and restoration were also certified in both directions for 1/10/100/1,000/10,000 records (9797 successful canonical deletions restored at 10,000): faithful delete-base totals 13.8/19.8/114.6/120.8/146.8 s and restores 13.6/19.1/107.1/105.8/140.5 s; every restored output matched its original SHA-256 and statistics returned to baseline.

### Overlay growth and compaction

- Add/delete cycles left a net-zero overlay (`op_count 0`, 144-byte header) while the physical `tracked.json` retained appended/tombstoned bytes; by the end of the add/delete and delete-base/restore-base cycles it had grown from 1,803,915,399 bytes to 1,806,786,062 bytes and the overlay carried 19,594 operations (1.54 MB).
- A global build with an active overlay falls back to the full validator: after a single add, no-op/rebuild took 331.8 s / 8.8 GiB (vs ~110–140 s clean). Overlay size 1 op was enough to disable the clean fast path.
- Explicit compaction is effective but deliberately expensive: with `NIFT_TRACKING_OVERLAY_MAX_OPS` set, a 19,594-op compaction took **49.7 s / 7.09 GiB**; a second add/remove pair (forced via the documented >=8 op threshold) took 46.6 s and 42.1 s / 7.09 GiB. Canonical `tracked.json` shrank to 1,786,417,417 bytes and the overlay was removed. Budget ~50 s and ~7 GiB per explicit compaction; do not compact after every small update. A recommended strategy is a scheduled/operator-triggered compaction after a defined overlay-op or elapsed-time threshold, or after a batch if the next operation is latency-sensitive.
- Compaction invalidates the derived fast sidecar; the next validation rebuilds it (observed 270–498 s, 7–9 GiB) before subsequent clean no-ops return to the ~110–140 s range. This is an operational cost of compaction to schedule deliberately.

### Renderer, incremental mode and subset comparisons (100k real records)

| Measurement | Faithful | Agent |
|---|---:|---:|
| Legacy full build | 34.9 s · 137 MiB | 26.3 s · 111 MiB |
| VM (`fallback`) full build | 20.9 s · 146 MiB | 13.4 s · 108 MiB |
| Byte-identical legacy vs VM output | PASS (112,221 files) | PASS (101,158 files) |
| v4.23 warm no-op / status | 0.357 / 0.306 s | 0.205 / 0.208 s |
| v4.22 warm no-op / status | 0.405 / 0.406 s | 0.563 / 0.460 s |
| v4.23 global edit / targeted edit | 0.459 / 0.064 s | 0.371 / 0.033 s |
| v4.22 global edit / targeted edit | 0.420 / 0.020 s | 0.588 / 0.017 s |
| Modes no-op: modified / hash / hybrid | 0.253 / 7.875 / 1.658 s | 0.234 / 5.763 / 1.659 s |
| Mode edits (1/10/100 records) | 0.15–0.54 s | 0.14–0.65 s |

VM templating is consistently faster on both migrations and produced byte-identical output in the v4.23 100k tests (the earlier faithful multiline-indentation defect is fixed). VM remains a good opt-in `template-engine` default candidate for agent; faithful still has a small unadmitted header fallback but behaves correctly in `fallback`. Keep `incremental-mode: modified` as the persistent default; `hybrid` is the recommended cache-portable mode for cross-machine/agent caches (no-op cost ~1.6 s at 100k due metadata hashing), and `hash` is the strictest but slowest no-op (~6–8 s at 100k). Do not use `hash` for routine warm development.

### Thread scaling (100k real subset, 6-vCPU shared host)

| Threads | Full build | Peak RSS | Warm no-op |
|---:|---:|---:|---:|
| 1 | 196.4 s | 177 MiB | 1.214 s |
| 2 | 34.7 s | 145 MiB | 0.710 s |
| 4 | 20.4 s | 132 MiB | 0.455 s |
| 6 | 14.1 s | 137 MiB | 0.306 s |
| 8 | 13.7 s | 140 MiB | 0.355 s |
| 16 | 15.9 s | 138 MiB | 0.308 s |
| 32 | 15.4 s | 136 MiB | 0.322 s |

Generation saturates around 6 physical vCPUs; 8 threads gave a marginal 2.5% gain, while 16/32 threads were slower on the 6-vCPU host due to oversubscription. Memory is flat. Larger physical-core hosts were unavailable on the account; the 1→2 thread jump and the 6→8 plateau suggest I/O/metadata scheduling, not render CPU, dominates the ceiling beyond ~6 threads.

## Migration-side changes in this round

1. Faithful migration brought to v4.23 batch-tracking parity (`nift track --batch`, net-delta overlay, batched route rewrites once per unit, routed-page map; no tracked-registry scans).
2. Both migrations: `optional-content: true` committed in `.nift/config.json`; `prepare.py` creates an empty `content/` root before a clean full build so page metadata records per-page absent content rather than a shared absent `content/` root; incremental tracking removes empty content files created by `nift track --batch` when the root was previously absent, preventing all-page invalidation.
3. Both migrations: the snapshot index/compare tool rewritten to hash raw record lines rather than re-serialising canonical JSON, avoid full JSON parsing for record IDs when a direct match exists, use a bounded sliding process pool, and perform a sorted streaming merge instead of a 17M-row SQLite join. Measured full-corpus index: **394.9 s / 5.47 GiB** → **150.2 s / 109 MiB** (2.6× faster, 50× lower RSS), same record count 17,356,747 and skipped 0, same 2.1 GB index size. Full-diff and incremental event semantics were preserved and verified on the fixture.
4. `bench_incremental.py` raw picker now scans all unit JSONL files (not only `00.txt`) to support real subsets.
5. Full-corpus snapshot reconciliation, search-facet accounting fix and final post-mutation verification are recorded below.

## Full-corpus snapshot reconciliation

The snapshot tool indexes the pinned raw corpus (`index`), diffs old/new indexes into events (`diff`), and the migration `incremental.py` applies events through preparation, `nift track --batch`, targeted Nift builds, search updates and sitemap maintenance. Controlled new snapshots were created by hardlinking all 13,568 files and copying only the modified NMAH shard. All scenarios ran at the complete 17.36M-record scale, and every affected output, context, search record, route inventory and unit sitemap was checked; restorations were verified against original SHA-256 output hashes and returned statistics to 17,356,747 records. After the facet-accounting fix below, post-fix weekly and larger cycles also verified exact global facet sums, and final `verify_support --all` passed on both projects (faithful 521.2 s, agent 500.6 s; search, sitemaps and accessibility all clean).

| Scenario | Index | Diff | Incremental apply | Restore | Result |
|---|---:|---:|---:|---:|---|
| Unchanged snapshot | 161.7 s / 118 MiB | 205.5 s / 51 MiB, 0 events | 270.0 s no-op build | - | PASS, 0 problems |
| Weekly update: 100 updates + 10 adds + 5 deletes | 164.5 s / 108 MiB | 484.3 s / 50 MiB, 115 events | 20.1 s (prepare 5.9 s, track 0.1 s, Nift 6.4 s, search 0.4 s, sitemaps 7.3 s) | 18.1 s | PASS, 0 problems; hashes/search/routes/sitemaps restored; facets exact |
| Larger update: 1,000 updates + 50 adds + 50 deletes | 159.0 s / 117 MiB | 401.1 s / 50 MiB, 1,100 events | 27.3 s (prepare 7.8 s, track 0.2 s, Nift 9.6 s, search 2.2 s, sitemaps 7.4 s) | 20.7 s | PASS, 0 problems; hashes/search/routes/sitemaps restored; facets exact |

The unchanged-snapshot apply took 270 s because the mutable project state carried page-cache delta metadata from earlier mutation/recovery cycles and fell back to full validation; weekly and larger updates used targeted builds. Withdrawals were verified absent from output, route files, search indices and unit sitemaps, then restored byte-identically. Repeated cycles (weekly then larger, apply+restore each) kept statistics at 17,356,747 records and 141,149 collection names; the net-zero overlay still retained 110 operations at the end, so deliberate compaction remains a scheduled maintenance step. Full-corpus interrupted-build recovery was exercised operationally: an aborted validation left `.unfinished`; the repair attempt exceeded 16 GiB RAM and was OOM-killed; a controlled validation then recovered the tree with 643/13,228 stale-page rebuilds. Repair at this scale should be planned for >16 GiB RAM or swap.

Final global verification after cumulative mutation cycles found facet-counter drift in the sharded search database even though record and FTS counts were exact: unit/type facet sums were 1,959 below the record total. The bug was in `update_search.py`, which decremented facet counters from the event payload before confirming the row existed in that shard, so delete/update events for non-indexed rows could undercount. The fixed code derives deltas from rows actually stored and removes counts only for existing rows; a fresh full search rebuild (694.9 s / 740 MiB) and post-fix weekly (115-event) and larger (1,100-event) apply/restore cycles then preserved exact facet sums.


## Limits and next steps

- Cannot measure 32/64 GiB RAM, dedicated CPU or newer CPU generations on this account; global validation's remaining cost is strongly consistent with a >16 GiB metadata working set and should be retested on 32–64 GiB hosts before concluding v4.23's fast path is fully characterised.
- v4.23 targeted-build regression on large compact-cache projects is a core maintenance item; see numbers above. Migration cannot work around it without bypassing the compact authoritative cache.
- Full-corpus add/delete is now certified, but compaction is operator-scheduled (~50 s / ~7 GiB) and should not be performed after every update.
- Incremental sitemap regeneration dominates broad add/delete (90–130 s for 10k records across units); targeted sitemap parts or deferred daily sitemap rebuilds are recommended next migration work.
- All candidate databases/public outputs remain outside Git; only compact measurement JSON and code/docs are committed.
