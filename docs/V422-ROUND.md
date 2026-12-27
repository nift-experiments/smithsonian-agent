# Smithsonian v4.22 optimisation campaign — recommendations and limitations

Official v4.22.0 binary: `3e890ff16455873af590fdd774615d02642ab04fb7233887c93ab103f69d8f47` (archive `5b64df15…`). v4.21 binary preserved: `38185e85…`. Snapshot unchanged: 17,361,470 raw / 17,356,747 unique records, 48,790,489,839 bytes.

## Full-corpus results (17,356,747 records, single Sydney g6-standard-6)

| Phase | Agent | Faithful |
|---|---:|---:|
| Preparation | 1,772.6 s / 4,110 MiB | 1,419.7 s / 4,000 MiB |
| Nift full build (VM fallback) | 5,839.5 s / 11,226 MiB | 5,444.0 s / 11,454 MiB |
| Search index build | 847.1 s / 19.05 GB | 663.9 s / 18.70 GB |
| Sitemaps | 85.5 s | 87.5 s |
| Complete pipeline | 8,546.2 s (142.4 min) | 7,615.1 s (126.9 min) |
| Settled full no-op (5×, zero rebuilt) | 140–203 s, median 149 s | 172–263 s, median 227 s |
| First incremental after full publication | 191.9 s, 0 rebuilt | 273.1 s, 0 rebuilt |
| Dirty global (3 touched contexts) | 163.7 s, 3 rebuilt | 194.2 s, 3 rebuilt |
| Status | 248.5 s | 240.7 s |
| Native targeted record rebuild | 0.430 s | 0.292 s |
| Native forced targeted repeat | 0.028 s | 0.010 s |

Agent full publication missed the 90-minute objective by 7.4 min; faithful completed in 90.7 min (previous v4.21 attempt stopped at 6.45M files after 96 min). Global incremental settled no-ops are now genuine (zero pages rebuilt) and roughly 1.5–2× faster than the old dirty 293–296 s observations for agent.

## Renderer and incremental-mode selection

- Full builds used `NIFT_VM_TEMPLATES=fallback`. Agent admission was 100% on 50k/100k subsets; faithful admission was 58,865/58,912 (99.92%, 47 fallbacks) on 50k and 114,292/114,343 (99.96%, 51 fallbacks) on 100k, all `template-for-header-unadmitted`. `require` is suitable for agent template certification; keep `fallback` for faithful production until the header template is normalised.
- VM delivered 1.7–2.0× on 50k/100k subsets (agent 7.08→3.87 s / 13.93→8.03 s; faithful 10.80→5.36 s / 23.50→13.97 s) but full gain was only ~10% because I/O/metadata dominates at 17M.
- Controlled 50k matrix: all eight legacy/VM × modified/hash/hybrid/hybrid-exp combinations produced byte-identical output; genuine no-ops rebuilt 0; template mtime-only changes rebuilt all pages under modified and hybrid, 0 under hash and hybrid-exp (hash reconciliation). Recommend `modified` for normal human editing, `hybrid-exp` for cross-machine/local conservative reconciliation where available, and `hash` when mtime portability is required; keep `modified` as default until more production evidence.
- Collection labels in templates now replace newlines with spaces so legacy and VM HTML are byte-identical; Go preparation normalises collection whitespace for search links.

## Incremental workflows

100k projects (v4.22 tracking batch): 1/10/100/1000-record edits 0.12/0.10/0.28/1.78 s agent and 0.12/0.12/0.34/2.20 s faithful. Agent add/delete were targeted at 0.45/0.36 s with tracking_registry stage; faithful add was targeted at 1.0 s and delete fell back to full incremental at 1.04 s. Basic page creation/removal was asserted; faithful search/sitemap/tracked cleanup was not independently asserted. Full-corpus add/delete is **not certified**: after a full-project add/delete test mutated the tracking registry, a targeted base-page build ran >10 min and was aborted; 100k verification passed. Treat full addition/deletion as a core metadata-validation investigation for the next milestone.

## Search

Full-corpus search rebuilt: agent 24.8 ms p50, narrow p95 149 ms, filter p95 20.8 ms, broad p95 2,376 ms, 0 errors; faithful p50 43.7 ms, narrow p95 355 ms, filter p95 20.5 ms, broad p95 2,486 ms, 0 errors. Concurrency mixed 1/16/64 clients: agent 5.3/17.7/13.8 req/s (p95 1.5/2.0/7.6 s), faithful 6.2/19.0/17.5 req/s (p95 1.3/1.5/4.5 s), zero errors. Adaptive sub-shard code (crc32(id)%parts, multi-shard server/update/verify) is implemented and synthetic-tested; full-scale partition benchmarking was deferred after the time-box. Broad BM25 ranking remains the dominant remaining search cost.

## Verification and safety

- Both complete v4.22 output trees passed full verification (Go structural/content verifier with fast-files mode + verify_support search/sitemaps/a11y) and search/negative-control checks.
- Do not run `nift build --all` casually: it takes 90–100 min and 11+ GiB RSS at Smithsonian scale. Use targeted builds for edits; initialise trusted incremental state before mutation tests; reserve full builds for milestones.
- Use `hybrid-exp`/`hash` deliberately; preserve v4.21 certified commits and evidence before changing renderer/incremental defaults.
- Remaining open items: full-corpus add/delete certification, full-scale physical partition evaluation, broad-query ranking, production search/serving ownership, and a Smithsonian pilot agreement.
- v4.22 campaign Linode + volume deleted (HTTP 404). Total campaign expenditure including earlier rounds: **US$10.99** estimated.
