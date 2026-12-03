# Quickstart: seed the demo runs into a local stack (#30)

*   **Author:** Joe Luo
*   **Status:** Approved
*   **Date:** 2026-12-03

--------------------------------------------------------------------------------

## Overview

Today, someone who clones the repository and starts the stack sees an empty replay UI. The demo runs exist only in `demo/seed.json` and on the Railway demo site, and nothing loads them into a local store. This design adds the missing step: one compose command that loads the seed file into the local store, plus a CI check that the quickstart keeps working.

After this change, a newcomer with only Docker types two commands from a clean clone, one after the other:

```sh
docker compose up -d --build
docker compose run --rm --build seed
```

Then http://127.0.0.1:8080 lists every run in `demo/seed.json`. There are 18 today: 17 issue-triager runs and 1 Claude Code session.

It has three parts:

*   **`afr seed`:** a new CLI command that loads a seed file into the store through the existing `demo.load_seed`. It writes only into an empty store, and it checks the store and loads in one transaction.
*   **A `seed` compose service:** a one-shot container in a compose profile, built from the same Dockerfile as the API, with `demo/seed.json` mounted read-only. Plain `up` never runs it.
*   **A quickstart job in CI:** a script that runs the README's commands on a clean GitHub runner, checks that the UI serves every seed run, and records how long each phase took. The README states those times.

