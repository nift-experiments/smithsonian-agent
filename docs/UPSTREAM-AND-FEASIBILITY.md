# Upstream architecture and migration feasibility

## Smithsonian public collections infrastructure investigated

- **Smithsonian Open Access** — public-domain programme and metadata/media portal. The current public metadata repository is the anonymous S3 bucket `smithsonian-open-access` (`us-west-2`) with EDAN JSON Lines under `metadata/edan/<unit>/<part>.txt`; the older GitHub metadata repository is archived and directs users to the S3 bucket.
- **Bulk data** — 13,568 metadata objects, 48,790,489,839 bytes in the acquired snapshot. Weekly refresh is documented; no per-record change feed or delta API is exposed for the bulk bucket, so synchronisation requires snapshot comparison.
- **Public API** — `https://api.si.edu/openaccess/api/v1.0/…` requires an API key registered through `api.data.gov`. No key was requested or used for this campaign; the official bulk repository was preferred to millions of API requests.
- **Collection search** — `collections.si.edu/search/` is a dynamic Smithsonian search application. Its live production deployment, Elasticsearch/EDAN indexing configuration and internal source are not publicly available as a reproducible build. It was not scraped or load-tested.
- **Museum/unit websites** — individual unit sites and `si.edu/object/<record_ID>`-style object pages are dynamic and outside the reproducible open-data scope; they were not scraped.
- **Upstream source code** — Smithsonian public GitHub repositories include EDAN schemas and Open Access helper modules, but the public collection search/portal application source and production build are not available as a complete reproducible stack. No upstream build timing or dynamic serving baseline is fabricated here.

## Counts that must not be conflated

| Category | Value |
|---|---|
| Smithsonian total holdings described publicly | ~155 million objects, 2.1 million library volumes, 156,000 cubic feet of archives (institutional description, not a page count) |
| Smithsonian Open Access programme description | historically "over 2.8 million" open-access digital assets; the programme has grown since |
| Raw EDAN metadata records in the acquired S3 snapshot | 17,361,470 |
| Unique record identifiers in scope | 17,356,747 |
| Public website routes that could be reproduced as static pages | 17,356,747 record pages plus institution, collection and search pages; no claim about the live Smithsonian website route count |

## Existing record identifiers and routes

- Source record identifiers: `record_ID` (collection objects) or `record_id` (archival components/collections); EDAN reference `edanmdm:<id>`, `ead_component:<id>`, `ead_collection:<id>`.
- Record links vary by unit: ARK GUIDs (`n2t.net/ark:/65665/…`), unit websites (`americanart.si.edu`, `npg.si.edu`, `siris-libraries.si.edu`) and archival SOVA links (`sova.si.edu`). Each record page preserves the recorded link and the EDAN reference.
- Faithful migrated route: `/object/<record_ID>` (mirrors the public object-identifier shape used by Smithsonian websites; experimental origin only).
- Agent migrated route: `/r/<hash-shard>/<record_ID>` (compact, sharded output and context directories).
- Upstream collection search detail route shape (`https://collections.si.edu/search/detail/<edan-reference>`) is recorded in provenance metadata but not fetched.

## Scope decision

The entire publicly available Open Access EDAN metadata repository is in scope for metadata publication: 17,356,747 unique records across 52 units, all with CC0 metadata access statements. This is genuine bulk data acquired without contacting the Smithsonian, without an API key and without media downloads. Dynamic search parity, collection-management functionality, digital asset delivery, IIIF/media viewers, authentication, curation workflows and individual museum site functionality are explicitly out of scope. Search is reimplemented as an isolated local SQLite FTS5 service, not a reproduction of Smithsonian production search.

## Feasibility assessment

- **Lawful acquisition and republication:** feasible for metadata under the recorded CC0 terms; media binaries excluded; attribution and no-affiliation notices published on every page and in the report.
- **Static publication at scale:** technically feasible on commodity Linux storage; the binding constraints are output/context file count, inode capacity, full-build wall time and search index size, not record count alone.
- **Dynamic upstream parity:** not reproducible from public sources; no upstream build baseline is claimed. Any production adoption should retain Smithsonian search/API/media systems or run a parallel pilot rather than replace them.
- **Serving baseline:** static nginx serving and the local search API are measured on campaign-owned Linode infrastructure only. The live Smithsonian website was never load-tested and no production CDN or operational-saving claim is made.
