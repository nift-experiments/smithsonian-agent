<!-- nift:migration:start -->
## Nift migration

This project is being migrated to Nift.

Read MIGRATION.md for the method, investigation/STATUS.md for where the
migration is, and HANDOVER.md for current state.
The initial Nift scaffold is placeholder; the baseline must be frozen before
any content translation.
Preserve the source baseline until parity verification is complete.
Follow migration checkpoints. Framework islands are valid Nift architecture;
Nift generation composes with independently prepared browser-side bundles.
Prove parity, then profile/optimize, revalidate full parity, and benchmark.
Maintain route/content/behaviour parity unless divergence is explicitly approved.
Record and classify known divergences (investigation/KNOWN-DIVERGENCES.md).
Do not modify Nift core to solve source-project compatibility gaps without
stopping and reporting the requirement.
Prefer compatibility adapters/stages over rewriting source semantics solely for
cleanliness.
Run the required parity/build checks before checkpoint commits.
Update HANDOVER.md and investigation/STATUS.md after meaningful checkpoints.
Do not declare completion without clean-checkout verification.
<!-- nift:migration:end -->

<!-- project-specific:migration -->
## Project-specific instructions — Smithsonian Open Access experiment (agent)

- This is an unofficial Nift Labs migration experiment; never imply affiliation with or endorsement by the Smithsonian Institution.
- Pinned source is the public Smithsonian Open Access S3 metadata repository (`smithsonian-open-access`, `metadata/edan/`). Do not fetch live `collections.si.edu`, `si.edu` pages, `api.si.edu` or media binaries. Use `scripts/fetch_data.py` and the pinned snapshot.
- Do not download, store, redistribute or hotlink media binaries; metadata and usage statements only.
- Run `python3 scripts/fetch_data.py`, then `python3 scripts/prepare.py --raw /data/raw/metadata/edan --workers 6`, then `NIFT_BIN=/root/bin/nift-v4.23.0 NIFT_VM_TEMPLATES=fallback python3 scripts/build.py --cold --raw /data/raw/metadata/edan --workers 6`, then `python3 scripts/verify.py --raw /data/raw/metadata/edan --sample 240` before checkpoint commits.
- Preparation (`scripts/prepare_go`) and template rendering are separate measured stages. Do not move HTML page generation out of Nift into Go or Python; do not hardcode generated pages.
- Nift is released v4.23.0 unchanged. Document reproducible core bottlenecks in `investigation/`; do not modify Nift core or depend on an unreleased version. Use the official release binary; `.nift/config.json` commits `optional-content: true`, and clean full builds prepare an empty `content/` root.
- Never commit raw snapshots, `generated/`, `public/` output, `.nift/tracked.json`, search databases or evidence binaries larger than compact JSON. Commit scripts, templates, static assets, `.nift/config.json`, docs and compact evidence JSON.
- Licence: AGPL-3.0-or-later for experiment code; upstream metadata attribution and CC0/rights statements preserved. See `docs/DATA-AND-RIGHTS.md` and `ATTRIBUTION.md`.
<!-- /project-specific:migration -->

## v4.22 optimisation round

Official v4.22.0 full rebuild completed for both migrations (VM fallback): agent 97 min build / 142 min complete pipeline; faithful 91 min build / 127 min complete pipeline; genuine full settled no-ops verified 0 rebuilt (median 149 s agent / 227 s faithful). All 50k renderer/mode matrix outputs matched; 100k edits/add/delete clean. See `docs/V422-ROUND.md`, `investigation/evidence/v422/` and the updated report. Full-corpus add/delete remains uncertified after a >10 min targeted post-mutation build; do not initiate full builds casually.
