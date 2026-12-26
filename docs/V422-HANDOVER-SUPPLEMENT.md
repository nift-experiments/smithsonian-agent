# Smithsonian supplementary campaign — v4.22 coordination

Source snapshot: Smithsonian Open Access EDAN, 17,361,470 raw / 17,356,747 unique records, 48,790,489,839 bytes, aggregate SHA-256 `73b3843c6ca1dfcfa9ef1b89217406e1caaf3f4718268b19c77230218bf93689`.

## Reproducible v4.21 baseline

- Full agent sharded search index rebuilt from the pinned snapshot on the supplementary host: 17,356,747 records, 52 unit shards, 630.8 s build, 18,997,006,336 B (18.997 GB).
- Full faithful sharded search index: 17,356,747 records, 52 unit shards, 669.0 s, 18,221,305,856 B.
- Official v4.21.0 binary SHA-256 `38185e851a7f775480e900e30ec528f750cece7f89e18b3ad62635ae338a9795`; no Nift core changes.
- Full public output trees were not regenerated in this pass. Settled no-op measurements below are on complete 102,519-record projects; the old 17.36M-page 293–296 s values included recent change reconciliation and are not genuine settled no-ops. Complete full-scale settled no-op series remains queued for the next full publication.

## Results to carry into v4.22

| Measurement | v4.21 result |
|---|---:|
| Full agent search index build | 630.8 s |
| Full faithful search index build | 669.0 s |
| Agent 100k settled global no-op (5×, zero rebuilt) | 0.276–0.322 s |
| Faithful 100k settled global no-op (5×, zero rebuilt) | 0.186–0.237 s |
| Dirty global incremental (3 touched contexts) | 0.358 s agent / 0.303 s faithful, 3 rebuilt |
| Targeted rebuild after context touch | 0.015 s agent / 0.018 s faithful |
| Targeted forced repeat | 0.020 s agent / 0.014 s faithful |
| Full agent search warm title p50 / broad p50 (candidate) | 22.4 ms / 1.32 s |
| Mixed concurrency 64 clients candidate | 18.9 req/s agent, 24.0 req/s faithful, 0 errors |
| v4.20 vs v4.21 paired targeted record (100k, post-warm) | equal 0.1406 s wall / 0.1353 s internal |

## Core bottlenecks identified

1. Global incremental still invokes `build_reasons_all`/metadata scan; full-scale settled measurement could not be repeated without regenerating complete public outputs. Lead for v4.22: lightweight registry/no-op validation; provide reproducible regression workload `nift build` on complete 7.2M/17.36M project with zero dirty pages and 3 touched contexts.
2. Broad FTS5 `MATCH` with `ORDER BY rank` scans/sorts multi-million-match doclists and exact `count(*)`; largest Smithsonian shard NMNHBOTANY has 4.59M records. Splitting large unit shards is deferred (needs coordinated build/update format change); candidate server profile exposes per-shard counts/times in `evidence/opt-supp/stages-base-agent.json` and `plans-base-agent.json`.
3. Migration-side search improvements are already applied in v4.21 scripts: facet-derived exact counts and all/none filter elimination, IDs-first count skipping, sharded connection pool/worker tuning, facet index, backlog. Preserve these when integrating v4.22 `nift track --batch` and re-benchmark on 100k first, then full.

## Verification / limits

- 43-query payload equivalence baseline vs candidate: 0 diffs (agent and faithful).
- Negative controls for missing record/FTS, missing FTS row, stale facet count, missing shard all fail verification; baseline passes.
- Full agent and faithful `verify_support --search` pass with FTS-count coverage.
- Exhaustive second-round Go content verifier and full faithful HTML publication were not re-run; defer to v4.22 full milestone. Production readiness still requires search relevance acceptance, rights/media ownership and bounded Smithsonian pilot.

Raw evidence: `investigation/evidence/opt-supp/`.
