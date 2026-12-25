# Parity contract

This is a metadata publication migration, not a clone of the live Smithsonian website.

In scope and verified:
- Every unique raw record identifier maps to exactly one published record page and one search row.
- Source identifiers, titles, descriptive/freetext fields, indexed terms, archival fields, collection/set names, provenance, metadata licence/access statements and media metadata are preserved in the prepared context and rendered page (full preservation sampled deterministically; structural route/identifier checks exhaustive).
- Canonical record URL derived from the record identifier; institution navigation and collection relationships preserved; internal links and sitemaps checked.
- Metadata escaping, no embedded media elements/remote scripts, explicit unofficial/no-affiliation and rights notices on record pages.
- Clean vs incremental equivalence for edit/revert/add/delete/shared partial/shared template/CSS/search/sitemap fixture scenarios.

Out of scope / documented divergence from a live site:
- No live Smithsonian search parity, ranking or scientific/geographic query features; search is a local SQLite FTS5 service.
- No media binaries, thumbnails, IIIF viewers or digital asset delivery.
- No authentication, collection management, editing, version history or individual museum website pages.
- No upstream dynamic serving baseline; static nginx serving is measured independently.
