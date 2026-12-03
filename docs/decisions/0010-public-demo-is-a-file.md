# 10. The public demo is a file, never the API

- **Status:** Accepted
- **Decided:** 2026-11-30, with the [replay UI design](../designs/replay-ui.md)

## Context

The project needs a link a reader can click. The store holds the owner's Claude Code sessions, and redaction removes secrets but keeps working folders, host and process names, label authors and label notes on purpose ([redaction.md](../redaction.md)). So putting a public UI in front of the real store, or of any store the owner records into, would publish those.

## Decision

- The public demo site reads one committed file, `demo/seed.json`: demo runs, their spans and human labels, with only a fixed list of published fields. It has no database and no API, and is the same UI image built in snapshot mode, hosted on Railway ([ui.md](../ui.md#the-public-demo)).
- The read API (`/v1/runs` and two routes under it) is mounted only when the app runs without API keys (loopback or `docker compose`), so it never exists on a deployed instance.
- The export script writes the home folder as `<home>` and refuses to write a leak: a home-folder path, an email address, or an identifier from the owner's git-ignored list. CI fails if the seed stops loading, grows past 5 MB, or holds a path or an email address.

## Alternatives

From the [design](../designs/replay-ui.md#alternatives-considered):

- **FastAPI serves the built UI.** With keys on, the browser can't send a Bearer header on page load, so the page itself would get 401.
- **A demo backed by a database** (serverless functions with a hosted Postgres, or Railway with Postgres). A second backend with its own secrets and attack surface, to serve what one static file serves.
- **A snapshot of route responses built from a loaded database.** Needs a database to build and a second copy of every span body; the seed already holds everything the UI reads.
- **Server-rendered pages (Jinja and htmx).** About half the code, no Node toolchain; React and TypeScript were kept for the portfolio.

## Consequences

- The demo never shows live data, and refreshing it is a manual export and commit.
- The same seed is what `docker compose run --rm --build seed` loads in the quickstart, so the demo site and a fresh local install show the same runs.
- CI has no copy of the owner's identifier list, so that part of the leak check runs only on the owner's machine at export.
