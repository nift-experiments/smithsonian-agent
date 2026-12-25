# Adoption and maintenance assessment

## Recommendation

Do not replace the Smithsonian's live collection search, collection-management systems, media delivery or unit websites with this static experiment. Treat it as a reversible **parallel publication pilot** for a bounded unit or collection, alongside authoritative Smithsonian services.

## Maintenance models

| Model | Faithful | Agent-optimised | Upstream live services |
|---|---|---|---|
| Primarily human developers | Preferred: readable templates, institution/collection navigation, semantic markup and richer rights presentation | Leaner and smaller, but compact preformatted facts are less inviting for editorial review | Remains authoritative; keep for search, media, curation and APIs |
| Humans + agents collaborating | Preferred for public presentation, with agent-written preparation/verification and explicit review gates | Useful as a compact build/search target or internal verification surface | Integrate rather than replace |
| Agents under human direction | Suitable; heavier template/context surface and more moving parts | Preferred: compact routes/contexts, one record template, explicit scripts and predictable verification | Keep as system of record; publish static metadata in parallel |

## Operational conditions for a pilot

1. Name a collection owner and a bounded unit/collection subset.
2. Pin weekly snapshots; derive add/update/delete events from manifest comparison; keep search/media authoritative or operate them as separately monitored services.
3. Run guarded native targeted builds for edits; use global incremental builds for deletions/shared dependency changes; verify clean vs incremental equivalence.
4. Publish atomically through versioned directories/symlinks; plan inode capacity explicitly (millions of contexts + pages).
5. Validate metadata completeness and rights/media policy; keep media binaries out until a separate media rights pipeline exists.
6. Measure real traffic, search relevance and update operations before considering wider adoption.

## Honest conclusion

Nift v4.21.0 is a credible static publication and development-feedback tool for archival-scale metadata. Full builds of 17.36M pages remain hours of filesystem work; targeted builds make iteration responsive, not production deployment instantaneous. The Smithsonian is a credible potential client for migration assistance and maintenance of a metadata publication layer, but only with a clear pilot scope, rights/media policy, search ownership and production operations plan.
