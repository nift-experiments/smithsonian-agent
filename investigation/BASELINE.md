# Baseline and scope

- Upstream: Smithsonian Open Access EDAN metadata repository, anonymous S3 bucket `smithsonian-open-access` (`us-west-2`), prefix `metadata/edan/`. The archived GitHub metadata repository and the keyed `api.si.edu` API are not used for bulk acquisition.
- Upstream source model: `rendered` public metadata; no reproducible upstream static-site build exists. The live Smithsonian collection search, API and museum websites are dynamic services outside this migration and were not scraped or load-tested.
- Pinned snapshot: 13,568 JSON Lines files, 48,790,489,839 bytes, aggregate SHA-256 `73b3843c6ca1dfcfa9ef1b89217406e1caaf3f4718268b19c77230218bf93689`, manifest SHA-256 `28f48c24f917caf3d02f7cee1563311f63ac99a5299e31ff357969d6929c030b`, generated 2026-12-25T11:32:35Z.
- Raw corpus: 17,361,470 records; 17,356,747 unique record identifiers; 52 units; 14,533,668 `edanmdm`, 2,800,929 `ead_component`, 26,873 `ead_collection`. 4,723 duplicate identifier occurrences are skipped deterministically (4,718 FSG/NMAA duplicates, 5 same-unit archival duplicates).
- Licensing: all raw records record CC0 metadata access. Media binaries are excluded; media metadata and usage statements are preserved as text. 5,255,595 records carry recorded media metadata (5,949,249 media items).
- Toolchain: official released Nift v4.21.0, binary SHA-256 `8bec42717de322d4ef30ff1021558810574bb92b19ea5045cf2f26d0a768b6e2`; Go 1.22 preparation/verification; Python 3.12 search/serving/benchmark scripts; SQLite 3.45 FTS5.
- No upstream build time, upstream memory, upstream route count or upstream dynamic serving baseline is fabricated; these are explicitly unavailable.
