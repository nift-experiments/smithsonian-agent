# Smithsonian Open Access v4.24 final correctness, reliability and high-memory round

Official release: **Nift v4.24.0**, Linux x86_64 archive SHA-256 `704d397fd8b7c1a41c6f0eb39b211e19b94f6b0acac6b208bacb10f297f2e642`, extracted executable SHA-256 `43f8c7767b05923360f1ea9abf7c6754eb75179188ad608fa379af79aa637b92`. Nift core was not modified.

This round resolves the correctness defects exposed after the December v4.24 campaign, re-measures the complete publications on 4-vCPU/90-GiB high-memory hosts with explicit cgroup limits, and conducts full-corpus cancellation, update, add/delete and restoration tests. It supersedes the earlier headline counts and the unsupported search/restoration explanations in `docs/V424-ROUND.md`.

## Snapshot and count correction

- Current S3 acquisition: `13,568` JSONL objects, `48,803,123,483` bytes. The local manifest has `13,568` entries and every object SHA-256 was verified during acquisition.
- Raw occurrences: **17,364,719**. Unique record identifiers published: **17,359,996**. Duplicate policy skips **4,723** later occurrences. Units: **52**.
- This corrects the earlier report headline **17,356,747** and snapshot figures `17,361,470` records / `48,790,489,839` bytes. Those were from the older 25 December acquisition analysed in an earlier round; the actual v4.24 preparation reports already recorded `17,359,996` unique records and `48,803,123,483` bytes. The public report is corrected to the current snapshot.
- Unique record types: `edanmdm` 14,532,164; `ead_component` 2,800,963; `ead_collection` 26,869 (sum 17,359,996). Collection pages: 141,179 faithful, 0 agent. Routes: 17,501,234 faithful, 17,360,055 agent.

## Duplicate canonicalisation and root cause

- Exhaustive raw scan over all 17,364,719 occurrences found **0** cases where the top-level record `unitCode` differs from its S3 bucket directory. The earlier claim that 203 records had mismatched `unitCode` was wrong.
- All 4,723 duplicate identifiers are cross-bucket copies: the skipped occurrences are in `NMAA` (4,718), `SIA` (4), and `AAA` (1), with canonical source records in `FSG` (4,718), `SIA` (4), and `AAA` (1). Example: `fsg_F1907.115` exists in both FSG and NMAA; the canonical occurrence is the FSG one.
- Canonical rule: first occurrence in sorted `(unit, filename, line)` order. The generated `generated/duplicate-canonical.json` maps each duplicate record ID to its canonical unit (4,723 entries), and `duplicate-skip.json` records exact skip keys.
- Previous failure mechanism reproduced on the 10,000-record test: `iter_raw_records` sampled records round-robin and could select the non-canonical NMAA copy for agent routes (whose paths depend only on record ID). Applying that event moved the agent context/search row from FSG to NMAA and put the record in the wrong search shard; restoring the NMAA copy did not restore the original FSG state, producing HTML hash mismatches (182/10,000) and shifting 203 search rows from FSG to NMAA. This was a duplicate-policy bug, not a raw metadata inconsistency.

### Fixes in both `smithsonian` and `smithsonian-agent`

- `scripts/find_duplicates.py`: writes `generated/duplicate-canonical.json` as well as skip keys/report.
- `scripts/prepare_go/main.go`: initial prepare groups route/search output by `rec.Unit` per unit; change-event schema includes `old_unit`; incremental processing loads the canonical-duplicate map, ignores non-canonical duplicate events (`ignored_duplicates`), resolves the canonical record, handles unit/name/page moves, context/output/route/tracked updates, reports `route_move_units` and `route_moves`; both binaries compile cleanly.
- `scripts/incremental.py`: sitemaps rebuilds full unit sets for `route_move_units`; fixed prior delta `--pages` argument bug.
- `scripts/snapshot_reconcile.py`: update events include `old_unit`.
- New `scripts/make_restore_events.py`: derives canonical/current/desired units and `old_unit` for restoration events.
- `scripts/bench_incremental.py`: fixture selection skips non-canonical duplicate occurrences.
- Added regression tests in both repositories: `scripts/test_duplicate_policy.py`, `scripts/test_search_unit_movement.py`; existing `scripts/test_facet_accounting.py` retained. All pass.
- Manual remote FSG/NMAA subset integration verified: duplicate NMAA event ignored, canonical FSG update/restore byte-exact, intentional FSG↔NMAA moves update context, route, page, search shard and unit sitemap and restore exactly (`route_move_units ['fsg','nmaa']`).

