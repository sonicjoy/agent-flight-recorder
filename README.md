# Agent Flight Recorder

An open-source tool that records every AI agent run, replays it as a timeline, finds failure patterns, and turns failed runs into eval cases.

> Status: early development.

**[Live demo](https://replay-ui-production.up.railway.app/)**: the replay UI with recorded runs of an issue-triage agent and one Claude Code session, redacted when recorded. It is a static snapshot, with no API or database behind it.

## What it does

- **Record**: capture runs from Claude Code hooks and OpenTelemetry traces through a FastAPI ingest API, with secrets and PII redacted before storage.
- **Store**: runs, spans, tool calls, tokens and cost in Postgres, with pgvector embeddings for searching runs by meaning.
- **Replay**: a CLI and a React timeline UI to step through any run.
- **Analyse**: `afr analyse` groups an agent's failed runs by exactly how they went wrong, has a cheap model name each group, and drafts eval cases you approve.
- **Guard**: an eval harness and red-team set that run in CI so regressions fail the build.
- **Query**: an MCP server so agents can search past runs and ask "why did run X fail?"

## Quickstart

You need Docker with Compose v2 (Docker Desktop, running, on Windows and macOS). No Python, Node or API keys. From a clone of this repo, run these one after the other:

```sh
docker compose up -d --build
docker compose run --rm --build seed
```

Then open <http://127.0.0.1:8080>: the replay UI lists the demo runs (17 issue-triager runs and one Claude Code session), each with its timeline. The first command builds and starts Postgres, the API and the UI; the second loads `demo/seed.json` into the store. About 70 seconds from a clean clone on a GitHub-hosted ubuntu-latest runner (4 cores, measured 2026-12-03; build and start 61 s, seed 8 s, UI serving all runs under 1 s; [run](https://github.com/sonicjoy/agent-flight-recorder/actions/runs/47145191224)). A first build on your machine may take longer.

- **"No runs recorded yet":** the seed hasn't been loaded; run the second command.
- **A port is in use:** the stack needs 8080 (UI), 4318 (API) and 5433 (Postgres) on 127.0.0.1. Stop whatever holds them and run the first command again.
- **"nothing was loaded: the seed loads only into an empty store":** your store already holds other runs. The message gives the commands for a separate demo store that keeps yours.

Running the seed again prints "already loaded" and changes nothing. `docker compose down` stops it all and keeps the data. Search needs embeddings first: `uv run afr embed` (see [docs/search.md](docs/search.md)).

## Development

Requires [uv](https://docs.astral.sh/uv/), Python 3.12+ and Docker (for the run store's Postgres).

```bash
uv sync                          # create .venv and install dependencies
uv run pre-commit install        # run checks on every commit
cp .env.example .env             # then fill in your keys
docker compose up -d --build     # Postgres on 127.0.0.1:5433, the tables migrated, and the
                                 # API recording OTLP traces on http://127.0.0.1:4318/v1/traces
```

To run the API yourself instead (`uv run afr serve`, same port), start Postgres alone with `docker compose up -d db` and create the tables with `uv run afr db upgrade`. See [docs/ingest.md](docs/ingest.md#in-a-container).

Any OpenTelemetry-instrumented agent can send traces to `afr serve`: set `OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:4318`. See [docs/ingest.md](docs/ingest.md).

To look at what was recorded: `uv run afr runs list`, `uv run afr runs show last` and `uv run afr replay last`. See [docs/cli.md](docs/cli.md). In a browser: `docker compose up -d --build`, then <http://127.0.0.1:8080>. See [docs/ui.md](docs/ui.md).

To search runs by meaning and exact words: `uv run afr embed`, then `uv run afr search "tool timed out"`. See [docs/search.md](docs/search.md).

To run an agent against eval cases: `uv run afr eval run --suite smoke`. See [docs/evals/harness.md](docs/evals/harness.md).

To record Claude Code sessions in a project, run `uv run afr hook install --project <path>` (project-level only). See [docs/claude-code.md](docs/claude-code.md).

Costs come from `src/flight_recorder/pricing.yaml`. A weekly workflow checks its Claude rates against Anthropic's pricing page and opens a PR when they change; run the same check with `uv run afr pricing check`. See [docs/llm-providers.md](docs/llm-providers.md#keeping-claude-prices-current).

`docker compose down` stops it all and keeps the data; `docker compose down -v` deletes it. The schema, how traces map onto it, and the rules for changing it without losing data: [docs/schema.md](docs/schema.md).

Checks (the same ones CI runs on every pull request):

```bash
uv run pre-commit run --all-files   # everything, including gitleaks
uv run ruff check && uv run ruff format --check
uv run pyright
uv run pytest                       # database tests skip if Postgres isn't running
```

The commit hook skips the wall-clock tests (`-m "not timing"`), which a busy machine can miss; CI runs them on every pull request.

## Roadmap

See the [project plan](docs/PLAN.md) and [milestones](https://github.com/sonicjoy/agent-flight-recorder/milestones).

- [x] Demo agent: LangGraph issue triager, in its own repo: [issue-triage-agent](https://github.com/sonicjoy/issue-triage-agent)
- [ ] Recorder core: trace schema, ingest API, redaction, pgvector search, replay CLI
- [ ] Evals and guardrails: eval harness, golden cases, LLM-as-judge, red-team set, CI
- [ ] Analyst agent, MCP server, Docker + Terraform deployment to Cloud Run
- [ ] Replay UI and launch
