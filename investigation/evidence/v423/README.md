# v4.23 evidence

Compact JSON measurements from the official Nift v4.23.0 Smithsonian campaign. Raw snapshots, generated contexts, HTML outputs and search databases are intentionally absent. Full narrative and limitations: `docs/V423-ROUND.md`.

- Full corpus: `faithful-v423-fullbuild.json`, `faithful-v423-search.json`, `faithful-v423-sitemaps.json`, `faithful-v423-verify.json`; agent counterparts `agent-v423-*.json`.
- Incremental validation: warm/cold no-ops, status, first incremental, edits and targeted measurements are in `faithful-v423-*`, `agent-v423-*` and `*100-*` files.
- Full-corpus batch mutations: `faithful-add-*`, `faithful-deladded-*`, `faithful-delbase-*`, `faithful-restorebase-*`, `faithful-cleanup-del1000.json`, `faithful-compact.json`, `faithful-compact-add9.json`, `faithful-compact-rem9.json`; agent `agent-add-*`, `agent-deladded-*`.
- Snapshot reconciliation: `faithful-snapshot-*` and `scaling/` files.
- Scaling subsets: `scaling/faithful-sub*.json` and `scaling/faithful-sub*-raw.json`.
- Renderer/mode/thread comparisons: `faithful100-*`, `agent100-*`, `threads-*`.