## Hosts, full builds and high-memory global validation

Two temporary high-memory Linodes in us-sea: `g7-highmem-4` (4 dedicated vCPU, 90 GiB RAM, US$0.36/h) each with a 1 TiB ext4 data volume (`-i 8192`, noatime, US$0.14027/h).

- `big` instance `115142028`, volume `20089503`, created 2026-12-29 04:36 UTC.
- `big2` instance `115153948`, volume `20092275`, created 2026-12-29 07:53 UTC.

Preparation with 4 workers on fixed scripts:

| Mode | Host | Prepare | Records | Routes |
|---|---|---:|---:|---:|
| Faithful | big2 | 1,868.2 s | 17,359,996 | 17,501,234 (141,179 collection pages) |
| Agent | big | 2,027.9 s | 17,359,996 | 17,360,055 |

Agent reference full build on `big` (4 vCPU, 90 GiB, `NIFT_VM_TEMPLATES=fallback`, `build --all`): **6,002.15 s (100.0 min)**, maxRSS **15,395,056 KiB (14.68 GiB)**, sampled tree peak **15,389,936 KiB**, cgroup peak **67.40 GB** (file 45.35 GiB peak sample, final slab 10.06 GB). This confirms full-corpus build memory remains about 14-15 GiB on the current snapshot; lowering vCPUs did not lower memory.

High-memory controlled global no-op on the complete agent project (`build` after full publication, `NIFT_VM_TEMPLATES=fallback`; cgroup v2 `memory.max` with swap 0; cold runs drop caches):

| Limit | Cold | Warm | Status | Warm maxRSS | Cold fs_inputs | Cgroup peak |
|---|---:|---:|---:|---:|---:|---:|
| 16 GiB | 306.35 s | 439.61 s | 423.17 s | 0.78 GiB | 24.0 M | 16.0 GiB (max events 15,606-72,583) |
| 32 GiB | 144.34 s | 31.81 s | 31.54 s | 2.79 GiB | 18.4 M | 31.4 GiB (no max events) |
| 64 GiB | 142.29 s | 31.44 s | 33.23 s | 2.79 GiB | 18.4 M | 31.4 GiB |
| 90 GiB unrestricted | 144.35 s | 31.22 s | 31.18 s | 2.79 GiB | 18.4 M | n/a |

- The measured working set is **31.4 GiB**: about 24.3 GB kernel slab (dentry/inode) plus 9.4 GB file cache. At 16 GiB Linux reclaims this working set repeatedly: 3.6-7.9 million file workingset refaults, 15,000-72,000 cgroup max events, and 14× slower warm no-op (439.6 s vs 31.2 s). 32 GiB is sufficient for the settled warm pass; 64 and 90 GiB provide no further speed-up.
- Cold start is bounded by metadata I/O (18.4 M file-system inputs, ~142-144 s) at 32 GiB and above; adding RAM does not remove that cost. A first build after the full reference build took **80.48 s** with `fs_inputs=54,032`, while the settled repeated warm pass took **31.2 s**. The earlier report's `95.3 s` figure is superseded by this controlled limit series; memory headroom above 32 GiB does not make full-corpus validation cheap.
- `agent-highmem-global.json`, `agent-reference-fullbuild.json`, `agent-first-global-after-fullbuild.json`, `agent-prepare-report.json`, `faithful-prepare-report.json`, `unit-mismatch-scan.json`, duplicate reports and all subsequent evidence are stored under `smithsonian-final-work/evidence/final/` and copied into both repositories below.

