# Migration status — final campaign evidence

- Snapshot acquired and pinned: 17,361,470 raw records; 17,356,747 unique identifiers published; 52 units; 48,790,489,839 bytes raw JSONL; aggregate SHA-256 `73b3843c6ca1dfcfa9ef1b89217406e1caaf3f4718268b19c77230218bf93689`.
- Deterministic duplicate policy skipped 4,723 duplicate identifier occurrences; both implementations publish 17,356,747 record pages. All raw records record CC0 metadata access; media binaries are excluded.
- Official Nift v4.21.0 used throughout (SHA-256 `8bec42717de322d4ef30ff1021558810574bb92b19ea5045cf2f26d0a768b6e2`).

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
