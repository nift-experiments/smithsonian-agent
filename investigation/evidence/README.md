# Evidence inventory

All JSON files are compact canonical evidence from campaign runs on temporary Sydney Linode hosts. Raw snapshots, generated contexts, HTML output and SQLite databases remain outside Git.

## First campaign (v4.21.0 locally built binary `8bec4271…`)

- `analysis.json`, `raw-snapshot.json`, `duplicates.json`, `duplicate-skip.json` — pinned raw snapshot analysis, acquisition digests, duplicate identifiers and deterministic skip keys (4,723).
- `full-faithful.json`, `full-agent.json`, `metrics-faithful.json`, `metrics-agent.json` — clean full pipeline build reports, storage bytes, file counts, inode/df snapshots and Nift metadata files.
- `build-10k-*.json`, `build-100k-*.json`, `build-1m-faithful.json` — measured genuine scaling subsets and full endpoint.
- `targeted-faithful.json`, `targeted-agent.json`, `targeted-v420-100k-faithful.json` — targeted build workloads and same-project v4.20.0 comparison.
- `incremental-faithful.json`, `incremental-agent-edits.json`, `incremental-agent-with-adddelete.json`, `incremental-100k-*.json`, `incremental-dirty-100k-*.json`, `noop-full.json` — full/100k incremental, shared invalidation, dirty and CSS workloads.
- `bench-modes-*.json`, `modes-*.json`, `modes-100k-*.json` — modified/hash/hybrid incremental-mode workloads.
- `portability-faithful.json`, `portability-agent.json`, `page-cache-corruption.json` — relocation, timestamps, missing output/cache, cache corruption/recovery and interrupted builds.
- `search-faithful.json`, `search-agent.json`, `search-100k-*.json`, `bench-search-*.json` — index size, cold/warm query latency, memory, payload and concurrency.
- `serving-faithful.json`, `serving-agent.json` — campaign-owned nginx static/mixed/search/gzip load results.
- `verify-go-*.json`, `verify-support-*.json`, `verify-incremental-*.json` — exhaustive structural/content checks, search/sitemap/a11y checks and clean-vs-incremental fixtures.
- `workflow-faithful.json`, `workflow-agent.json` — measured agent edit → targeted build → inspect → iterate → gate loop.
- `bench-incremental-*.json`, `bench-modes-*.json`, `bench-portability.json` — supporting benchmark evidence.

## Second optimisation campaign (official release binary `38185e85…`, `opt-*`)

- `opt-full-prep-agent.time`, `opt-full-prep-faithful.time`, `opt-full-search-agent.log`, `opt-full-search-faithful.log`, `opt-search-report-full-*.json`, `opt-full-build-agent.time`, `opt-full-build-agent.log`, `opt-prepare-report-full-*.json` — full-corpus preparation, sharded search and Nift build evidence. The full faithful HTML rebuild was stopped for time after 6,451,623/17,356,806 files; `opt-run_faithful_full.log` records that attempt.
- `opt-metrics-opt-full-agent.json`, `opt-f100-*.time`, `opt-f100-verify-support.json` — measured full-agent derived sizes and optimised faithful 100k build/support verification.
- `opt-bench-search-{a-100k,a-1m,full-agent}.json`, `opt-bench-search-*.log`, `opt-search-report-{a-100k,a-1m,full-agent,full-faithful}.json`, `opt-search-a-*.time/log` — sharded search build and query benchmarks.
- `opt-bench-inc-{a-100k,full-agent}.json`, `opt-bench-inc-*.log` — incremental edit/revert, add/delete and CSS benchmarks.
- `opt-build-a-t*.time`, `opt-part-build-a-{16,32,64,256}.json` — build-thread and 16/32/64/256 partition sweeps.
- `opt-snap-exp.json`, `opt-snap-exp.log` — weekly snapshot index/diff/incremental reconciliation and clean-rebuild equality on a genuine 100k fixture.
- `opt-verify-support-opt-full-agent.json`, `opt-fixture-agent-final.log`, `opt-fixture-faithful-final.log`, `opt-full-dups.time`, `opt-run_full.sh` — verification, fixture, duplicate-prep and orchestration evidence.
- `opt-summary.json` (also `evidence/optimisation.json` in the report workdir) — assembled optimisation summary used by the published report.

## Common

- `lifecycle.json` — Linode hosts/volumes, hours, estimated expenditure and teardown confirmation for both campaigns.
- `bench-*.json`, `full-*.json`, `verify-*.json`, `targeted-*.json` — first-campaign supporting benchmark/verification evidence.

Sampling boundary: route/identifier/file/count checks are exhaustive over every record in the first-campaign full verification; metadata content preservation and HTML semantics are checked on deterministic stratified samples, not by semantic review of all 17 million records. Second-round full agent verification used `verify_support --all` and fixtures; the exhaustive Go content verifier was not re-run over all 17M second-round outputs. Full-build timings are shared-CPU Linode observations and are disclosed as such.