The owner narrowed [#30](https://github.com/sonicjoy/agent-flight-recorder/issues/30) on 2026-12-03. Eval results are dropped from its done-when, and the time is measured by a script instead of by hand.

**Terms**

| Term | Meaning |
|---|---|
| Owner, implementer | The repository's owner, who approves designs and merges; and the AI coding agent that builds this design and stops to ask the owner where the design says so. |
| Run, `source`, `external_id`, agent | A recorded agent run. `source` says how it was recorded (`otel` or `claude_code`). `external_id` is the recorder's own id for it, so a run is unique on `(source, external_id)`. `agent` is the recorded agent's name (`issue-triager`, `claude-code`); it can be empty. |
| Seed file | `demo/seed.json`: the demo runs with their spans and labels. It is committed, written by `scripts/demo_seed.py export`, and read by the Railway demo site and now by `afr seed`. |
| The seed's runs | The set of `(source, external_id)` pairs of the runs in the seed file. A run in the store is "one of the seed's runs" if its pair is in this set. The seed's `run.id` values are not used: they come from the store the seed was exported from, and loading gives each run a new id. |
| Store | The Postgres database `afr` writes to. In compose it lives in the `afr-db` volume. |
| `afr-home` | The compose volume that holds the API's home folder, including the redaction key used to replace secrets with placeholders. |
| Empty store | A store with no rows in `runs`. Spans and labels belong to runs, so an empty `runs` table means nothing to overwrite. |
| Already loaded | Every one of the seed's runs is in the store. Other runs may be there too. |
| Clean clone | A fresh `git clone` on a machine with Docker running and no images, volumes or build cache from this project. |
| Caddy | The web server in the `ui` container. It serves the replay UI on port 8080 and forwards `/v1/*` to the API. |
| Review ledger | `.review/LEDGER.md`: the git-ignored list where past reviews record open items. One open row says that `load_seed` overwrites existing runs' span attributes. |

## The Problem

*   **The quickstart shows nothing.** PLAN.md's first definition-of-done item, the one marked never to be cut, asks for a public repo where "`docker compose up` plus `afr seed` shows the replay UI with demo runs in under five minutes".
    *   `afr seed` doesn't exist.
    *   `up` gives an empty list ("No runs recorded yet").
    *   The API image can't load the runs either, because `.dockerignore` is an allowlist that keeps `demo/` out of it.
*   **#31 and #32 depend on it.** The README (#31) and the demo GIF (#32) both start from "clone, run, see runs". The repo goes public on 6 December.
*   **The Railway site doesn't replace it.** It shows the UI reading a static file. It does not show the stack running, storing runs and serving them from a store the reader controls.
*   **A careless loader can damage a real store.** `load_seed` writes through `record_run`, which updates a run that already exists under the same `(source, external_id)` and replaces its spans. The seed keeps only each span's token usage, not the attributes the recorder stored. So loading the seed over an existing run wipes those attributes. The owner's own store holds the very runs the seed was exported from, under the same keys. This is the open row in the review ledger, and this design must close it.
*   **Nothing would catch a broken quickstart.** No CI job runs `docker compose up`. A change to compose.yaml, the Dockerfile, a migration, the CLI or the Caddy config could break the README's commands without any check failing.

## Goals

1.  From a clean clone, `docker compose up -d --build` then `docker compose run --rm --build seed` makes http://127.0.0.1:8080 list every run in seed.json.
2.  Running the seed again prints "already loaded" with the counts, exits 0 and writes nothing: no run or span `updated_at` changes. This holds even when the store also holds other runs.
3.  Any store that is not empty and does not hold all of the seed's runs is refused. The command exits 1, writes nothing, and prints the store's run count and a way out that keeps the existing data.
4.  A load that fails partway leaves none of the seed's runs in the store.
5.  The API image is unchanged: `Dockerfile` and `.dockerignore` are not edited, and the seed is not copied into it. The UI image's existing snapshot build, which copies the seed for the Railway site, is also unchanged.
6.  A CI job runs the README's commands on every PR and every push to main. It fails if the UI does not serve every seed run, or if the README's commands differ from the ones it runs.
7.  The README states the phase times CI measured, with the runner, its core count and the date, and links to the run.

## Non-Goals

*   **Eval results in the quickstart.** Dropped from #30 only. PLAN.md's README item (#31) still includes them.
*   **Search and embeddings.** The seed loads runs, spans and labels. Semantic search needs `afr embed`, which the README points to.
*   **Deleting runs, or a `--force` that writes into a store that isn't empty.** There is no command to delete runs, and a forced load is the overwrite this design exists to prevent.
*   **Configurable host ports.** Ports 8080, 4318 and 5433 clash today if something else uses them; the seed doesn't change that. The README says to stop the other program. Overrides are listed under Future Improvements.
*   **Upgrading a seeded store to a newer seed.** See Risks.
*   **Timing on the owner's machine.** It needs a cleared Docker cache, and its ports are in use. CI gives a repeatable number with a link.
*   **A faster build.** Only considered if the measured time is over five minutes (see Open Questions).
*   **Any change to the Railway demo site.**

## Critical User Journeys

### CUJ 1: First run from a clean clone

*   **Given:** a clean clone, Docker with Compose v2 running, and ports 8080, 4318 and 5433 free.
*   **When:** the reader runs `docker compose up -d --build`, then `docker compose run --rm --build seed`, then opens http://127.0.0.1:8080.
*   **Then:** the seed command prints `Loaded 18 runs (17 issue-triager, 1 claude-code) from /seed/seed.json. Open http://127.0.0.1:8080` and exits 0. The run list shows all 18 runs, and each opens its timeline.

### CUJ 2: Running the seed again

*   **Given:** a store the seed was loaded into, possibly with runs the reader recorded since.
*   **When:** the reader runs `docker compose run --rm --build seed` again.
*   **Then:** it prints that the seed is already loaded, with the same counts and URL, exits 0, and changes nothing in the store.

### CUJ 3: A store that isn't empty and lacks some of the seed's runs

*   **Given:** an `afr-db` volume holding runs the reader recorded before, or part of an older seed, but not all of the current seed's runs.
*   **When:** the reader runs `docker compose run --rm --build seed`.
*   **Then:** it exits 1 and writes nothing. The message says how many runs the store holds and that the seed loads only into an empty store. It gives two ways out, each of which works the same in PowerShell and bash:
    *   **Keep this store and try the demo in a separate one:** `docker compose down` (which keeps the data), then `docker compose -p afr-demo up -d --build` and `docker compose -p afr-demo run --rm --build seed`. A different project name gives new volumes, so the demo gets its own empty store. To go back: `docker compose -p afr-demo down`, then `docker compose up -d`.
    *   **Delete this store:** `docker compose down -v`. This deletes every recorded run and the redaction key in `afr-home`.

## Open Questions

*   **Is the cold start under five minutes on a GitHub runner?** Answered 2026-12-03: about 69 s on ubuntu-latest, 4 cores (pull 4 s, `up --build` 57 s, seed 8 s, UI serving under 1 s; from the log timestamps of PR #90's first CI run). The README states it.

## Technical Plan

```text
 docker compose up -d --build              docker compose run --rm --build seed
 ┌────┐   ┌─────────┐   ┌─────┐   ┌────┐       ┌──────────────────────────────┐
 │ db │──▶│ migrate │──▶│ api │◀──│ ui │       │ seed (profile "seed")        │
 └────┘   └─────────┘   └─────┘   └────┘       │ build: . (same Dockerfile)   │
    ▲          │  (completed)                  │ demo/seed.json → /seed (ro)  │
    │          └──────────────────────────────▶│ afr seed /seed/seed.json     │
    │                                          └──────────────┬───────────────┘
    └───────────── one transaction: check, load, one commit ──┘
```

### 1. `afr seed PATH`

A new top-level command, `afr seed PATH`. `PATH` is required, so the command never depends on its working folder (`/home/afr` in the container). It works in this order and stops at the first failure.

1.  **Refuse on Cloud Run.** If `K_SERVICE` is set, it exits 2 with "afr seed loads demo data; it is refused on Cloud Run". This is the same check `afr serve` uses for its no-auth opt-out.
2.  **Read the file.** Each of these prints its message and exits 1:

    | Problem | Message |
    |---|---|
    | Missing | `error: no seed file at <path>` |
    | Larger than `MAX_SEED_BYTES` (checked before parsing) | `error: <path> is over <n> MB` |
    | Not UTF-8, or not JSON | `error: <path> is not a JSON seed file` |
    | A `schema_version` other than `SEED_VERSION` | `error: seed schema_version <v>, expected <SEED_VERSION>` (the existing `SeedError` text) |
    | No runs (missing, empty, or not a list) | `error: <path> holds no runs` |
    | A lone-surrogate escape anywhere (valid JSON, not valid Unicode) | `error: <path> holds text that isn't valid Unicode` |
    | Two runs with the same `(source, external_id)`, or a run missing either | `error: seed entry <n> has a duplicate or missing key` |

    No message echoes seed content.
3.  **Open the store** with `open_store(readonly=False)`. It already checks that the store is reachable and migrated, and exits 2 with the existing messages if not.
4.  **In one transaction:**
    1.  Count the store's runs (N), and how many of the seed's runs are present (P).
    2.  Decide:

        | Store | Outcome | Writes | Exit |
        |---|---|---|---|
        | P = number of seed runs | already loaded | none | 0 |
        | N = 0 | load: `load_seed(session, seed, default_redactor())`, then one commit | the seed | 0 |
        | anything else | refuse | none | 1 |

        "Already loaded" is checked first. So a store the seed went into stays "already loaded" after the reader records more runs, and the owner's own store, which holds every seed run, is reported as loaded and never written to.
    3.  **Errors during the load** roll the transaction back.
        *   A malformed entry (`KeyError`, `TypeError`, `ValueError`, pydantic's `ValidationError`, or a `RecursionError` from a value too deep to redact) prints `error: seed entry <n> is malformed (<exception type>)` and exits 1.
        *   Any database error after the store is opened, from the state check to the commit, is sorted by cause. A dropped connection (SQLAlchemy marks it `connection_invalidated`) prints the existing "can't reach the store" message and exits 2. Anything else the database refused (a NUL byte, a key too long for its index) prints `error: the store refused seed entry <n> (<exception type>)`, or `the seed` outside an entry, and exits 1.
        *   A redaction key file that can't be read or created exits 2 with its exception type only.
        *   No message prints the text of an exception raised by the parser, the database or the key file's decoding: it can quote the seed (a database error lists the row's values) or the key. afr's own messages (`RedactionKeyError`, `SeedError`) name no seed value and are printed.
        *   The "store refused" message names psycopg's own error class (`ProgramLimitExceeded`, `QueryCanceled`), so a seed fault and a store-side one read differently. A key file the OS can't read names its path.
        *   Other errors propagate. Step 2's file checks also refuse a JSON integer past Python's 4,300-digit limit ("is not a JSON seed file") and a lone-surrogate escape (`<path> holds text that isn't valid Unicode`), which no UTF-8 store or terminal can take.
5.  **Print the outcome.** Loaded and already loaded print the same counts:
    *   `Loaded 18 runs (17 issue-triager, 1 claude-code) from /seed/seed.json. Open http://127.0.0.1:8080`
    *   `The seed is already loaded: 18 runs (17 issue-triager, 1 claude-code). Open http://127.0.0.1:8080`

    Counts come from the seed file. Each run is counted under its agent, or under its `source` when it has no agent, which is the rule the run list uses. The highest count comes first, with ties in name order. The refusal goes to stderr and gives N, the rule, and the two ways out from CUJ 3.

**Why one transaction.** `load_seed` writes run by run and never commits. Suppose `afr seed` committed after each run and died halfway, from Ctrl-C or a Postgres restart. The store would hold part of the seed: not empty and not "already loaded", so every later attempt would be refused. With one commit at the end, a failure anywhere rolls the whole load back.

**Why there is no lock.** Two `afr seed` runs at once on an empty store would both see N = 0 and both load. That ends the same as one load. The second insert of each run waits on the unique index on `(source, external_id)` until the first transaction commits, then `record_run` updates that row with the same values. Labels are added with `on_conflict_do_nothing`. The API can also record a run between the check and the load. That run's key is not one of the seed's, so the store ends up with the seed plus that run, and a rollback of the seed leaves that run in place (Goal 4 speaks of the seed's runs only).

**The redaction key.** `load_seed` sends every span through `record_run`, which redacts with `default_redactor()`. The seed is already redacted, so the key doesn't change what is stored. But without the API's key, the container makes a new one and prints a "Generated a redaction key" warning. So the seed service shares the API's key source (§2). A key that can't be read keeps `default_redactor`'s own error, which exits 2 like the other store errors.

**Where the code goes.**
*   `demo.py`, next to `load_seed`:
    *   `seed_keys(seed)` returns the key set, and raises `SeedError` on an empty seed or a duplicate or missing key.
    *   `seed_state(session, keys)` returns `empty`, `loaded` or `other`, reading only. It is separate so it can be tested on a session without the CLI.
*   A new `cli/seed.py` holds the command. It imports `demo` inside the command, like the other CLI modules, so `afr --help` stays fast. It is registered in `cli/__init__.py`.
*   `load_seed`'s docstring is reworded: it writes over existing runs with the same keys, so callers use `afr seed`, which writes only into an empty store.

### 2. The `seed` compose service

```yaml
seed:
  build: .
  profiles: ["seed"]
  command: ["afr", "seed", "/seed/seed.json"]
  environment:
    <<: *api-env
    AFR_REDACTION_KEY:
  volumes:
    - afr-home:/home/afr/.afr
    - type: bind
      source: ./demo/seed.json
      target: /seed/seed.json
      read_only: true
      bind:
        create_host_path: false
  depends_on:
    migrate:
      condition: service_completed_successfully
```

*   **The profile** keeps plain `up` from starting it. Compose v2 starts a profiled service when `run` names it, so the README needs no `--profile`.
*   **One file is mounted, not `./demo`.** Mounting the folder would put the git-ignored `demo/.denylist` inside the container on the owner's machine, along with anything added to `demo/` later. With `create_host_path: false`, a missing `seed.json` fails the `run` with an error. The short syntax would instead create an empty folder in its place.
*   **`build: .` with `run --build`.** The seed builds from the same Dockerfile and context as `migrate` and `api`, so BuildKit reuses the layers `up --build` just built and the step takes seconds. `--build` also means a reader who pulled new code never runs an old image that lacks `afr seed`. No `image:` name is shared between services, because nothing checks how several services building one tag behave on Docker Desktop.
*   **`depends_on: migrate`** means that if the seed runs first, it starts `db` and `migrate` itself. When `up` ran first, `migrate` has already completed. The README asks for the commands one after the other, and a CI run checks that order.
*   **The `*api-env` anchor, `AFR_REDACTION_KEY` and the `afr-home` volume** match `api`, so the seed uses the same database URL and redaction key.
*   **`ui` waits for the API.** The `ui` service's `depends_on` changes to `api: condition: service_healthy`, using the healthcheck the API image already has. The UI then never serves a 502 while the API starts, so the README needs no troubleshooting line for it.

### 3. The quickstart job in CI

`scripts/quickstart_check.sh` runs in a `quickstart` job added to `.github/workflows/ci.yml`. ci.yml runs on every PR and every push to main, so no path filter can go stale. The job runs beside the Python jobs, which take longer, so it does not lengthen a CI run. Superseded PR runs are cancelled by ci.yml's existing concurrency group.

The script:

1.  **Refuses to run outside CI.** Unless `CI=true`, it exits with a message saying it deletes its compose volumes. It also sets `COMPOSE_PROJECT_NAME=afr-quickstart`, so every compose command, including the final `down -v`, touches only its own containers and volumes, never a developer's `afr-db` or `afr-home`.
2.  **Checks the README.** The README's Quickstart code block must contain exactly the two command lines the script runs. Otherwise the script fails and names the line that differs.
3.  **Pulls the base images** with `docker compose pull --ignore-buildable`, retrying once after 30 s on failure. This guards against a registry error.
4.  **Runs the commands** `docker compose up -d --build`, then `docker compose run --rm --build seed`. Each phase is timed.
5.  **Waits for the UI.** It polls `http://127.0.0.1:8080/v1/runs?limit=<n>` every 2 s, up to 120 s, until the response holds n runs. The request goes through Caddy, as a browser's would. n is read from the file with `jq '.runs | length' demo/seed.json`; the script never hard-codes 18. It then checks that `/` returns 200.
6.  **Runs the seed again.** It must exit 0 and print "already loaded".
7.  **Writes the times** for each phase (pull, build and start, seed, wait) and the total to the job summary and the log, with the runner's core count (`nproc`).
8.  **Cleans up.** On any failure, a trap prints `docker compose ps` and `docker compose logs`. The script always finishes with `docker compose down -v`.

The job fails when the quickstart breaks, not when it is slow. Runner speed varies, so a time limit would fail PRs for reasons unrelated to their change.

The README states the times themselves, not only a link, because Actions logs expire after 90 days. The line reads: "About N minutes from a clean clone on a GitHub-hosted ubuntu-latest runner (C cores, measured YYYY-MM-DD; build and start X min, seed Y s; [run](URL)). A first build on your machine may take longer." If N is over 5, the implementer stops and asks the owner first (Open Questions).

### 4. Docs

*   **README.md:** a `## Quickstart` section before Development, holding:
    *   prerequisites: Docker with Compose v2, and Docker Desktop running on Windows and macOS; no Python, Node or API keys needed;
    *   the two commands, to run one after the other;
    *   the URL and the measured times;
    *   troubleshooting: "No runs recorded yet" means run the seed; a port in use means stop whatever uses 8080, 4318 or 5433.

    #30 owns this section; #31 restructures the README around it.
*   **docs/cli.md:** `afr seed`, its outcomes, messages and exit codes.
*   **docs/ui.md** ("Run it"): the seed step.
*   **compose.yaml** header comment: the seed command and the profile.
*   **demo/README.md:** it says "about 20" runs; there are 18. Add how to load them locally.
*   **docs/PLAN.md**, definition-of-done line: the two commands.
*   **docs/designs/replay-ui.md:** its `afr seed` non-goal points to this design.

## Risks

| Risk | Kind | Handled by |
|---|---|---|
| The check script deletes a developer's store | Data loss | §3 step 1: it refuses to run outside CI and uses its own project name |
| `afr seed` writes over recorded runs | Data loss | §1: it writes only into an empty store, and "already loaded" writes nothing. The owner's store is reported as already loaded. This closes the review ledger's row for `afr seed`. |
| The seed file leaks the owner's identifiers into a container | Security | §2: one file is mounted, never `demo/` with its `.denylist` |
| `afr seed` runs against the production store | Security | §1 step 1: refused when `K_SERVICE` is set. Nothing on Cloud Run runs it. |
| A load dies partway | Failure | §1: one transaction and one commit, so the store keeps none of the seed |
| A malformed or oversized seed | Failure | §1 steps 2 and 4.3: exit 1 with a fixed message; `MAX_SEED_BYTES` (5 MB) bounds the file and the transaction |
| A seed re-exported after launch | Limit | "Already loaded" matches keys, not content. A store with the old seed reports "already loaded" if the runs are the same, or is refused if runs were added or removed. The new seed is reached through CUJ 3's separate stack. Upgrading a seeded store is not supported. |
| CI covers only Linux Docker Engine | Gap | Step 6: one manual run on Docker Desktop for Windows, recorded in the PR |
| A registry error fails a PR | Failure | §3 step 3: one retry on the base-image pull |
| Commands run in parallel on a brand-new stack | Failure | The README asks for one after the other. In parallel, `migrate` or the redaction key's first write can race; a second try succeeds. |
| The time is over five minutes | Promise | Open Questions: the implementer stops before the README claims anything. The build is expected to be most of the time; the phase times will show it. |
| The reader's Compose is older than v2 | Compatibility | `run` on a profiled service and `service_completed_successfully` need v2. The README states it; Docker Desktop has shipped v2 since 2022. |
| The time is measured while the repo is private | Accuracy | The README names the runner's core count; #33 (launch) re-measures once the repo is public. |

## Alternatives Considered

### A. Don't do #30: point readers at the Railway demo site

*   **Pros:** no work; the site already shows the UI with the demo runs.
*   **Cons:** the site reads a static file. It does not show the stack building, storing runs and serving them from a store the reader controls, which PLAN.md's first definition-of-done item asks for.
*   **Reason for Rejection:** Rejected by author: the quickstart is the item PLAN.md marks never to be cut, and #31 and #32 build on it.

### B. Build the compose UI in snapshot mode (`VITE_DATA=snapshot`)

*   **Pros:** no new code; the UI would show the seed straight after `up`.
*   **Cons:** the UI would read a file baked into it and never call the API. Runs the reader records would never appear.
*   **Reason for Rejection:** Rejected by author: it demonstrates a static page, not the recorder.

### C. Copy the seed into the API image, or a separate demo image

*   **Pros:** no mount; `afr seed` could find the file by itself.
*   **Cons:** `.dockerignore` is an allowlist that keeps the API image to code, and the same image goes to Cloud Run. A separate demo image is one more thing to build, tag and keep in step.
*   **Reason for Rejection:** Rejected by author: a read-only mount at run time gives the same result with no image change.

### D. Seed automatically on `up`, or through a `demo` profile on `up`

*   **Pros:** one command instead of two.
*   **Cons:** plain `up` would write demo runs into stores people use for their own sessions. With a profile, `docker compose --profile demo up -d --build` starts everything in the background, so a refusal shows only in `docker compose logs`.
*   **Reason for Rejection:** Rejected by author: a foreground `run` prints the outcome in the reader's terminal, and its exit code is easy for the CI check to read.

### E. Store rule: refuse unless the store holds exactly the seed's runs

*   **Pros:** the simplest rule to state.
*   **Cons:** a reader who seeded and then recorded one run of their own is refused on a second seed, with a message offering to delete their data.
*   **Reason for Rejection:** Rejected by author: where it differs from the chosen rule, neither rule writes anything, so the chosen rule costs no safety.

### F. Store rule: load alongside existing runs when no keys overlap

*   **Pros:** returning readers with their own runs can still load the demo.
*   **Cons:** demo runs mixed into a real store cannot be removed, because there is no command to delete runs. A partial overlap (an older seed) still needs a refusal.
*   **Reason for Rejection:** Rejected by author: it trades a clear rule for data the reader can't clean up. A separate stack (`-p afr-demo`) gives the same result without mixing.

### G. Skip runs that already exist and load the rest

*   **Pros:** works on any store.
*   **Cons:** any write into a store that holds runs is the overwrite the review ledger records, and the owner's store holds the seed's source runs under the same keys.
*   **Reason for Rejection:** Rejected by author: the protecting property is "writes only land in an empty store", and this breaks it.

### H. Time the quickstart by hand on the owner's machine

*   **Pros:** no CI work.
*   **Cons:** it needs a cleared Docker cache and free ports (5433, 4318 and 8080 are in use there), gives one number nobody can repeat, and leaves the quickstart unguarded afterwards.
*   **Reason for Rejection:** Rejected by author: a clean GitHub runner gives a repeatable number, and the same job guards every later PR.

### I. Pass the seed on stdin instead of mounting it

*   **Pros:** no volume entry.
*   **Cons:** `docker compose run --rm -T seed < demo/seed.json` doesn't work in PowerShell, which has no `<` redirection.
*   **Reason for Rejection:** Rejected by author: the README's commands must work the same on Windows, macOS and Linux.

### J. Fail the CI job above a time limit

*   **Pros:** a slow quickstart would be caught automatically.
*   **Cons:** runner speed and registry download speed vary between runs, so PRs would fail for reasons unrelated to their change.
*   **Reason for Rejection:** Rejected by author: the job reports the times and fails only when the quickstart breaks.

### K. A separate `afr_demo` database in the same Postgres container

*   **Pros:** a returning reader keeps their store and gets the demo without a second stack.
*   **Cons:** it needs code to create the database, a second database URL for the API and the seed, and a way to switch the UI between them.
*   **Reason for Rejection:** Rejected by author: `-p afr-demo` gives a separate store with no code.

### L. Mark seeded runs so they can be deleted later

*   **Pros:** would make "load alongside" (F) reversible.
*   **Cons:** it needs a schema change and a delete command, both outside #30.
*   **Reason for Rejection:** Rejected by author: too large for the problem; F stays rejected.

### M. Split the CI job so PR runs use a build cache

*   **Pros:** faster PR checks.
*   **Cons:** the cold build is the number the README reports, and a cache would hide a regression in it.
*   **Reason for Rejection:** Rejected by author: the job's purpose is the clean-clone path.

### N. Configurable host ports

*   **Pros:** readers with something on 8080 or 4318 could move the stack instead of stopping the other program, and could run two stacks at once.
*   **Cons:** it needs variables on every compose command. Inline variables (`AFR_UI_PORT=8081 docker compose ...`) don't work in PowerShell, so the refusal message would need shell-specific commands. The seed's success message would also need the port passed in.
*   **Reason for Rejection:** Rejected by author: the clashes exist without this change, and the separate-stack escape works by stopping the main stack first. Listed under Future Improvements.

### O. Make `load_seed` itself refuse a store that isn't empty

*   **Pros:** a future caller couldn't skip the check.
*   **Cons:** `afr seed` is its only caller outside tests, so the check would exist twice and have to stay the same in both places.
*   **Reason for Rejection:** Rejected by author: the docstring directs callers to `afr seed`.

--------------------------------------------------------------------------------

### Future Improvements

*   **Configurable host ports** (Alternative N), if readers ask for them.
*   **Recording which seed is loaded** (for example its `exported_at`), so `afr seed` can say "an older seed is loaded" instead of reporting it as loaded or refusing it.

--------------------------------------------------------------------------------

## Detailed Implementation Plan

Test tiers (defined in dev-flow's test-rigor skill): basic = examples, error cases and boundaries; standard = + property tests; high = + model-based and mutation tests; critical = + bounded model checking; proven = + formal proof.

Steps are in build order. Each step's tests are written first and shown failing. Tests that touch the store use the `make_database` and `clean_env` fixtures, with `AFR_HOME` set to a `tmp_path` folder.

1.  **The store rule in `demo.py`** (§1, "Where the code goes"): `seed_keys` and `seed_state`, and the reworded `load_seed` docstring.
    *Tests:*
    *   `seed_state` examples for each state, including the owner's case: every seed run plus other runs gives `loaded`. A store holding part of the seed gives `other`, and so does one holding only other runs.
    *   `seed_keys` errors: an empty seed, a duplicate key, a missing `source`, a missing `external_id`.
    *   A property over generated stores: each store is a random subset of a five-run seed's keys plus 0-3 unrelated runs, written with `record_run`, 50 examples with a fixed seed. `seed_state` is `loaded` exactly when every seed key is present, `empty` exactly when there are no runs, and `other` otherwise. It never changes a row's `updated_at`.

    — **standard:** a three-way rule over two counts, with an invariant that a property can state. The two behaviours that protect data are tested directly in step 2.

2.  **`afr seed PATH` in a new `cli/seed.py`** (§1, steps 1-5).
    *Tests (CliRunner):*
    *   Each outcome and its exit code. The success and "already loaded" lines appear word for word, including the counts' order.
    *   The refusal: it names N, gives both ways out from CUJ 3, and goes to stderr.
    *   A second run, against both a seed-only store and a store with the seed plus other runs, leaves every run's and span's `updated_at` unchanged.
    *   A `load_seed` patched to raise after its third run leaves none of the seed's runs and exits 1 with the malformed-entry message. The same patch raising `OperationalError` exits 2.
    *   Each file error in the §1 table gives its message, exit 1, and no seed text. The test checks for a string planted in the bad file.
    *   `K_SERVICE` set gives exit 2, and nothing is written.
    *   A database behind its migrations gives exit 2.
    *   The committed `demo/seed.json` loads, and `GET /v1/runs` then lists every run.

    — **standard:** the rule is step 1's; this step's risk is the transaction, which the rollback and no-write tests cover directly.

3.  **Compose** (§2): add the `seed` service; change `ui`'s `depends_on` to `api: condition: service_healthy`; add the seed command and profile to the header comment. `docker compose config` must resolve.
    — **basic:** configuration whose real test is running it, which step 4 does on every PR.

4.  **The quickstart job** (§3): `scripts/quickstart_check.sh` with `set -euo pipefail`, and a `quickstart` job in `.github/workflows/ci.yml` on `ubuntu-latest`. The job pins `actions/checkout@v5` by tag, like the rest of ci.yml, and inherits its `permissions: contents: read`.
    *Tests:*
    *   Shown failing once on purpose: on the branch, point the `seed` service's command at a missing file, confirm the job fails with the seed error in its log, then restore it.
    *   Locally, without `CI=true`, the script exits before running any compose command.
    *   Changing one character of a README command makes the README check fail.

    — **basic:** a script whose job is to run the README. The property that matters, failing when the quickstart breaks, is shown by breaking it once.

5.  **Docs** (§4).
    — **basic:** prose. The README's commands are checked by step 4's script.

6.  **Measure, record, and check Docker Desktop.** Push the branch and read the quickstart job's summary on the PR. Then:
    *   If the total is 300 s or less, write the README line from §3.
    *   If it is over 300 s, stop and bring it to the owner before writing anything.

    Run the two commands once on Docker Desktop for Windows, using a separate project (`-p afr-desktop-check`) so the owner's store is untouched, then remove it with `down -v` under the same project name. Record the result in the PR.
    — **basic:** a recorded number and one manual check.

After step 2 merges, close the review ledger's row on `load_seed` overwriting span attributes, as "not reachable from `afr seed`, which writes only into an empty store". Editing #30's done-when on GitHub to the narrowed scope is the owner's.

### Target Files to Create/Modify

| File | Change | Why |
|---|---|---|
| `src/flight_recorder/demo.py` | Modify | `seed_keys`, `seed_state`; `load_seed` docstring |
| `src/flight_recorder/cli/seed.py` | Create | the `afr seed` command |
| `src/flight_recorder/cli/__init__.py` | Modify | register `seed` |
| `tests/test_demo_seed.py` | Modify | `seed_keys` and `seed_state` examples and the property |
| `tests/test_seed_cli.py` | Create | CLI outcomes, messages, rollback, no-write, file errors |
| `compose.yaml` | Modify | `seed` service, `ui` waits for a healthy API, header comment |
| `scripts/quickstart_check.sh` | Create | runs the README's commands and checks the result |
| `.github/workflows/ci.yml` | Modify | the `quickstart` job |
| `README.md` | Modify | `## Quickstart` section with the measured times |
| `docs/cli.md` | Modify | `afr seed` |
| `docs/ui.md` | Modify | the seed step in "Run it" |
| `demo/README.md` | Modify | run count; loading locally |
| `docs/PLAN.md` | Modify | definition-of-done line |
| `docs/designs/replay-ui.md` | Modify | its non-goal points here |
| `docs/designs/quickstart.md` | Create | this design |

Not touched: `Dockerfile`, `.dockerignore`, `ui/`, `demo/seed.json`.

### Verification Plan

*   **Lint and types:** `uv run ruff check`, `uv run ruff format --check`, `uv run pyright` (as ci.yml).
*   **Unit and CLI tests:** `UV_NO_SYNC=1 uv run --no-sync pytest -m "not smoke and not timing"` with a scratch `AFR_HOME`.
*   **End to end:** the `quickstart` job green on the PR. Its summary shows every seed run served and the phase times.
*   **Manual:** one Docker Desktop for Windows run, recorded in the PR (step 6).

--------------------------------------------------------------------------------

*Drafted with EGM*
