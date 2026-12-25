# Known divergences and boundaries

- Source routes are dynamic Smithsonian services; this experiment publishes static metadata pages at `/object/<unit>/<record_ID>` (faithful) and `/r/<shard>/<record_ID>` (agent). These are experimental routes, not live Smithsonian URLs.
- The Smithsonian's live collection search application, Elasticsearch/EDAN indexing, APIs, media/IIIF delivery, museum sites, authenticated workflows and curation systems are not reproduced.
- Search relevance is SQLite FTS5 over prepared metadata; it is not claimed to match Smithsonian production search.
- Media binaries are excluded by design; media metadata/usage statements are preserved as text only.
- Duplicate raw occurrences (4,723) are published once by deterministic first-occurrence policy; the duplicate counts are reported explicitly.
- Counts of raw metadata records, unique record identifiers, media metadata items and public website routes are reported separately and must not be conflated with Smithsonian total holdings.
