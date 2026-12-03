# Replay UI

A browser view of recorded runs: a run list, a timeline for each run, and a panel with one
span's redacted input and output. Design: [designs/replay-ui.md](designs/replay-ui.md).

## Run it

```powershell
docker compose up -d --build
docker compose run --rm --build seed   # optional: load the demo runs into an empty store
```

Then open <http://127.0.0.1:8080>. The second command loads `demo/seed.json` only into a
store with no runs, and writes nothing otherwise ([cli.md](cli.md#afr-seed-file)). The `ui` service serves the app and passes `/v1/*` to the
API container, which reads your store. No key is asked for: compose runs the API without keys,
published on `127.0.0.1` only.

The read routes it uses exist only when the API runs without keys (`afr serve` on loopback,
or compose). With keys, as on Cloud Run, they are not mounted, so an ingest key can never
read what was recorded.

| Route | Answer |
|---|---|
| `GET /v1/runs?limit=&source=&agent=&status=&since=&until=&cursor=` | The newest matching runs (1-200 a page, default 100), and `next`: the cursor for the following page, or null |
| `GET /v1/runs/{id}` | A run and its spans, as a flat list in tree order with each span's depth |
| `GET /v1/runs/{id}/spans/{span_id}` | One span's redacted input and output (404 unless it is in that run) |

Every answer holds the published fields only (`store/published.py`): never raw attributes,
label authors or label notes.

The run list's filters are `afr runs list`'s: `source` and `agent` match exactly, `status` is
one of `ok`, `error`, `unset`, `running` or `unfinished`, and `since` and `until` take what
`--since` does (`2h`, `3d`, a date, or a date and time; without a zone, the API's local time).
An empty value is no filter; a bad one is a 400 naming it. A page resumes after the last run
of the one before (newest start first, then id), so runs that share a start time are never
repeated or skipped. A cursor is opaque: pass back the `next` you were given.

In the app, the filters sit above the run list and live in the URL (`#/?agent=...&status=error`),
so the back button, a reload and a shared link keep them. The From and To days are whole
days in your browser's time zone; the app sends them as times with an offset. The demo site
answers the same filters from the seed.

## Work on it

```powershell
cd ui
npm ci
npm run dev
```

`npm run dev` serves the app with hot reload and passes `/v1` to `127.0.0.1:4318`, so run the
API too (`uv run afr serve`, or `docker compose up -d`). Tests and the type-check:

```powershell
npx vitest run
npx tsc --noEmit
```

Dependencies are exact versions, and `.npmrc` refuses anything published after its `before=`
date, which is kept at least two weeks back (raise it by hand when updating).

## The public demo

The demo site is the same image built in snapshot mode: it reads `demo/seed.json` in place of
the API and has no database, no API and nothing from your store beyond the runs in the seed.
It is meant to be built by Railway from `ui/Dockerfile` with `VITE_DATA=snapshot` and
`CADDYFILE=demo`, from `main` only, after CI passes (the service is set up with #29's first
seed).

To refresh the seed (it reads your store read-only, reprices with today's `pricing.yaml`,
writes your home folder as `<home>`, and refuses to write a leak):

```powershell
uv run python scripts/demo_seed.py export --run <id> --run <id> ...
```

It needs `demo/.denylist`: your own identifiers, one per line (full name, user names, host
names, email addresses). The file is git-ignored. Entries match however they are written
(case, spaces, dots, joined to other words: "Ada Lovelace" also catches "AdaLovelace2").
Public names the demo has to show, such as the GitHub handle in the repository's links, are
listed in `PUBLIC_STRINGS` in `src/flight_recorder/demo.py` and skipped as whole words before
matching, so a user name that is part of one can still be listed. An entry that holds a public
name itself (a host name or email domain starting with the handle) is matched with nothing
skipped. CI checks the committed seed against home folders, email addresses and today's
redaction patterns, and checks that it still loads through `record_run` into exactly what it
describes; a `pricing.yaml` change fails that check until the seed is exported again.

### Recording a demo Claude Code session

Record it where nothing personal can get into it: a folder outside your home folder, with a
demo git identity.

```powershell
New-Item -ItemType Directory -Force C:\afr-demo; git -C C:\afr-demo init; git -C C:\afr-demo config user.name "AFR Demo"; git -C C:\afr-demo config user.email afr-demo@example.com
```

```powershell
uv run afr hook install --project C:\afr-demo
```

Then start Claude Code there with a fresh profile: none of your own setup loads, so nothing
of yours can reach the recording. Your MCP servers would otherwise run (the `afr` tools read
your store, and their answers would be recorded), and so would your plugins, skills, global
`CLAUDE.md` and memory. The fresh profile asks you to log in once.

```powershell
$env:CLAUDE_CONFIG_DIR = "C:\afr-demo-profile"; claude --strict-mcp-config
```

Give it one small task, exit, close that terminal (the variable goes with it), and run
`uv run afr hook uninstall --project C:\afr-demo`.
Before exporting, read the session's spans for anything from outside `C:\afr-demo`: other
folders or repositories, your own notes or memory files, tool output that quotes other
sessions. The leak check catches paths, emails and your listed identifiers; it can't judge
the rest. The export also refuses any text today's redactor would still redact.
