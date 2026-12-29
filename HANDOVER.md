# HANDOVER.md
v0.0.8

This is a living handover for working effectively in a Nift project.

Canonical version:

https://nift.dev/HANDOVER.md

Check the version at the top of this file against the canonical copy when the
project is old, unfamiliar, or behaving differently from the current Nift
documentation.

To replace this file with the latest canonical version:

```sh
curl -fsSL https://nift.dev/HANDOVER.md -o HANDOVER.md
```

If this project has project-specific additions, preserve or reapply them when
updating the canonical handover.

This project uses Nift as part of its website build process.

Nift is the project's build-time templating and dependency layer. It does not determine what the website is about or what other technologies the project should use.

Keep the existing project architecture and use the project's normal HTML, CSS, JavaScript, frameworks, backend, and other tooling where appropriate.

Do not introduce Nift-specific machinery where ordinary web tooling is the clearer solution.

## Start here

Before making substantial changes:

1. Inspect `.nift/config.json` and `.nift/tracked.json`.
2. Inspect the existing `content/`, `templates/`, and output structure.
3. Read this project's `README.md` and other project-specific documentation.
4. Run:

```sh
nift status
```

During normal development, build frequently:

```sh
nift build
```

Use this throughout a task, not only at the end. Rebuild after meaningful
changes so Nift can surface template, path, dependency, configuration, and
tracking errors while the cause is still obvious.

In particular, run `nift build` immediately after editing
`.nift/config.json` or `.nift/tracked.json`.

Use:

```sh
nift status
```

when you want to inspect what Nift considers stale and why.

Successful `nift build` output may include indented `↳ ...` lines explaining
why a page was considered stale and rebuilt, such as a missing generated output
or a changed dependency. These are rebuild reasons, not errors. Actual build
failures are reported as errors and cause the build to fail.

Do not delete or recreate `.nift/`.

## Nift's core template model

Most Nift websites need very little Nift-specific syntax.

The three primitives you will use most often are:

```text
@content
@input(...)
@path(...)
```

`@content` inserts the tracked page's content into its template.

```html
<main>
    @content
</main>
```

`@content` should execute exactly once across the rendered template/input graph
for a tracked page. It is normally placed in the page's template; the tracked
content file supplies the content inserted there.

Content files may still use other Nift syntax when needed. If page text needs
to display Nift syntax literally, prefix the active sigil with `\` rather than
leaving it as template syntax:

```html
<code>\@content</code>
<code>\@path('about')</code>
<code>\$[title]</code>
```

This applies whenever `@...`, `$[...]`, or other Nift syntax is intended as
literal output rather than something Nift should execute or resolve.

`@input(...)` inserts a reusable file and automatically makes it a dependency of the output using it.

```html
@input('templates/header.html')

<main>
    @content
</main>

@input('templates/footer.html')
```

### Structured JSON and markup sources

Use name-first `@json` when a template needs immutable structured data:

```text
@json(name, path)
@json(name, schema-path, path)
@json(name, schema-name, path)
@json(name){...}
@json(name, schema-path){...}
@json(name, schema-name){...}
```

Inline bodies are evaluated as Nift templates before JSON parsing. A schema
name refers to an earlier JSON binding. Data and schema files are automatic
dependencies and paths must stay inside the project.

Use `@markup(format){...}` or `@markup(format, path)` for Markdown (`md`),
AsciiDoc (`adoc`) or reStructuredText (`rst`). Nift evaluates template syntax in
the source first, Markup++ converts it once, and the resulting HTML is appended
without being parsed as Nift syntax again. File sources and host-resolved
AsciiDoc/RST includes are automatic dependencies.

`@path(...)` creates project-aware links to tracked pages and local assets.

Nift has additional features including metadata, JSON data, loops, conditionals, pagination, contracts, and explicit dependencies. Use them when the project actually needs them; do not use advanced features merely because they exist.

When writing expressions inside constructs such as `@if(...)`, refer to values directly rather than wrapping them in `$[...]`. For example:

```html
@if(name == 'about'){...}
```

Use `$[...]` when resolving or rendering a value into output, for example `$[title]`. Consult the expressions and control-flow documentation when using more advanced expression syntax.

## Internal links: use `@path`

Use `@path(...)` for internal links.

This applies to:

- links between pages;
- stylesheets;
- JavaScript;
- images and other local assets where Nift should know the relationship.

For pages, link to the **tracked page name**, not its generated file.

```html
<nav>
    <a href="@path('/')">Home</a>
    <a href="@path('about')">About</a>
    <a href="@path('docs')">Docs</a>
    <a href="@path('contact')">Contact</a>
