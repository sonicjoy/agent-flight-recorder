# Replay UI: run list and timeline (#29)

*   **Author:** Joe Luo
*   **Status:** Approved
*   **Date:** 2026-11-30

--------------------------------------------------------------------------------

## Overview

Today a recorded run can only be read in a terminal (`afr runs list/show/replay`, [#12](https://github.com/sonicjoy/agent-flight-recorder/issues/12)) or through the MCP server ([#24](https://github.com/sonicjoy/agent-flight-recorder/issues/24)). This design adds a browser view: a run list, a timeline for each run, and a panel that shows one span's redacted input and output.

It has three parts:

*   **Read API:** three `GET` routes on the existing FastAPI app. They are mounted only when the app runs without API keys (loopback or `docker compose`), so they never exist on the Cloud Run deployment ([#27](https://github.com/sonicjoy/agent-flight-recorder/issues/27)).
*   **UI:** a React + TypeScript app built with Vite, in a new `ui/` folder, served by its own small Caddy image. In compose that image serves the app and passes `/v1/*` to the API container. The API image stays Python-only.
*   **Public demo:** the same image, built to read one committed JSON file of demo runs (the seed file) in place of the API, hosted on Railway. It has no database and no API, and holds none of the owner's data.

**Terms**

| Term | Meaning |
|---|---|
| Issue triager | The demo agent, in its own public repo, which triages this repo's issues (labels, milestone, duplicates). Its runs are recorded over OpenTelemetry. |
| Grade | The triager's own mark on a run, stored as run attributes `<prefix>.grade` (`correct` or `wrong`) and `<prefix>.grade.<field>` (PLAN.md, "From runs to an eval suite", step 2). |
| Label | A failure mode attached to a run or span. Its `source` says who named it: `human` (`afr label`), `judge` (the LLM judge) or `analyst` (`afr analyse`). The seed carries human labels only. |
| State | A run's `status` once it has ended; while it has no end, `running` or `unfinished` (`run_state`). |
| Seed file | `demo/seed.json`: the demo runs, their spans and labels, with only published fields plus what `record_run` needs to load them (§3). Committed. The demo site's only data. |
| Published fields | The fixed list of fields the read routes and the seed contain (§1). Anything else, such as raw `attributes`, label authors or label notes, never leaves the store. |

## The Problem

*   **There is nothing to show.** The definition of done (PLAN.md) asks that `docker compose up` plus `afr seed` "shows the replay UI with demo runs in under five minutes". [#30](https://github.com/sonicjoy/agent-flight-recorder/issues/30) (quickstart), [#31](https://github.com/sonicjoy/agent-flight-recorder/issues/31) (README) and [#32](https://github.com/sonicjoy/agent-flight-recorder/issues/32) (demo GIF) all point at a UI that doesn't exist.
*   **A terminal timeline is hard to read.** `afr runs replay` prints spans one per line. It doesn't show which steps overlapped, where the time went, or how deep a sub-agent went.
*   **A reader can't run it.** The repo is a portfolio piece. A hiring reader clicks a link; there is none.
*   **The obvious ways to publish it leak.** The store holds the owner's Claude Code sessions. Redaction removes secrets but keeps working folders (`cwd`), OTel host and process names, label authors (the OS login name) and label notes on purpose ([redaction.md](../redaction.md)). Anything public has to come from separate demo data with a fixed list of fields.

## Goals

1.  `GET /v1/runs`, `GET /v1/runs/{id}` and `GET /v1/runs/{id}/spans/{span_id}` return published fields only, and 404 for a missing run or a span not in that run. With API keys configured, the routes are not mounted.
2.  The run list shows the newest runs (up to `limit`) with agent, source, state, start time, duration, tokens and cost.
3.  The timeline draws every span of a run, including runs with thousands of spans or deep nesting: one row per span in tree order, indented by depth, with a bar placed by start time and length. Open spans, zero-length spans and children that start before their parent draw without errors.
4.  Clicking a span shows its redacted input and output as plain text.
5.  The demo site is live on Railway, built from the seed file, by 3 December, before the repo goes public on 6 December.
6.  CI fails when the seed no longer loads through `record_run` into the runs it describes, when it grows past 5 MB, or when it contains a home-folder path or an email address. The owner's identifier list (git-ignored) is checked on the owner's machine at every export; CI has no copy of it.

## Non-Goals

*   **Read routes or a UI on Cloud Run.** The deployed API serves ingest only; browser login (cookies, IAP) is not built.
*   **Live data on the demo site.** It shows the seed only.
*   **Writing from the UI.** Labelling, search and `afr case` stay in the CLI and MCP.
*   **Filters and paging in #29's first cut.** The API takes `limit` only; filters and cursor paging arrive with the filter UI (step 10), which is the first thing cut if time runs short (owner's decision).
*   **A component, chart, state, router or virtualised-list library.** The run view's URL is `#/runs/<id>`, handled by one `hashchange` listener.
*   **The owner's real Claude Code sessions in the seed.**
*   **`afr seed` and the quickstart timing.** They are #30, which calls this design's loader: [quickstart.md](quickstart.md).

## Critical User Journeys

### CUJ 1: the owner replays a run locally

*   **Given** `docker compose up -d --build` is running (db, migrate, api and the new `ui` service) and the store has runs.
*   **When** the owner opens `http://127.0.0.1:8080`, picks a run, and clicks an LLM span.
*   **Then** the timeline shows every span with tokens, cost and latency, and the panel shows the span's redacted input and output. No key is asked for: compose runs the API without keys, published on `127.0.0.1` only, so the read routes are mounted.

### CUJ 2: a reader opens the public link

*   **Given** the demo site is deployed on Railway.
*   **When** a reader opens the link from the README.
*   **Then** they see a banner saying these are recorded demo runs, the seed's run list, and a timeline and span panel for each. Nothing they request reaches a database or the owner's store.

### CUJ 3: CI stops a leak or drift

*   **Given** a pull request that changes the published fields, the loader or the seed.
*   **When** CI runs.
*   **Then** one test loads the seed through `record_run` into CI's Postgres and fails unless the builders read back exactly the seed's published fields (ids aside); another fails on a leak pattern or a seed over 5 MB.

## Open Questions

*   None. The owner settled the stack (React for the portfolio), the host (Railway Hobby, static demo only), the demo content (about 20 triager runs plus one purpose-made Claude Code session; this repo's issue texts are public on the demo a few days before launch, and the banner's repo link works from launch), the first cut (filter and paging UI), and the Caddyfiles' home (`deploy/`).

## Technical Plan

```text
 owner's store ─(scripts/demo_seed.py export, read-only, leak-checked)─► demo/seed.json (committed)
                                                       │ demo.load_seed → record_run (CI test, #30's afr seed)
 compose:  browser ─► ui (Caddy :8080) ─/v1/*─► api (FastAPI :4318, no keys) ─► Postgres
                       └ app, VITE_DATA=api                └ store/published.py builders
 Railway:  browser ─► ui (Caddy $PORT) ─► app + seed.json, VITE_DATA=snapshot
```

### 1. Published fields (`src/flight_recorder/store/published.py`)

One module owns what may leave the store. Its builders return JSON-ready dicts (ids and `Decimal` as strings, times as ISO 8601 UTC). The routes and the seed export use nothing else.

*   **Run row:** `id`, `external_id`, `source`, `agent`, `name`, `state`, `started_at`, `ended_at`, `duration_ms` (null while open), `input_tokens`, `output_tokens`, `cost_usd`, `unpriced`, `grades`, `failure_modes`.
    *   `cost_usd` is the known cost (`RunSummary.known_cost`) and `unpriced` is `RunSummary.unpriced`, the store's existing rule; the UI shows "≥ $x" when both apply, "unpriced" when cost is null.
    *   `grades`: a dict of the run attributes whose key is `<prefix>.grade` or `<prefix>.grade.<field>`. No other attribute.
    *   `failure_modes`: a sorted list of `{"failure_mode", "source"}`, one per label. Never `author` or `note`.
*   **Span row:** `id`, `parent_id`, `depth`, `kind`, `name`, `model`, `status`, `error`, `started_at`, `ended_at`, `offset_ms` (from the run's earliest span start), `duration_ms` (null while open), `input_tokens`, `output_tokens`, `cost_usd`, `unpriced` (the run's rule applied to this span, so a tool or agent span with no tokens is not unpriced). No `attributes` or `usage`.
*   **Span body:** `input` and `output` as stored (redacted at ingest); a value nested more than 200 lists and dicts deep (`SEND_DEPTH`, counted the same on every platform) is sent as `(nested too deeply to show)`, and the seed export refuses it, naming the run and span (amended 2026-12-01 after #86's Linux CI).

Spans go out as a flat list in tree order: roots sorted by start time then external id (as `span_tree` sorts them), each followed by its `walk()`. Nothing is nested, so a deep tree can't hit a recursion limit in Python's `json` or in React. Agent spans' tokens already include their children's; the UI shows each row's own value and never sums.

### 2. Read routes (`src/flight_recorder/ingest/reads.py`)

`create_app` includes the router only when `auth is None`. With keys configured (Cloud Run) the paths don't exist, so no ingest key can read run content. Without keys the app already serves loopback only: `guard` answers 421 unless the request's Host header names a loopback host. Caddy's proxy passes the browser's `Host: 127.0.0.1:8080` through, so compose works; a test pins both cases. The Host check stops DNS rebinding, not other local clients: as with ingest today, the routes rely on the port being published on `127.0.0.1` only (`afr serve` refuses another host without keys; compose publishes `127.0.0.1:4318`). `OPEN_PATHS` and `guard` don't change.

| Route | Answer |
|---|---|
| `GET /v1/runs?limit=` | `{"schema_version": 1, "runs": [run row]}`: the newest runs in `find_runs` order (`started_at DESC, id ASC`); `limit` 1-200, default 100. Step 10 adds `source`, `agent`, `status`, `since`, `until` and an opaque `cursor`, and `"next"` (the cursor for the following page, or null) |
| `GET /v1/runs/{id}` | `{"schema_version": 1, "run": run row, "spans": [span row]}` |
| `GET /v1/runs/{id}/spans/{span_id}` | `{"schema_version": 1, "input": ..., "output": ...}` |

*   A missing run, or a span not in that run, is 404. A malformed id or `limit` is 400: when `create_app` mounts the router it also registers, on the app, a handler that turns FastAPI's validation 422 into 400 with the field and reason. A database that can't be reached is 503, as for ingest.
*   A new `span_body(session, run_id, span_id) -> SpanContent | None` in `store/read.py` filters on both ids. The existing `span_content` and its ten callers don't change.
*   Reads use the existing `readonly_session`.

### 3. Seed file (`scripts/demo_seed.py`, `src/flight_recorder/demo.py`)

*   **Format:** `{"schema_version": 1, "exported_at": ISO, "runs": [{"run": run row, "spans": [span row plus "external_id", "parent_external_id" (the `Span` column), "usage", "input", "output"], "labels": [{"failure_mode", "source", "span_external_id"}]}]}`, runs newest first. `usage` holds the pricing inputs `record_run` needs and the published row drops (`cache_read_tokens`, `cache_write_5m_tokens`, `cache_write_1h_tokens`, `fast`), rebuilt from `attributes.usage` as `ingest/claude_code.py::_stored` does; the UI never reads it. Only ended runs and `human` labels are exported, so a run's `state` equals its `status`.
*   **`scripts/demo_seed.py export --run REF... --out demo/seed.json`** reads the owner's store read-only through the builders, and reprices each span with the pricing code `record_run` uses, so the seed's costs are exactly what a load gives today. It refuses to start without the git-ignored `demo/.denylist` (one identifier per line), refuses an open run, prints each run's size, and writes nothing if the leak check (§5) finds anything or the file would pass 5 MB. Before the check it writes the exporter's own home folder as `<home>` in every string, however the path is spelled (either slash, escaped backslashes or slashes, Git Bash's `/c/`, WSL's `/mnt/c/`); tracebacks and tool results name it in most runs. Only that folder, and only where its name ends (a separator, a quote, `>`, a line end): `C:\Users\Ada Lovelace` is another folder. Any other home folder still fails the check (amended 2026-11-30, when the first export found it in 3 of 20 runs).
*   **`demo.load_seed(session, seed, redactor)`** turns each entry into `RunIn` (with `attributes` = the grades) and `SpanIn`, writes them with `record_run`, and adds each label with `add_label`, with no author and no note. It never inserts runs or spans itself, so `tests/test_write_path.py` holds. #30's `afr seed` calls it on an empty store.
*   **CI drift check:** load the seed into CI's Postgres with `load_seed`, read each run back through the builders, and compare with the seed's published fields, costs included, matching spans by `external_id` and ignoring generated ids. A `pricing.yaml` change fails this test, and a re-export (which reprices) fixes it.

### 4. UI (`ui/`)

*   **Stack:** React, React DOM, TypeScript, Vite and `@vitejs/plugin-react`; Vitest, Testing Library and jsdom for tests. Exact versions in `package-lock.json`; `ui/.npmrc` sets `save-exact=true` and `before=` a fixed date two weeks before install (raised by hand), the repo's rule against brand-new releases (a common supply-chain attack window).
*   **Data:** one `DataSource` interface (`listRuns(query)` giving a page of runs and the next cursor (step 10; `limit` alone before it), `getRun(id)`, `getSpanBody(runId, spanId)`). `VITE_DATA=api` fetches `/v1/...`. `VITE_DATA=snapshot` fetches `seed.json` once (copied from `demo/` into the build at build time) and answers from memory. Nothing else in the app knows which it has.
*   **Screens:** the run list, and the run view at `#/runs/<id>` with the timeline and span panel. In snapshot mode a banner says these are recorded demo runs and links to the repo.
*   **Timeline:** a pure `layout(spans: SpanRow[]): Bar[]` turns `offset_ms` and `duration_ms` into bar positions (`left` and `width` as fractions of the axis, `open`, `indent`); the 2 px minimum is applied when rendering:
    *   the axis runs from 0 to the largest end over all spans, counting an open span's start as its end, plus 1 ms; a run with no spans shows "no spans";
    *   open spans run to the axis end, drawn hatched;
    *   bars are at least 2 px wide;
    *   indent stops growing at depth 12, with the depth shown as a number;
    *   only the first 500 rows in tree order render until "show all" is clicked.

    Each row shows kind, name, model, tokens, cost and latency; error spans are red.
*   **Untrusted text:** input, output and errors render as text in `<pre>` (objects as indented JSON). No `dangerouslySetInnerHTML` and no markdown renderer; a test fails if the source contains either.
*   **Dev:** `npm run dev` proxies `/v1` to `127.0.0.1:4318`, keeping the loopback Host, so no CORS.

### 5. Leak check (`src/flight_recorder/demo.py`, `tests/test_demo_leaks.py`)

One function scans every string in a JSON value for home-folder paths (a drive letter followed by `:\Users\`, `:\\Users\\` or `:/Users/`; `/home/`, `/Users/`, `~/`), email addresses (the redactor's email pattern, plus an address at an IP such as `x@[10.0.0.1]`), and each `demo/.denylist` line, ignoring case. A committed allowlist in `demo.py` exempts exact strings that are expected and harmless (`/home/afr/` and `~/.afr`, the container's home; the demo git email; `noreply@anthropic.com`); a test checks that these pass and that nothing near them does. Only a match that lies inside an exempt span is skipped, as is a `/users/` or `/home/` in a web address's path (not its query, fragment, or anything after punctuation). A committed list of public strings (the repository owner's handle) is skipped as whole words before denylist matching, so the owner can list a user name that is part of it; an entry that itself holds a public string is matched with nothing skipped. The export calls it before writing. The test runs it, and the unredacted check, over `demo/seed.json`, with the denylist when present.

### 6. Image, compose, Railway and CI

*   **`ui/Dockerfile`:** a Node build stage (pinned by digest, at least two weeks old) runs `npm ci` and `npm run build` with the `VITE_DATA` argument; a Caddy stage (pinned the same way) serves `dist/` with `deploy/Caddyfile.$CADDYFILE`. It builds from the repo root with its own allowlist, `ui/Dockerfile.dockerignore` (BuildKit uses it in place of the root `.dockerignore`), naming `ui/`, `demo/seed.json` and `deploy/`. The API's `Dockerfile` and `.dockerignore` don't change.
*   **Caddy:** both files listen on `:{$PORT:8080}`, send `Content-Security-Policy: default-src 'self'` and `X-Content-Type-Options: nosniff`, list no directories, and fall back to `index.html` only for paths without a file extension, so a missing `seed.json` or asset is a 404. `Caddyfile.compose` uses two exclusive `handle` blocks, so the fallback can't swallow API paths: `/v1/*` proxies to `{$API_UPSTREAM:api:4318}`, everything else is the file server. `Caddyfile.demo` has the file server only.
*   **compose:** a `ui` service built from the repo root with `ui/Dockerfile`, `VITE_DATA=api`, `CADDYFILE=compose`, published on `127.0.0.1:8080`, depending on `api`.
*   **Railway:** one service from this repo: Dockerfile path `ui/Dockerfile`, build arguments `VITE_DATA=snapshot` and `CADDYFILE=demo`, no secrets, deploys from `main` only with "Wait for CI" on, watch paths `ui/**`, `deploy/**`, `demo/**`. The owner approves creating it.
*   **CI:** a `ui` job runs `npm ci`, `tsc --noEmit`, `vitest run`, and builds the image in both modes, then checks each container with `curl`: `/` answers 200 with the CSP header, `/seed.json` answers in demo mode, a missing file is 404, and in compose mode `/v1/runs` reaches a stub upstream (`API_UPSTREAM` pointed at a one-line Python HTTP server). The Python job gains the drift and leak tests.

## Risks

| Risk | Mitigation |
|---|---|
| The seed leaks the owner's data | Published fields only (§1); leak check with the owner's denylist at export; CI pattern check; the owner reads the demo session's spans before commit |
| The demo session is recorded under the home folder, with the owner's git identity, or with the owner's own Claude Code setup (MCP tools that read the store, plugins, memory) | Record it in `C:\afr-demo` with a demo git name and email and a fresh Claude Code profile (docs/ui.md); the export reads only the named runs, so the owner's normal recorder is used (decided in review, 2026-11-30) |
| Owner-gated steps (recording, reading, Railway) slip the calendar | Dates in the plan; recording on 1 Dec; cut trigger on 4 Dec |
| Railway redeploys a broken build on every push | Deploys from `main` only, with watch paths; the image is built and checked in CI first |
| The seed grows too large to load in a browser | 5 MB cap in the export and in CI; the export prints each run's size |
| Recorded text attacks the page | Text-only rendering, CSP `default-src 'self'`, a source test |
| A malicious or brand-new npm package | Few dependencies, exact versions, `before=` date, lockfile with `npm ci` |
| Read routes exposed by a deployment or another machine | Mounted only without keys; there the Host check stops DNS rebinding and loopback-only publishing (as for ingest) keeps other machines out |

## Alternatives Considered

*   **FastAPI serves the built UI.** One image, one origin. Rejected by author: with keys on, `guard` answers 401 to the page and its scripts, since a browser can't send a Bearer header on page load, and the Node stage would put an unusable UI into the Cloud Run image.
*   **Server-rendered pages (Jinja and htmx).** No Node toolchain, about half the code. Rejected by author: React and TypeScript are kept for the portfolio.
*   **Public demo backed by a database** (Vercel functions with Neon, or Railway with Postgres). Live data. Rejected by author: a second backend beside #27 with its own secrets and attack surface, to serve data one static file serves.
*   **Static hosts other than Railway.** GitHub Pages needs a paid plan while the repo is private; Vercel and Firebase each add an account and terms. Rejected by author: Railway Hobby is already paid for.
*   **A separate snapshot of route responses, built from a loaded database.** Mirrors the API exactly. Rejected by author: it needs a database to build, a second copy of every span body, and a loader that keeps ids outside the write path; the seed file already holds everything the UI reads.
*   **Span tree as nested JSON.** Mirrors `SpanNode`. Rejected by author: traces can nest thousands of levels deep, which `walk()` avoids recursing into.

## Detailed Implementation Plan

Estimate: about 10 hours against PLAN.md's 4.5h; the week's slack and the cut below cover the gap. Dates put the public link up by 3 Dec with the compose UI in the same step, so the "Never cut" quickstart is never left behind the demo. #29 lands as two pull requests: PR A (steps 1-9 and their docs) for the owner to merge by 3 Dec, when Railway deploys it from `main`; PR B (step 10 and the rest of step 11). **Cut trigger:** if step 9 isn't done by the end of 4 Dec, step 10 (filters and paging) is dropped, and PLAN.md's cut list and #29's done-when are updated (the owner's OK first). This reverses PLAN.md's cut item 6 (span panel first), by the owner's decision; step 11 updates PLAN.md.

Test tiers (defined in dev-flow's test-rigor skill): basic = examples, error cases and boundaries; standard = + property tests; high = + model-based and mutation tests; critical = + bounded model checking; proven = + formal proof. Python properties are seeded loops in plain pytest, as elsewhere in this repo; TypeScript properties are seeded loops in Vitest.

1.  **Published builders and `span_body`** (§1, §2) — 1 Dec. Standard: a field list and a tree rule. Properties over generated trees, including parent loops the store cuts into extra roots: the flat list holds every span once, each non-root after its parent with `depth` = parent's + 1; no attribute other than a grade key (the convention `analyst/items.py` reads) appears; a span's `unpriced` matches the store's rule.
2.  **Leak check** (§5) — 1 Dec. Standard: a rule over any JSON shape. Property: a planted path, email or denylist entry, anywhere in nested lists and dicts, in any case, is found; a clean value passes.
3.  **Seed export, `load_seed` and the drift test** (§3) — 1 Dec. Basic: export refuses without a denylist, on an open run, on a leak and over 5 MB; a fixture store exports, loads into an empty store through `record_run`, and reads back equal (the drift test itself); `tests/test_write_path.py` still passes.
4.  **The owner's seed** — 1 Dec, owner with the coding agent. The owner writes `demo/.denylist` and records one Claude Code session as in Risks. The coding agent picks about 20 triager runs, graded `correct` and `wrong`, with labels, exports them with the session, and shows the owner the session's spans to read before commit. No tier (data); steps 2-3's checks and the owner's reading are the check.
5.  **UI: scaffold, `DataSource`, run list, run view with the timeline** (§4) — 2 Dec. Basic for the screens (Testing Library against a fake `DataSource`); standard for `layout()`. Properties: every bar lies inside the axis and is at least the minimum width; an open span reaches the axis end; a child starting before its parent still lies inside; no output is NaN.
6.  **Span panel** (§4) — 2 Dec. Basic: an object renders as indented text; a `<script>` string renders as text; the source test fails on `dangerouslySetInnerHTML` or a markdown import.
7.  **Read routes** (§2) — 3 Dec. Basic: 200 bodies equal the builders' output; 404 for a missing run and for another run's span; 400 for a bad id or `limit`; not mounted (404, sent with a valid key) when keys are configured; 421 with a non-loopback Host, 200 with `127.0.0.1:8080`.
8.  **UI image, Caddyfiles, compose service, Railway** (§6) — 3 Dec. Basic: the CI container checks for both modes; `docker compose up` serves the UI on `127.0.0.1:8080` with data through the proxy. The owner approves creating the Railway service; the link goes in the README.
9.  **CI jobs** (§6) — 3-4 Dec. Basic: the `ui` job passes; the drift test fails when a builder field changes without a re-export; the leak test runs on the committed seed.
10. **Filters and cursor paging** (first cut) — 4 Dec. Standard for the cursor: the next page is `started_at < t OR (started_at = t AND id > i)` matching `find_runs`' order, with a property that any page size over runs sharing start times returns each run exactly once. Basic for the filters: `RunFilter`'s fields validated as `queries.py` validates them, dates parsed with `parse_when` as the CLI does (relative forms, local time), 400 on bad input; the UI sends them.
11. **Docs** — 4 Dec. No tier. `docs/ui.md` (running it, the dev proxy, the demo site, re-exporting the seed, recording a demo session); the README link; `api-key-auth.md` and the compose comment on `AFR_INSECURE_NO_AUTH`: read routes exist only without keys, so the opt-out now also exposes run reads on that port; no open path added; PLAN.md: "the public demo is the seed file, never the API" and the cut-list change.

| File | Change and why |
|---|---|
| `src/flight_recorder/store/published.py` | New: the only definition of what leaves the store |
| `src/flight_recorder/store/read.py` | New `span_body` scoped to a run; `find_runs(after=)` in step 10 |
| `src/flight_recorder/ingest/reads.py` | New: the three routes and the 422→400 handler |
| `src/flight_recorder/ingest/app.py` | `create_app` includes the router when `auth is None` |
| `src/flight_recorder/demo.py` | `load_seed` through `record_run`; the leak check |
| `scripts/demo_seed.py` | `export` |
| `demo/seed.json` | The committed demo data |
| `.gitignore` | `demo/.denylist`, `ui/node_modules/`, `ui/dist/`, `ui/public/seed.json` |
| `ui/package.json`, `ui/package-lock.json`, `ui/.npmrc` | Dependencies, pinned |
| `ui/tsconfig.json`, `ui/vite.config.ts`, `ui/vitest.config.ts`, `ui/index.html` | Build and test config; the dev proxy; copying `demo/seed.json` into the build |
| `ui/src/main.tsx`, `ui/src/vite-env.d.ts`, `ui/src/data.ts`, `ui/src/layout.ts`, `ui/src/App.tsx`, `ui/src/RunList.tsx`, `ui/src/RunView.tsx`, `ui/src/SpanPanel.tsx`, `ui/src/styles.css` | The app |
| `ui/src/layout.test.ts`, `ui/src/data.test.ts`, `ui/src/screens.test.tsx`, `ui/src/source.test.ts` | `layout` properties, the snapshot `DataSource`, screen tests, the no-raw-HTML source test |
| `ui/Dockerfile`, `ui/Dockerfile.dockerignore` | The UI image for compose and Railway |
| `deploy/Caddyfile.compose`, `deploy/Caddyfile.demo` | Static serving, headers, and the compose proxy |
| `compose.yaml` | The `ui` service; the `AFR_INSECURE_NO_AUTH` comment |
| `.github/workflows/ci.yml` | The `ui` job and container checks |
| `tests/store/test_published.py`, `tests/test_demo_seed.py`, `tests/test_demo_leaks.py`, `tests/ingest/test_reads.py` | Steps 1-3 and 7 |
| `docs/ui.md`, `README.md`, `docs/designs/api-key-auth.md`, `docs/PLAN.md` | Step 11 |
