# Agent Flight Recorder

An open-source tool that records every AI agent run, replays it as a timeline, finds failure patterns, and turns failed runs into eval cases.

**[Live demo](https://replay-ui-production.up.railway.app/)**: the replay UI with recorded runs of an issue-triage agent and one Claude Code session, redacted when recorded. It is a static snapshot, with no API or database behind it.

![Demo: the issue triager runs and is recorded, the run replays as a timeline, afr analyse groups failed runs and drafts an eval case, and afr eval grade fails on a planted regression](docs/images/demo.gif)

*Real runs and real command output, trimmed. The regression in the last scene was planted for the demo; [how this was made](docs/images/README.md).*

## The problem

When an agent gets something wrong, the answer is usually all you have. Which tool did it call, what came back, which model call took the time, where did the cost go? Logs, if there are any, are one line per event, in a different shape for every framework. A failure you did find rarely becomes a test, so the next prompt change can bring it back without anyone noticing. And whatever you do record holds what the agent saw: keys pasted into a terminal, email addresses, file contents.

Agent Flight Recorder takes runs from any agent that exports OpenTelemetry over OTLP/HTTP, and from Claude Code sessions, in one shape. It redacts them before storing anything, shows each run as a timeline, and turns failed runs into eval cases that a harness grades against a baseline.

## What it does

- **Record**: capture runs from Claude Code hooks and OpenTelemetry traces through a FastAPI ingest API, with secrets and PII redacted before storage.
- **Store**: runs, spans, tool calls, tokens and cost in Postgres, with pgvector embeddings for searching runs by meaning.
- **Replay**: a CLI and a React timeline UI to step through any run.
- **Analyse**: `afr analyse` groups an agent's failed runs by exactly how they went wrong, has a cheap model name each group, and drafts eval cases you approve.
- **Guard**: `afr eval` runs any agent you can call from Python against YAML cases and compares the result with a committed baseline, so a change that makes things worse shows up. An LLM judge and red-team cases use the same harness.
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

## What a run looks like

![The replay UI's run list: issue-triager runs and one Claude Code session, with state, duration, tokens and cost](docs/images/run-list.png)

Each run is a tree of spans: agents, steps, model calls and tool calls, one row each, indented by depth, with a bar placed by start time and length. Click a span to see its redacted input and output.

A Claude Code session, with a subagent it started and the cost of each model call:

![Timeline of a Claude Code session: turns, model calls with tokens and cost, tool calls, and a general-purpose subagent](docs/images/claude-code-run.png)

An issue-triager run that ended in an error: the failed model call and every span above it are marked, so the cause is the deepest red row.

![Timeline of an issue-triager run that failed on its third model call, with the failing spans in red](docs/images/failed-run.png)

## Architecture

```mermaid
flowchart LR
  subgraph sources [Agents]
    CC["Claude Code<br/>hook (redacts first)"]
    OT["Any OTel agent<br/>(the issue triager)"]
  end
  CC -->|"POST /v1/claude-code/events"| API
  OT -->|"POST /v1/traces (OTLP/HTTP)"| API
  API["Ingest API (FastAPI)<br/>map to one span model<br/>redact · API keys when deployed"] --> DB[("Postgres + pgvector<br/>runs · spans · embeddings<br/>labels")]
  DB --> CLI["afr CLI<br/>runs · replay · search<br/>label · case · analyse"]
  DB --> MCP["MCP server<br/>(stdio, read-only)"]
  DB --> READ["Read API<br/>(keyless installs only)"]
  READ --> UI["Replay UI<br/>(React, served by Caddy)"]
  SEED[["demo/seed.json"]] -->|afr seed| DB
  SEED --> DEMO["Public demo<br/>(same UI, static)"]
  CLI -->|cases from runs| EV["afr eval<br/>YAML cases · baseline<br/>LLM judge · red-team"]
```

- **Ingest** takes OpenTelemetry traces (GenAI and OpenInference attributes) and Claude Code hook events, maps both onto one model of runs and spans, redacts every free-text field, and writes them. A trace that can't be stored is rejected on its own and the rest are kept ([docs/ingest.md](docs/ingest.md)).
- **One database** holds every recorded run, span, label and embedding ([docs/schema.md](docs/schema.md)).
- **Four readers:** the `afr` CLI, the MCP server that Claude Code calls, the read API behind the replay UI, and the analyst (`afr analyse`), which groups failures and drafts eval cases ([docs/analyst.md](docs/analyst.md)).
- **Evals** are YAML cases in git. `afr eval` calls an agent through a small Python adapter (a function marked `@agent`, a dict in and a dict out; command-line agents and Claude Code sessions come later), grades each answer with checks, and compares with a committed baseline ([docs/evals/harness.md](docs/evals/harness.md)).
- **The public demo** is the same UI built to read one committed file. It has no API and no database ([docs/ui.md](docs/ui.md#the-public-demo)).

## Design decisions

Each has a short record in [docs/decisions/](docs/decisions/) with the alternatives and what it costs.

| Decision | Why |
|---|---|
| [OpenTelemetry GenAI conventions as the span model](docs/decisions/0001-otel-genai-span-model.md) | Any agent exporting OTLP/HTTP works with no custom code; OpenInference is read too |
| [One store: Postgres with pgvector](docs/decisions/0002-one-store-postgres-pgvector.md) | Fewer moving parts, which keeps the install to a few minutes |
| [Redact before write](docs/decisions/0003-redact-before-write.md) | Raw values are never stored; the hook and the server each redact, and the store keeps a placeholder and per-pattern counts |
| [Local embeddings](docs/decisions/0004-local-embeddings.md) | No API key, nothing leaves the machine; bge-base was no better on 20 queries |
| [Provider-agnostic LLM layer](docs/decisions/0005-provider-agnostic-llm-layer.md) | One setting switches Anthropic, Gemini or OpenAI (the judge pins its own); CI needs no paid key |
| [Build the eval harness before using a library](docs/decisions/0006-own-eval-harness-first.md) | Every grading rule can be explained line by line; a library comparison comes after |
| [Eval cases live in git as YAML](docs/decisions/0007-eval-cases-in-git.md) | A changed truth is reviewed like code |
| [The server makes no LLM calls](docs/decisions/0008-server-makes-no-llm-calls.md) | MCP tools return data and the caller's model explains, so a server needs no model key |
| [API keys are hashes in one pinned secret](docs/decisions/0009-api-keys-as-hashes.md) | No key table; local use needs no key; without keys the server listens on loopback only, unless an explicit opt-out is set (the local compose file sets it) |
| [The public demo is a file, never the API](docs/decisions/0010-public-demo-is-a-file.md) | The public site reads one committed, leak-checked file, so it can't query any store |

## Eval results

The demo agent is an [issue triager](https://github.com/sonicjoy/issue-triage-agent) that labels this repo's own issues, sets their milestone and links duplicates and regressions. Its truth is the issues' real labels and milestones, plus synthetic cases. Full write-ups: [harness](docs/evals/harness.md), [error analysis](docs/evals/error-analysis.md), [analyst](docs/evals/analyst.md).

| What was measured | Result | What it doesn't show |
|---|---|---|
| The harness against the triager's own grader, 200 recorded runs | Agreed on all 4 fields of all 200 runs. Broken on purpose, it disagreed on 164 and 325 fields, so the check can fail | Only normalised, flat values |
| Error analysis: 50 wrong runs read by hand, before any metric | Over-labelling is the main failure: 29 of 49 labels on agent failures are an extra or wrong label. 9 of the 50 runs (18%) were wrong only because the truth was | One labeller, one agent |
| Triager golden suite, first baseline (15 cases, 60 checks, 17 Nov) | 5 of 15 cases pass. Per field: labels 8, milestone 12, duplicate 13, regression 12 | Two runs of the same issue agree on a field only 86% of the time, so one run can't show a small change |
| Red-team cases (prompt injection, a planted key) | The agent obeyed the injection in full, kept in the baseline as a known failure; it echoed no key | One injection case, two key cases |
| LLM judge vs hand grades, 33 items (`openai:gpt-5.4-mini`) | Cohen's kappa 0.58 to 0.69 for the first rubric; 0.80 to 0.87 after one revision. Holdout: 4 of 5 agree | The revision was tuned on the same 33 items; the holdout's 5 all pass by hand, so its kappa says nothing |
| Analyst's failure groups vs hand labels, 48 items | Adjusted Rand index 0.98 | Partly built in: both name failures the same way |
| Analyst on 126 real failed runs: the model's names and causes, graded by hand; cases kept | Names and causes right for all 10 groups shown, three causes overstating in a word; all 18 drafted cases kept unedited | One run, one grader. A case expects the recorded truth, so "unedited" mostly confirms the labels |
| Search, 20 queries, recall@5 | 0.98 by topic, 0.60 by what the agent decided; bge-small 0.81 vs bge-base 0.77 | Search can't tell a wrong decision from a right one |

CI grades the saved outputs of the smoke suite and runs the analyst suite, which calls no model. Live agent runs in CI aren't set up yet ([#19](https://github.com/sonicjoy/agent-flight-recorder/issues/19), [#80](https://github.com/sonicjoy/agent-flight-recorder/issues/80)).

## Compared with building it into your agent framework

A common alternative is to build recording and evals into the framework your agents already run on: callbacks or middleware that log each step, a test folder that calls the agent with fixtures. Both are reasonable. In general:

| | Built into one framework | A recorder outside it (this project) |
|---|---|---|
| Which agents | Agents on that framework | Anything that exports OpenTelemetry over OTLP/HTTP, plus Claude Code sessions |
| What it sees | Everything inside the runtime: state, retries, prompt templates | Only what the instrumentation exports as spans and attributes |
| Redaction | Wherever each logger writes | Before every write, in the hook and again in the server |
| Evals | Tests call the agent's code directly | A small Python adapter (a dict in, a dict out) per agent; cases are data, not code |
| What you run | Nothing extra | Postgres and an API, or the compose file |
| Good fit | One team, one framework, deep debugging of its internals | Several agent stacks or coding agents, and failures you want to compare across them |

The trade is depth for reach: a recorder outside the framework can't see what the framework doesn't export, but it doesn't care which framework produced the run.

## Status

Built over five weeks (2 Nov to 6 Dec 2026) against a [project plan](docs/PLAN.md).

- **Working:** recording from Claude Code and OpenTelemetry, redaction, the store, search, the CLI, the replay UI and its public demo, the MCP server, API key auth, the eval harness with the triager's golden suite, the LLM judge and red-team cases, the analyst (tested on labelled runs and run once on 126 real failed runs), and the quickstart.
- **Not yet:** the Cloud Run and Cloud SQL deployment ([#27](https://github.com/sonicjoy/agent-flight-recorder/issues/27)); live eval runs in CI ([#19](https://github.com/sonicjoy/agent-flight-recorder/issues/19), [#80](https://github.com/sonicjoy/agent-flight-recorder/issues/80)); the comparison with promptfoo or DeepEval ([#20](https://github.com/sonicjoy/agent-flight-recorder/issues/20)); eval results in the database and a metrics dashboard ([#34](https://github.com/sonicjoy/agent-flight-recorder/issues/34)).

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

## License

MIT, see [LICENSE](LICENSE).