## Full-corpus cancellation, maintenance and restoration

### Full-corpus cancellation and recovery

SIGTERM was sent at the 50% progress mark of `nift build --all` on the complete projects after cleaning caches/outputs; an ordinary `nift build` then resumed the preserved state.

| Mode | Cancel wall | SIGTERM→exit | Preserved | Remaining | Resume wall | Rebuilt | Unnecessary | Combined | Resume peak RSS | Sample changed |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Faithful | 3,398.5 s (56.6 min) | 99.4 s | 8,750,811 | 8,750,423 | 3,407.4 s (56.8 min) | 8,750,423 | 0 | 6,805.9 s (113.4 min) | 20,590,972 KiB (19.6 GiB) | 0 / 2,000 |
| Agent | 2,967.3 s (49.5 min) | 94.1 s | 8,680,319 | 8,679,736 | 3,078.5 s (51.3 min) | 8,679,736 | 0 | 6,045.8 s (100.8 min) | 17,241,284 KiB (16.4 GiB) | 0 / 2,000 |

- Exactly the remaining pages were rebuilt (0 unnecessary), and both completed output inventories match the complete route counts: faithful 17,501,234 HTML / 17,501,236 files; agent 17,360,055 HTML / 17,360,057 files.
- Critical finding: on the full corpus SIGTERM→exit took **94–99 s**, not the 120–370 ms measured on 100k subsets. Orchestration must allow this graceful shutdown/flush interval. Resumed full builds also peaked at **16.4–19.6 GiB**, above fresh-build peak RSS (~14.7 GiB agent; 14.8 GiB faithful historical reference), so recovery needs more memory headroom than a clean build.

### Full-corpus maintenance, search and sitemaps (after resumable full build)

Both complete projects were restored to full output by the cancellation/resume run above, then search and sitemaps were rebuilt from the maintained source and tested.

| Mode | Search build | Sitemaps | Update 10,000 | Restore 10,000 | Add 1,000 | Delete added | Delete base | Restore base | Search after | Sitemaps after |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Faithful | 746.1 s · 741 MiB | 152.7 s · 17,501,234 URLs | 108.9 s (prep 17.3 / Nift 75.8 / search 15.2) | 36.6 s · 10,000/10,000 hashes | 15.0 s stages · 1,000 verified | 27.0 s stages · 1,000 verified | 30.4 s stages · 1,000 verified | 14.0 s stages · 1,000/1,000 hashes | 17,359,996 records · FTS exact · facets exact | 151.6 s · 17,501,234 URLs · 451 files · 67,566,344 bytes |
| Agent | 720.4 s · 159 MiB | 130.4 s · 17,360,055 URLs | 103.2 s (prep 34.6 / Nift 61.5 / search 6.5) | 23.8 s · 10,000/10,000 hashes | 11.0 s stages · 1,000 verified | 21.7 s stages · 1,000 verified | 27.2 s stages · 1,000 verified | 9.6 s stages · 1,000/1,000 hashes | 17,359,996 records · FTS exact · facets exact | 128.7 s · 17,360,055 URLs · 448 files · 93,684,569 bytes |

- Every 10,000-record update marker appeared in both HTML and search titles (10,000/10,000); restoration removed all markers and matched 10,000/10,000 pre-edit HTML hashes. The earlier v4.24 10,000-update result of 9,818/10,000 was caused by non-canonical duplicate selection and is superseded.
- Full-corpus add 1,000 -> verify -> delete added -> verify -> delete base -> verify -> restore base -> verify passed all output, context, search and marker checks with zero bad targets. Base restoration matched 1,000/1,000 pre-delete HTML hashes and search checks passed for all 1,000 records. Sitemap full rebuild after restoration returned exactly the baseline URL count, file count and byte size; search totals/FTS/facet sums matched 17,359,996 exactly.
- Post-maintenance full builds: the first ordinary `nift build` was not a zero-rebuild no-op. It reported `page build metadata changed` and rebuilt **1,056 agent pages / 1,646 faithful pages** once (wall 98.7 s / 109.3 s; maxRSS 9.33 / 10.35 GiB). A second build was zero-rebuild but still took **57.2 s agent / 61.5 s faithful** (742,912 / 165,376 FS inputs, maxRSS 7.59 / 8.73 GiB), slower than the 31.2 s clean-instance agent baseline. The tracked overlay retained 2,000 ops (131-157 KB overlay against 1.45-1.80 GB tracked ledgers). Content restoration is exact; production maintenance should explicitly compact the overlay before expecting a clean settled no-op.
- Warm no-op/status immediately after resume and before maintenance: faithful 130.5 s / 7.45 GiB and 44.5 s; agent 73.5 s / 6.32 GiB and 31.7 s (first post-build pass, before a second warm pass). The controlled agent limit series in the previous section gives the settled 31.2 s clean baseline.

