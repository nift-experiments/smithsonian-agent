# Evidence inventory

All JSON files are generated from campaign runs on temporary Sydney Linode hosts and retained as compact canonical evidence. Raw snapshots, generated contexts, HTML output and SQLite databases remain outside Git.

- `analysis.json` — independent raw snapshot analysis: record counts, unique identifiers, duplicates, units, types, media metadata, access statements, unique set names.
- `raw-snapshot.json` — acquisition manifest summary and aggregate SHA-256 digests.
- `duplicates.json` / `duplicate-skip.json` — duplicate identifier occurrences and deterministic skip keys (4,723).
- `full-faithful.json` / `full-agent.json` — clean full pipeline build reports (prepare, Nift full build, search build, sitemaps, peak RSS).
- `metrics-faithful.json` / `metrics-agent.json` — storage bytes, file counts, inode/df snapshots and Nift metadata files.
- `scaling.json` / `build-100k-*.json` / `build-1m-faithful.json` — measured genuine scaling subsets and full-corpus endpoint.
- `targeted-faithful.json` / `targeted-agent.json` — native Nift v4.21.0 targeted build workloads (warm/cold cache, root `/`, collection, record, contiguous/random batches, template change).
- `targeted-v420-100k-faithful.json` — same-project v4.20.0 comparison on a bounded 100k-page project (no meaningful difference at that size; disclosed).
- `incremental-faithful.json` / `incremental-agent.json` — full-scale no-op, 1/10/100/1000-record edits/reverts, add/delete, CSS.
- `incremental-100k-*.json` / `incremental-dirty-100k-*.json` — shared partial/template invalidation, fully dirty comparison and CSS handling on bounded 100k subset.
- `modes-100k-*.json` / `modes-*.json` — modified, hash and hybrid incremental-mode workloads.
- `portability-faithful.json` / `portability-agent.json` / `page-cache-corruption.json` — relocation, timestamp, missing output/cache, corrupted page-cache, interrupted build and incremental preparation recovery.
- `search-faithful.json` / `search-agent.json` — index size, cold/warm query latency, server memory, payload and concurrent throughput.
- `serving-faithful.json` / `serving-agent.json` — campaign-owned nginx static/mixed/search/gzip load results.
- `verify-go-faithful.json` / `verify-go-agent.json` — exhaustive raw-to-route/context/output/route-inventory checks plus deterministic stratified content sample.
- `verify-support-faithful.json` / `verify-support-agent.json` — search DB, sitemap completeness and accessibility/semantic checks.
- `verify-incremental-faithful.json` / `verify-incremental-agent.json` — clean-vs-incremental fixture equivalence, escaping, invalidation and recovery checks.
- `workflow-faithful.json` / `workflow-agent.json` — measured agent edit → targeted build → inspect → iterate → gate loop.
- `lifecycle.json` — Linode hosts/volumes, hours, estimated expenditure and teardown confirmation.

Sampling boundary: route/identifier/file/count checks are exhaustive over every record; metadata content preservation and HTML semantics are checked on deterministic stratified samples, not by semantic review of all 17 million records. Full-build timings are clean-host observations on shared-CPU Linodes; intermediate 5M/10M sweeps and repeated full builds at full scale were not performed and are explicitly disclosed in the report.
