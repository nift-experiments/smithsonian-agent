# Migration status

- Snapshot acquired and pinned: 17,361,470 raw records; 17,356,747 unique identifiers; 52 units; 48.79 GB raw JSONL; aggregate SHA-256 recorded.
- Both implementations (faithful and agent-optimised) use released Nift v4.21.0 with indexed V5 tracked metadata.
- Preparation: Go engine with deterministic duplicate handling, per-unit route/search shards, structured/compact contexts, statistics and base pages. Incremental preparation updates only affected contexts, tracked/route entries, search change feed and derived pages.
- Builds, search, sitemaps, verification, targeted/incremental/serving/portability benchmarks and evidence collection are run on temporary Sydney Linode infrastructure (6 shared vCPU / 16 GiB, 1 TiB ext4 data volume with 134M inodes); evidence is retained under `investigation/evidence/` and the published report is at https://lab.nift.dev/sites/smithsonian/.
- Full result tables, verification outcomes and limitations are in the published report and repository evidence; this status is updated at campaign closeout.
