# Smithsonian v4.24 campaign compact evidence

Official Nift v4.24.0 release. Pinned Smithsonian Open Access EDAN snapshot:
17,356,747 unique records / 52 units. Host: Linode `g8-dedicated-32-8`
(8 dedicated vCPUs, AMD EPYC 9845, 32 GiB, us-sea) + 1 TiB ext4 data volume.

This directory stores compact JSON evidence for the campaign. Multi-gigabyte raw
snapshots, generated contexts, public output, SQLite search databases, Linode
SSH state and huge event payloads are intentionally excluded. The campaign used
complete projects at `/data/projects/{faithful,agent}` (both verified full builds
and 17.5M/17.4M outputs), 100k and 10k real-data subsets, and one temporary host.
See `docs/V424-ROUND.md`, `HANDOVER.md`, and `investigation/STATUS.md`.

Key files:
- `*-prepare*.json`, `*-fullbuild.json`, `*-search*.json`, `*-sitemaps.json`,
  `*-metrics.json`, `*-verify.json`: complete full publication and verification.
- `*-targeted.json`, `*-version-targeted.json`, `vercmp-*`: targeted build
  validation on complete projects and v4.24/v4.23 same-project comparison.
- `threads-*.json`, `vm-*.json`, `modes-*.json`, `portability-*.json`,
  `cancel-*.json`: 100k/10k subset scaling, VM parity, incremental modes,
  portability and graceful cancellation.
- `update-agent-*.json`, `restore-agent-*.json`, `updates-summary.json`:
  full-corpus 1–10,000 record update/restore pipeline.
- `add-*.json`, `deladded-*.json`, `batch-summary.json`: 100k subset batch
  addition/deletion and incremental sitemap shard updates.
- `snap-*`, `snapshot-summary.json`: 115-event snapshot reconciliation cycles on
  100k subsets (index, diff, apply, restore, verification).
- `plan-probe*.json`: exact Linode plan-limit rejections in us-sea and Sydney.
- `agent-global.json`: exploratory global no-op/cold/status samples (including
  overlay-path memory); clean settled no-op values are in `*-targeted.json`.

Agent verify: final `agent-verify.json` passed (rc=0; search/sitemap/accessibility support after search-index rebuild; structural Go verification passed with 17,359,996 records and 59 pages). Faithful verify passed in 1,197.7 s / 7,127 MiB.
