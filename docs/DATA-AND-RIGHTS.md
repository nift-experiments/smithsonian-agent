# Data, rights and attribution

This experiment is independent of the Smithsonian Institution and is not affiliated with or endorsed by it.

## Source snapshot

- Source: public anonymous S3 bucket `smithsonian-open-access` (`us-west-2`), prefix `metadata/edan/` — the Smithsonian Open Access EDAN metadata repository documented by the Smithsonian and listed in the AWS Registry of Open Data.
- Acquisition: `scripts/fetch_data.py` (HTTP/S3 list + parallel GET, no API key, no Smithsonian API calls, no media downloads, no website scraping).
- Snapshot manifest: 13,568 JSON Lines files, 48,790,489,839 bytes, acquired 2026-12-25 (257.8 s on the first Sydney host), per-file SHA-256 retained in the acquisition manifest.
- Aggregate snapshot digest (sorted key, size, SHA-256 rows): `73b3843c6ca1dfcfa9ef1b89217406e1caaf3f4718268b19c77230218bf93689`.
- Manifest file SHA-256: `28f48c24f917caf3d02f7cee1563311f63ac99a5299e31ff357969d6929c030b`.

## Corpus inventory

| Measure | Count |
|---|---:|
| Raw metadata records | 17,361,470 |
| Unique record identifiers | 17,356,747 |
| Duplicate record identifier occurrences | 4,723 |
| Contributing units | 52 |
| `edanmdm` collection-object records | 14,533,668 |
| `ead_component` archival component records | 2,800,929 |
| `ead_collection` archival collection records | 26,873 |
| Records with recorded media metadata | 5,255,595 |
| Recorded media items (metadata only) | 5,949,249 |
| Unique collection/set names | 148,822 |

These are counts of metadata records publicly available in the Open Access metadata repository. They are **not** the Smithsonian's total holdings, not its total digitised collections, and not the number of public website routes.

### Duplicate identifier policy

4,723 record identifiers occur twice in the raw bucket: 4,718 identifiers appear once in `FSG` and once in `NMAA` with the same EDAN identifier (`edanmdm:fsg_…`), and five archival collection identifiers repeat within `SIA`/`AAA`. All repeated occurrences describe the same logical record. The preparation pipeline keeps the first occurrence in sorted `(unit, filename, line)` order and skips later occurrences using `scripts/find_duplicates.py`; every unique identifier is published once. The faithful and agent sites therefore publish 17,356,747 record pages.

## Metadata licence

Every raw record in this snapshot records metadata access `CC0` (17,361,470 of 17,361,470). CC0 1.0 Universal applies to the metadata as released by the Smithsonian Open Access programme. Record pages preserve the per-record access/licence statement and link to the authoritative upstream record where one is recorded. The Smithsonian and its contributing units remain the source of the metadata and authoritative terms.

## Media rights and exclusions

Media binaries are **never** downloaded, stored, redistributed, resized, proxied or hotlinked as page content. No `<img>`, `<iframe>`, `<object>` or `<embed>` elements are emitted for collection media. Media metadata is retained as text (identifiers, dimensions, resource descriptions, usage statements) for attribution and rights review. In this snapshot all 5,949,249 recorded media items carry a recorded CC0 usage statement; the experiment still excludes binaries and does not treat recorded metadata usage as a licence to reproduce media files. Rights, access-restriction and donor-condition fields in the source metadata (for example `userestrict`, `accessrestrict`, `objectRights`) are preserved verbatim as text.

## Attribution and no affiliation

Smithsonian, museum, archive, library and unit names are used only to identify the source metadata. This experiment does not imply partnership, endorsement or official status. For current authoritative records and terms, consult the Smithsonian Open Access portal and the record's source unit.