## Corrections to the December campaign record

- Current unique records **17,359,996** (not 17,356,747); raw occurrences 17,364,719; bytes 48,803,123,483; units 52.
- The "203 unitCode/bucket mismatches" explanation and the claim that those rows genuinely moved FSG→NMAA were incorrect. There are zero raw unitCode/bucket mismatches; the defect was non-canonical duplicate selection. Canonical FSG/SIA/AAA copies are authoritative and were restored exactly by the fix.
- The earlier "settled no-op ~95-104 s" comparison is replaced by the controlled 16/32/64/90 GiB series above. The earlier 10,000-update restoration result (9,818/10,000 hashes) reflected duplicate-policy contamination and is superseded by the corrected full-corpus update/restore result recorded above.
- Faithful full-corpus maintenance/cancellation and high-memory repeat results are measured in this round rather than inferred from 100k subsets. The maintenance runs leave a 2,000-op tracking overlay and a one-time aggregate-page reconciliation; explicit compaction was not run.

## Limitations

- Agent high-memory matrix is complete; faithful high-memory had no full limit sweep (limited to full build/cancellation and warm checks after reuse of the same 90 GiB host class). Cold no-ops still cost ~2.4 min and settled warm no-ops ~31 s per complete pass at 17.36M records; 90 GiB did not remove the fixed metadata pass.
- Full clean faithful reference build was not repeated separately from its interrupted/resumed full build; faithful full-build/cancellation numbers describe that run on 4 vCPU, while the prior 8-vCPU reference remains historical evidence.
- No Smithsonian live systems were contacted; metadata only, no media binaries; no Smithsonian endorsement.

## Reproduction

Commands and scripts are in `smithsonian-final-work/scripts/` and in both repository `scripts/` trees; evidence is in `evidence/final/` locally and `investigation/evidence/v424-final/` in the repositories. All campaign instances and volumes were deleted after evidence capture; lifecycle and cost are recorded in `evidence/final/lifecycle.json` and below.

## Infrastructure lifecycle and cost

| Resource | ID | Plan / size | Created (UTC) | Hours | Estimated cost | Teardown |
|---|---|---|---:|---:|---:|---|
| Linode `big` | 115142028 | g7-highmem-4 (4 vCPU / 90 GiB) | 2026-12-29 04:36 | 6.53 | $2.35 | deleted; API HTTP 404 confirmed |
| Linode `big2` | 115153948 | g7-highmem-4 (4 vCPU / 90 GiB) | 2026-12-29 07:53 | 3.24 | $1.17 | deleted; API HTTP 404 confirmed |
| Volume `big` | 20089503 | 1 TiB ext4 | 2026-12-29 04:36 | 6.53 | $0.92 | deleted; API HTTP 404 confirmed |
| Volume `big2` | 20092275 | 1 TiB ext4 | 2026-12-29 07:53 | 3.24 | $0.45 | deleted; API HTTP 404 confirmed |

Estimated total final-campaign infrastructure cost: **US$4.89**. Combined with the prior v4.24 campaign (US$5.79), campaign spend remains within the additional US$10-20 target. Billing-rounded invoices may differ. No plan-probe instances were created in this round.