</nav>
```

Do this:

```html
<a href="@path('about')">About</a>
```

Do not do this:

```html
<a href="@path('about.html')">About</a>
```

and do not hard-code the generated output path:

```html
<a href="about.html">About</a>
```

The tracked page name is the stable project identity. Its output filename or location may change independently.

CSS and JavaScript includes should also use `@path(...)`:

```html
<link rel="stylesheet" href="@path('public/assets/style.css')">
<script src="@path('public/assets/app.js')"></script>
```

Do not calculate relative paths such as:

```html
<link rel="stylesheet" href="../../assets/style.css">
```

Using `@path` lets Nift resolve the correct output-relative path and check the project relationship during the build.

## Project configuration

`.nift/config.json` contains project-level Nift configuration.

`.nift/tracked.json` describes tracked pages and their metadata, including things such as their content, template, and output relationships.

By default, ordinary CSS, JavaScript, images, fonts and other static assets live
directly in the configured output tree (normally `public/`) and do not have
entries in `.nift/tracked.json`. Edit those files in place. This keeps Nift's
tracked graph focused on content that Nift actually renders and avoids duplicate
source/output copies for files that need no build-time transformation.

Track an asset only when Nift genuinely needs to generate it from content,
templates or build-time data. Template-less tracked entries remain available for
that advanced case; they are not the default asset workflow.

These files are part of the project and should evolve with its structure.

If you add, remove, or reorganise pages, templates, outputs, deployment settings, or other Nift-managed structure, inspect the relevant `.nift` configuration and update it where necessary.

Do not treat `.nift/` as disposable generated state.

Do not invent `.nift/tracked.json` fields or assume arbitrary fields become
`$[...]` metadata. When you need tracking behaviour or metadata that is not
already demonstrated by the project, consult the tracked-files and metadata
documentation rather than guessing.

## Output directory

Do not assume the generated website always lives in `public/`.

A normal Nift project may use `public/`, but deployment targets can use a different output structure appropriate to the platform.

Inspect `.nift/config.json` before making assumptions about output paths.

Edit Nift-managed page sources rather than their generated output. Edit untracked
static assets directly in the configured output tree, unless the project
documents another tool or source directory as their owner.

## Pagination

Pagination has several related pieces across `.nift/tracked.json`, page
content, pagination templates, and generated page links. Do not infer its full
behaviour from this handover.

If working with pagination, read the dedicated documentation first:

https://nift.dev/docs/pagination.html

Preserve the project's existing pagination structure unless the task actually
requires changing it, and run `nift build` frequently while doing so.

## Other stacks and tools

Nift does not need to own the whole application.

A project may use Nift alongside tools such as Vite, React, Vue, Svelte, TypeScript, Go, Node, Python, PHP, serverless functions, or other systems.

Keep responsibilities separated:

- use Nift for build-time composition, tracked relationships, and dependencies;
- use the neighbouring tool for the job it is designed to do.

Do not replace an existing stack with Nift-specific code simply to make more of the project use Nift.

## Before finishing

Run:

```sh
nift build
nift status
```

The build should succeed and `nift status` should report the project up to date.
Spot-check generated output when changes affect paths, templates, tracked
relationships, or deployment structure.

## Documentation

Nift documentation:

https://nift.dev/docs.html

When unfamiliar with the project, prioritise:

1. Getting started — https://nift.dev/docs/getting-started.html
2. the three-primitives/template-language material;
3. paths and tracked files, especially `@path`;
4. project structure;
5. `.nift/config.json` and `.nift/tracked.json`;
6. incremental builds and CLI commands.

Then read feature documentation only when the task requires it, for example:

- JSON and control flow;
- pagination;
- contracts;
- minification;
- deployment targets;
- integration with other application stacks.

Prefer documented Nift behaviour and the existing project structure over guessing based on another website generator or framework.
## Campaign handover — Smithsonian Open Access final results

- Mode: `agent`. Official released Nift v4.21.0 (SHA-256 `8bec42717de322d4ef30ff1021558810574bb92b19ea5045cf2f26d0a768b6e2`).
- Pinned snapshot: 17,361,470 raw records; 17,356,747 unique identifiers; 52 units; 48,790,489,839 bytes; aggregate SHA-256 `73b3843c6ca1dfcfa9ef1b89217406e1caaf3f4718268b19c77230218bf93689`. Media binaries excluded; all raw records CC0 metadata access.
- Routes: `/r/<shard>/<record_ID>` record pages; home tracked as `/` so `nift build /` is a real root target; institution/unit pages at `/u/<unit>`; search API `/api/search`; sitemaps sharded per unit.
- Full clean pipeline (single Sydney `g6-standard-6`, 6 shared vCPU / 16 GiB, 1 TiB ext4 with 134M inodes):
  - Faithful: prepare 1246.6 s · 3707 MiB; Nift full 9146.6 s · 10574 MiB RSS; search 2484.6 s · 398 MiB; sitemaps 103.8 s; complete 12,981.7 s.
  - Agent: prepare 1397.0 s · 4153 MiB; Nift full 8171.0 s · 10974 MiB RSS; search 2935.2 s · 360 MiB; sitemaps 102.4 s; complete 12,605.7 s.
- Warm targeted builds v4.21.0 (faithful / agent): homepage 0.310 / 0.209 s; record 0.305 / 0.205 s; 1,000 contiguous 1.425 / 1.033 s; 1,000 random 1.494 / 1.135 s at 284–286 MiB RSS; cold single record ~3.4 / 2.8 s.
- Optimised incremental edits (full project): 1-record update 0.486 / 0.416 s total (prepare 0.054 / 0.053 s, targeted Nift 0.256 / 0.222 s, search update 0.103 / 0.071 s); 1,000-record edits 8.65 / 8.84 s. Before optimization agent 1-record update was 6.619 s (prepare 6.192 s). Additions append tracked.json and trigger Nift metadata reconciliation (~180 s); deletions fall back to global incremental (~389 s); global incremental scan/rebuild with 2–3 stale pages ~292–296 s at 17.36M pages.
- Verification PASS for both: exhaustive raw identifiers/tracked/route inventory; per-shard context/output count checks (0 missing, 0 extra); deterministic stratified content/HTML sample; search DB counts/facets/sample FTS; sitemap URL set equality; accessibility/semantic checks; incremental fixture edit/revert/add/delete/shared partial/template/CSS/escaping/cache recovery/determinism.
- Search DB: faithful 18.1 GB (16.8 GiB), agent 19.3 GB (18.0 GiB). Evidence: `investigation/evidence/`. Report: https://lab.nift.dev/sites/smithsonian/.
- Do not commit raw snapshots, generated contexts, HTML output, search databases or `.nift` caches. Known divergences: `investigation/KNOWN-DIVERGENCES.md`. Status: `investigation/STATUS.md`.

## v4.22 optimisation round

Official v4.22.0 full rebuild completed for both migrations (VM fallback): agent 97 min build / 142 min complete pipeline; faithful 91 min build / 127 min complete pipeline; genuine full settled no-ops verified 0 rebuilt (median 149 s agent / 227 s faithful). All 50k renderer/mode matrix outputs matched; 100k edits/add/delete clean. See `docs/V422-ROUND.md`, `investigation/evidence/v422/` and the updated report. Full-corpus add/delete remains uncertified after a >10 min targeted post-mutation build; do not initiate full builds casually.

## v4.23 engineering round

Official Nift v4.23.0 binary (SHA-256 `0cc22a835dc22474f8b38bbfccf24e72a770856741715495fc9756d45088d2a9`) evaluated on the unchanged pinned 17,356,747-record Smithsonian snapshot on Sydney `g6-standard-6` (6 shared vCPU, 16 GiB RAM, 1 TiB ext4, 134M inodes). See `docs/V423-ROUND.md`, `investigation/evidence/v423/` and the updated lab report.

- Faithful full build (VM fallback): 4,743.4 s (79.1 min), 13,294 MiB peak RSS; search 662.4 s; sitemaps 101.9 s; full verification PASS (1,294.6 s). Agent full build: 8,180.5 s under shared-host contention, 12,355 MiB peak RSS; search 990.4 s; sitemaps 155.5 s; full verification PASS (1,790.7 s).
- Global validation improved about 2× over v4.22 historical baselines: faithful settled warm no-op median 129.1 s (109.5–140.2 s, n=3), status median 114.1 s; agent no-op median 157.7 s, status median 159.5 s; resident memory ~1.4–1.8 GiB. Final completion status is ~6–9 µs per page at 17.36M, versus ~1–2 µs at 0.5–5M; the 10M subset jumps to ~7.7 µs/page on the same 16 GiB host, consistent with metadata working-set cache pressure. 32/64 GiB hosts and larger/dedicated/newer CPU plans were blocked by Linode account plan limits and remain untested.
- Migration-side publication fixes: faithful now uses `nift track --batch` net-delta overlay and batched route rewrites; both migrations skip tracked-registry scans for base/collection routing, commit `optional-content: true` and preserve/create the content-root layout, and the snapshot index/diff tool is 2.6× faster / 50× lower RSS (394.9 s / 5.47 GiB -> 150.2 s / 109 MiB full index).
- Full-corpus batch additions/deletions are now CERTIFIED for both migrations at 1/10/100/1,000/10,000 records with all stage timings, route/search/sitemap checks and restoration to 17,356,747 records. Overlay growth and explicit compaction (~50 s / ~7.1 GiB) were measured; compaction is scheduled maintenance rather than per-update.
- Core regression recorded for follow-up: v4.23 targeted record builds on the full compact-cache project take ~5.1 s / 3.2 GiB versus v4.22 ~0.034 s / 10.8 MiB; 100k v4.22 vs v4.23 targeted edit 0.020 s vs 0.064 s. Nift core was not modified.
- VM templating produced byte-identical inputs/outputs and was 1.7–2.0× faster than legacy on 100k subsets; `modified` remains the default incremental mode with `hybrid` recommended for portable/agent caches. Thread scaling on 6 vCPU saturated at ~6 threads.


## v4.24 engineering and hardware scoping round

Official Nift v4.24.0 binary (archive SHA-256 `704d397fd8b7c1a41c6f0eb39b211e19b94f6b0acac6b208bacb10f297f2e642`, executable SHA-256 `43f8c7767b05923360f1ea9abf7c6754eb75179188ad608fa379af79aa637b92`) evaluated on the unchanged pinned 17,356,747-record Smithsonian snapshot on a single Linode `g8-dedicated-32-8` (8 dedicated vCPUs, 32 GiB RAM, 1 TiB ext4, us-sea) plus 100k/10k real-data subsets. See `docs/V424-ROUND.md`, `investigation/evidence/v424/` and the updated lab report.

- Full builds (VM fallback): faithful 4,465.5 s (74.4 min) / 14.83 GiB peak RSS; search 439.4 s; sitemaps 143.9 s; complete pipeline 95.6 min; full verification PASS (1,197.7 s / 7.13 GiB). Agent 4,669.3 s (77.8 min) / 13.29 GiB peak RSS; search 427.6 s; sitemaps 125.9 s; complete pipeline 102.3 min. The 44% 5M-fixture memory reduction did not translate at 17.36M; full builds still pressure a 16 GiB host.
- Global settled no-op on 32 GiB: faithful 103.8 s / 2.75 GiB; agent 95.3 s / 1.56 GiB (v4.23: 129.1 / 157.7 s on 16 GiB). The memory cliff improved but is not solved; 64–128 GiB and 16–32 vCPU plans were rejected by Linode account plan limits in us-sea and Sydney (exact responses in `plan-probe*.json`). A net-zero tracking overlay still disables the clean low-memory path (~105–114 s, ~5–6.5 GiB).
- Targeted builds restored on both complete projects: single record/root/collection ~51–102 ms at ~10 MiB RSS; 10 targets ~152 ms; 100 targets 1.0–1.7 s; edit/restore markers and hashes pass; after global validation and tracking mutations still ~51 ms. v4.23 on the same complete faithful project measured 4.05 s / ~4.0 GiB; historical v4.22 34 ms / 10.8 MiB. v4.22-on-v4.24-state comparison was abandoned after triggering an incompatible metadata rebuild.
- 100k subset CPU scaling: faithful 23.56/13.32/7.50/5.73 s and agent 17.91/9.36/5.58/4.31 s at 1/2/4/8 threads, saturating by 8 threads (12–32 oversubscribed gave no gain); RSS 100–180 MiB. VM produced byte-identical output (112,232 / 101,169 files, 0 mismatches) and was ~1.5–2.2× faster than legacy; both migrations passed modes and portability checks on 100k/10k subsets.
- Complete agent project: 1–10,000 record updates measured in 2.75–64.2 s (10,000: prepare 17.9 s, Nift 22.4 s, search 10.4 s, wall 51.2 s; restore 12.1 s); all 10,000/10,000 markers restored, 9,818/10,000 exact pre-edit hashes (small unexplained tail reported). 100k subset batch additions/deletions 1–10,000 both modes verified with stable-shard sitemap updates (10,000 adds: faithful 10.08 s, agent 7.32 s; sitemaps <0.8 s); first-add state reconciliation ~35 s. 100k subset 115-event snapshot reconciliation cycles passed 0 problems both modes; full-corpus v4.24 snapshot cycles beyond updates were not rerun.
- Graceful cancellation on 100k subsets at 10/50/90%: signal-to-exit 119–369 ms, preserved completed pages, resumed only remaining pages, zero unnecessary rebuilds; combined time ~full build. Full 17.36M cancellation not rerun; release evidence includes 1M.
- Search facet-accounting regression test passes both schemas. Fixed `build_sitemaps.py` delta `--pages` return unpacking and `bench_incremental.py` fixture selection during round. Agent full structural verification passed (17,359,996 records, 59 pages, 0 missing/extra); final search/sitemap/accessibility support checks passed after rebuilding the search index from maintained source (438.1 s; final `agent-verify.json` rc=0). The rebuild cleared a test-mutation extra row and 203 FSG→NMAA rows moved by update events where record unitCode differed from S3 bucket directory.
- All campaign Linodes/volumes deleted and verified HTTP 404 (instance 115100765, volume 20080900); estimated cost US$5.79 for 10.34 h; lifecycle in `investigation/evidence/v424/lifecycle-summary.json` and lab report.
