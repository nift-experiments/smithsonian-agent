# External inputs

- Smithsonian Open Access S3 metadata bucket `smithsonian-open-access` (us-west-2), prefix `metadata/edan/`: 13,568 JSONL objects, 48,790,489,839 bytes; aggregate SHA-256 and per-file manifest SHA-256 recorded in `docs/DATA-AND-RIGHTS.md` and `investigation/evidence/raw-snapshot.json`.
- No Smithsonian API key, no api.si.edu requests, no media binaries, no live website scraping or load testing.
- Official Nift v4.21.0 binary (SHA-256 `8bec42717de322d4ef30ff1021558810574bb92b19ea5045cf2f26d0a768b6e2`).
- Go 1.22.2, Python 3.12.3, SQLite 3.45.1, nginx 1.24.0, ripgrep 14.1.0, GNU time/sort/gzip on Ubuntu 24.04 Sydney Linodes.
