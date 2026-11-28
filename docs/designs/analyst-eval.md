# Analyst evaluation: groups against the hand labels (#23)

*   **Author:** Joe Luo
*   **Status:** Approved
*   **Date:** 2026-11-28

--------------------------------------------------------------------------------

## Overview

`afr analyse` ([#22](https://github.com/sonicjoy/agent-flight-recorder/issues/22), [design](analyst.md)) groups an agent's failed runs by signature, asks a cheap model to name each group, and writes eval cases for the groups the owner keeps. #23 evaluates it with the harness the triager uses ([#15](https://github.com/sonicjoy/agent-flight-recorder/issues/15), [harness](../evals/harness.md)), making it the second agent afr's eval tools have measured:

*   a committed suite that CI runs, so a change to the core's grouping fails a check;
*   how far the signature groups agree with the hand labels from the [error analysis](../evals/error-analysis.md);
*   the owner's grades of the names and causes, and the share of drafted cases kept unedited, both from the owner's real `afr analyse` runs.

The results, and whatever had to change to evaluate a second agent, go in `docs/evals/analyst.md`.

**Terms.** *The store*: the recorder's database of runs. *The triager*: afr's first agent, which labels this repo's GitHub issues; its fields are `labels`, `milestone`, `duplicate_of` and `regression_of`. *The core*: `analyst/core.py:analyse`, the function the harness calls ([analyst.md §3](analyst.md#3-the-core-corepy)). *An item*: one wrong field of one run (`<run>#labels`), with its signature (`labels:extra`). *A hand mode*: a failure mode the owner typed on a run with `afr label` (`extra-label`); a run can have several.

## The Problem

Nothing shows that the analyst's groups match how a person groups the same failures, or that its cases are worth keeping. The plan says the analyst "is evaluated with the same tools" as the triager ([PLAN.md](../PLAN.md)); so far the tools have evaluated one agent.

Three things make a plain score misleading:

*   **Grouping is done by code, not the model.** With no model the core gives the same groups every time, so checking them is a regression test of the core, not a measure of quality.
*   **The hand labels were named like the signatures.** Hand modes are `extra-` / `missed-` / `wrong-` plus a field; signatures are a field plus `extra` / `missed` / `wrong`. High agreement is expected partly for that reason ([analyst.md, Risks](analyst.md#risks--mitigations)).
*   **The model's part is small:** at most 10 names, causes and representative choices per analysis.

## Goals

*   A committed suite `evals/cases/analyst/` whose cases are built from the triager runs that are graded wrong and carry a hand mode; CI runs it with no model and fails when the core's grouping changes.
*   A table of signature against hand mode for every item of that case, with one adjusted Rand index (ARI) and the item count, recomputable from the case file alone.
*   The owner's pass/fail grade and reason for each group's name and cause, from the groups of the owner's real `afr analyse` runs.
*   The **unedited share**: of the cases those runs wrote, how many still match the drafted case, with the edited and deleted counts and the share of groups the owner kept.
*   `docs/evals/analyst.md`: results, limits, and what had to change for a second agent ("nothing" counts).

## Non-Goals

*   A judge rubric for names and causes (see Alternatives).
*   Recording the analyst's own runs ([#28](https://github.com/sonicjoy/agent-flight-recorder/issues/28), after launch).
*   Changing the signature function or grouping by meaning within a signature; if the table shows one signature holding several hand modes, that becomes an issue.
*   Analyst labels in the store.
*   Any model call in CI.

## Critical User Journeys (CUJs)

### CUJ 1: The grouping stays as built

*   **Given**: the committed `analyst` suite and its baseline.
*   **When**: CI runs `afr eval run --suite analyst` (no model, no API key).
*   **Then**: a change to `core.py` that changes which items share a group, which representatives a group gets, the cut to `max_groups` or the dropped counts fails the run. `checks.same` compares lists of plain values as multisets and lists of dicts in order, so a change only to the order of members or representatives passes, while a change to group order (size descending, then signature) fails. The committed groups all differ in size, so the signature tie-break is tested by `tests/test_analyst_core.py`, not by the suite. A change to the signature function (`items.py`) is caught by `tests/test_analyst_items.py`, not by the suite: the signatures are frozen into the case when it is built.

### CUJ 2: Agreement with the hand labels

*   **Given**: the committed `labelled` case.
*   **When**: the owner runs `scripts/analyst_eval.py agreement`.
*   **Then**: it prints the table, the ARI and the counts (§3), reading only the case file.

### CUJ 3: Names, causes and kept cases from real use

*   **Given**: one or more logs in `evals/analyst-log/` from the owner's `afr analyse --agent issue-triager --attr triager.grade=wrong --model openai:gpt-6-luna` runs (#22's open step 6), with the owner's choices of groups and any edits or deletions of the written cases.
*   **When**: the owner runs `scripts/analyst_eval.py accepted`, and grades each logged group's name and cause.
*   **Then**: it prints the groups (signature, name, cause, kept) and, per log and in total, the cases unedited, edited and deleted; the owner's grades and these counts go into the results doc.

## Technical Plan (Architecture)

```text
store (read-only) --scripts/analyst_eval.py build--> evals/cases/analyst/labelled.yaml, labelled-cut.yaml
                                                     (input: items + params; labelled also holds hand)
CI: afr eval run --suite analyst     -> outputs.jsonl, compared with baseline.json
scripts/analyst_eval.py agreement    <- labelled.yaml only        -> table, ARI, counts
scripts/analyst_eval.py accepted     <- evals/analyst-log/*.json  -> groups, unedited share
```

Two rules are worth unit tests and live in `src/flight_recorder/evals/analyst_eval.py`: matching hand modes to items, and the ARI. The rest is printing and file reading in `scripts/analyst_eval.py`, as `scripts/eval_agreement.py` is for #15. The module sits in `evals/` beside `judge_suite.py`, so the shipped `analyst/` package holds no code that evaluates it.

### 1. The suite

`evals/cases/analyst/suite.yaml` names `agent: flight_recorder.analyst.core:analyse` and `model: none`. It has two cases with the same items:

*   **`labelled`**, with `params` as `afr analyse` uses them (`max_groups` 10, `max_shown` 5 from `cli/analyse.py`);
*   **`labelled-cut`**, with `max_groups: 3`, so the cut and the dropped counts are exercised (the labelled items have about 7 signatures, fewer than 10).

Each case is built by `build` (step 4):

*   **`input`**: a core input as [analyst.md §3](analyst.md#3-the-core-corepy) defines it: `version` is `core.VERSION`, `params.model` is null. `build` opens the store with `open_store(readonly=True)` and calls `select_failed(session, "issue-triager", {"triager.grade": ("wrong",)}, now)`. It keeps the runs that have at least one hand mode (§2), then calls `items_for` on them. Selection already leaves out runs whose recorded truth was wrong (the error analysis's truth-quality modes). It also includes the agent's error runs; one with a hand mode gives an `#error` item, which is always unlabelled.
*   **`checks`**: `build` calls `core.analyse(input)` in-process and writes its `groups`, `dropped_groups` and `dropped_items` as `equals` values, after the redaction and `strip_fingerprints` that `run._line` applies to outputs, so expected and actual are formed alike. With no model every field of a group is computed by code (name = signature, cause null, representatives the newest shown members), so the values are stable. The cases are not marked `unreviewed`.
*   **Fingerprints**: `build` redacts the field part of every item's id, and every unmatched mode, before matching and before the core runs: an id holds a recorded field name and a mode is stored as typed, so neither has been through the redactor (added in review). Signatures and texts are left as `items_for` made them: whole-text redaction of a signature would read `token:extra` as a secret. The case is written as `cases.kept(case)`, which strips every placeholder's key-dependent fingerprint and marks `placeholders: true`, the convention for committed cases.
*   **`hand`**, a key the harness ignores: for each matched item its hand mode, and the hand modes with no item:

```yaml
hand:
  items:
    0a1b2c3d-0000-0000-0000-000000000000#labels: extra-label
    0a1b2c3d-0000-0000-0000-000000000000#milestone: wrong-milestone
  unmatched:
  - {run: 4e5f6a7b-0000-0000-0000-000000000000, mode: missed-label}
```

The files are written with `judge_suite.check_target` and `write_suite`, which take `agent: str = AGENT` (keyword, defaulting to the judge's). `check_target` refuses a folder whose `suite.yaml` names another agent, or that holds `*.yaml` files without a `suite.yaml`. `write_suite` writes each file atomically, deletes any other `*.yaml` in the folder, and leaves `outputs.jsonl` and `baseline.json` alone.

CI's step `Eval harness (no agent calls)` becomes `Eval harness`, with a two-line `run:` adding `uv run afr eval run --suite analyst`. It creates a redaction key under the runner's `AFR_HOME` (`key_from`) and calls no model. That breaks harness.md's rule that CI only grades (stated at its lines 26 and 117). The rule exists because a `suite.yaml` from someone else could load any installed module; here the suite and the agent are both this repo's own code, which CI already runs. harness.md says so in both places.

### 2. Matching hand modes to items (`match_hand`)

A hand mode is a mode on a run-level human label. The store returns *mode keys*, not spellings: `modes_of(session, run_id)` gives each mode's words sorted and joined with `-`, so `missed-label` comes back as `label-missed`. `build` therefore keys the table by mode key, computing `mode_key(session, spelling)` for each spelling below, as `has_truth_problem` does. `build` reads `Label.mode_key` and `Label.failure_mode` for human labels with no `span_id`, keeping the earliest spelling per key, and passes `modes_by_run: dict[run id, dict[key, spelling]]`. `match_hand` is a pure function over keys; `hand` records the table's spelling, or the stored spelling for a mode not in the table. Span-level labels are not read. Each mode names a field:

| Mode | Field |
|---|---|
| `extra-label`, `wrong-label`, `missed-label` | `labels` |
| `wrong-duplication` | `duplicate_of` |
| `missed-regression` | `regression_of` |
| `wrong-milestone` | `milestone` |

The item `<run>#<field>` gets the modes of its run that name its field. Two modes on one field join, sorted, with `+` (`extra-label+missed-label`) and count as one hand class. A mode not in the table, or whose field has no item in that run, goes to `unmatched`. An item with no matching mode is in no `hand.items` entry and is counted as *unlabelled*. `build` prints four counts: runs, matched items, unlabelled items, unmatched modes.

### 3. Agreement (`agreement`)

Reads `labelled.yaml` only (under `--root`, default `evals/cases`): each item's signature from `input.items`, its hand class from `hand.items`.

*   **The table**: one row per signature, sorted; one column per hand class, sorted, then *unlabelled*; each cell the number of items, `-` for 0. A signature whose row spreads over several hand classes is a signature that may hide several causes, the risk analyst.md asks #23 to measure.
*   **ARI** over the matched items, signature against hand class, with N, printed to two decimals. It is the standard pair-counting formula (index minus expected index, over max index minus expected index). It is descriptive: N is about 40 items, and both partitions start from the same field. Fewer than 2 matched items, or a zero denominator (both partitions one group, or both all singletons), print `n/a`.
*   The counts from §2.

The error analysis predicts most of the table: the three `-label` modes should fall on `labels:extra`, `labels:missed` and `labels:wrong`, and `wrong-duplication` mostly on `duplicate_of:extra` ("a duplicate link where there is none", 9 of 10). The results doc states the prediction next to the table, so a reader sees which cells were surprises.

### 4. Real use (`accepted`)

Reads each `*.json` in `write.LOG_DIR` as #22 writes it, with no change to `write.py`. A log whose `version` isn't `"1"`, or that lacks `groups` or `written`, is damaged.

*   **Groups**: for each log, one line per group: signature, `kept`, name, cause, error; then the share of groups kept. The owner grades from this listing.
*   **Cases**: each logged path is absolute (`case_path` resolves the root) and is compared with the file now in the working tree. The log holds only `path` and `sha256`, and `write_case` writes LF line endings, so a case is *unedited* when the sha256 of the file's bytes, or of those bytes with CRLF turned into LF, matches; *edited* otherwise; *deleted* when the file is gone. The unedited share is unedited / (unedited + edited + deleted), per log and in total.

The owner's grades are quoted in the results doc with the log's date, since the logs are git-ignored.

### 5. Results doc

`docs/evals/analyst.md`: the agreement output with the predicted table; the owner's grades; the unedited share and group-kept share (pending until the owner's runs exist); limits (circularity, N, one model, one grader); what had to change for a second agent. `docs/evals/harness.md` links to it and notes the CI exception.

### Exit codes (`scripts/analyst_eval.py`)

The script is a `typer.Typer()` app with the commands `build`, `agreement` and `accepted`, `build` and `agreement` take `--root` (default `DEFAULT_ROOT`, `evals/cases`); `accepted` reads `write.LOG_DIR` and the logged absolute paths, so it takes none. `open_store`'s `typer.Exit(code=2)` becomes the exit status. `0`: the report was printed. `2`: an input can't be read (the store unreachable or behind, `RedactionKeyError` from `default_redactor`, a missing or damaged case or log), `check_target` or `write_suite` raised `CaseError`, or `build` found no runs to write. Output is plain padded text, never cut to the terminal's width, with `-` for an empty cell; tests assert on cell values and counts, not widths. `accepted` with no logs prints a hint and exits 0.

## Risks & Mitigations

| Risk | Mitigation |
|---|---|
| Store-derived text is committed to a public repo | The items are the triager's decisions and truth about this repo's own public issues and synthetic cases, already quoted in the error analysis; they are redacted when built and reviewed in the PR like any case |
| A redaction fingerprint, which depends on the owner's key, is committed | `build` writes `cases.kept(case)`; a test over the committed case checks that no placeholder keeps a fingerprint |
| Only the owner's store can rebuild the case | The case is committed and is the input of record; rebuilding is needed only when the labels or `items.py` change, and git shows the difference |
| Agreement is high because both were named alike | The table and the stated prediction, not the ARI, are the headline; the results doc says the field half of agreement is built in |
| N is small (about 40 items) | Report N and the counts; ARI is descriptive, with no interval claimed |
| CI now runs an agent | Only this repo's own deterministic core, with no model and no API key; harness.md records the exception |

## Alternatives Considered

*   **A judge rubric for names and causes (#17's machinery).** One analysis gives at most 10 names: too few to measure a judge's agreement (33 items gave kappa ±0.3 in #17), and fewer than the owner can grade directly. Rejected by author: the owner grades them; a judge returns if the output grows.
*   **A separate `analyst-names` suite with a model.** It would make a second paid run on a subset, to produce names the owner already sees in the real runs' logs. Rejected by author: grade the logged groups.
*   **Grade only in CI, with a pytest that re-runs the core, or an adapter exposing the partition.** Both add code to get what `afr eval run` already does for free with no model. Rejected by author.
*   **Cause-level ARI, purity, homogeneity and completeness.** The cause is a function of the mode, and the other measures can be read off the table, which is grouped by field. Rejected by author: one ARI beside the table.
*   **A seeded fixture store as the case input** (the issue's wording). The core takes items, not a store ([analyst.md CUJ 2](analyst.md#cuj-2-23-grades-the-analyst)). Rejected by author.

--------------------------------------------------------------------------------

## Detailed Implementation Plan

Test tiers (dev-flow's test-rigor skill): basic = examples, error cases and boundaries; standard = basic plus property tests. Each step ends with its tier, why, and its tests. Property tests are seeded random loops in plain pytest, as `tests/test_analyst_items.py` does; no new dependency.

1.  **`match_hand(items, modes_by_run, table)`** in `src/flight_recorder/evals/analyst_eval.py`: pure, over mode keys; returns `(hand_items: dict[item id, str], unmatched: list[{run, mode}] sorted by run then mode, unlabelled: list[item id] sorted)`, so a rebuild writes the same YAML. The spelling-to-field table is a constant there; `build` turns it into a key-to-(spelling, field) table. — Tier: standard. Why: a bug here changes the table with no visible error. Tests: examples for each table row, a join, an unknown mode, a mode whose field has no item; property: every mode ends up exactly once (on an item of its field or in `unmatched`) and no item gets a mode naming another field.
2.  **`adjusted_rand(a, b)`** in the same module, over two dicts item id → class with the same keys (a `ValueError` otherwise); `None` when N < 2 or the denominator is 0. — Tier: basic. Why: a known formula. Tests: a hand-computed example, the same value after renaming classes, 1.0 for identical non-trivial partitions, `None` for one group each, all singletons each, and N < 2.
3.  **`check_target` and `write_suite` take `agent: str = AGENT`** in `src/flight_recorder/evals/judge_suite.py`; existing callers (`cli/eval.py`, `tests/evals/test_judge.py`) are unchanged. Messages become "not a suite for <agent>"; the docstring says the judge suite never gates. — Tier: basic. Why: a parameter added to tested code. Tests: the existing judge-suite tests, plus refusing and writing for another agent.
4.  **`build`** in `scripts/analyst_eval.py`: opens the store read-only, selects runs and builds items as §1 says, matches hand modes, calls `core.analyse` for the check values, writes `suite.yaml`, `labelled.yaml` (with `hand`) and `labelled-cut.yaml` (without) as `kept` cases, and prints the four counts (§2). — Tier: basic. Why: it calls only code tested in steps 1-3 and #22. Tests: the pattern of `tests/test_analyse_cli.py` (a `store` fixture from `make_database()` and `upgrade(url)`, rows committed through its own `Session`, then `AFR_DATABASE_URL`, `AFR_HOME=tmp_path` and `chdir(tmp_path)`), the app loaded with `importlib.util.spec_from_file_location` and driven with `typer.testing.CliRunner`; a store with labelled and unlabelled runs, a mode spelled differently from its key, an error run, and an item text holding a fingerprinted placeholder.
5.  **`agreement` and `accepted`** with the §3-§4 output and the exit codes. — Tier: basic. Why: printing over steps 1-2. Tests: the table and ARI for a small case; `accepted` with unedited, CRLF-only, edited and deleted cases and a log of another version; one test per exit code.
6.  **Build and baseline the suite** from the real store: run `build`, then `afr eval run --suite analyst --accept`; change the CI step as §1 says; run `agreement` and save its output for `docs/evals/analyst.md`. Add a test over the committed cases (as `tests/evals/test_comment_judge_suite.py` does): no placeholder keeps a fingerprint, and each case's `equals` values equal `analyse(input)`. — Tier: basic for the test. Why: it guards the committed data. The rest runs code but adds none; its evidence is the committed suite and the saved output.
7.  **Docs**: `docs/evals/analyst.md`, with the grades and unedited share marked pending; `docs/evals/harness.md` at lines 26 and 117 (the CI exception), line 113 (the renamed CI step) and a link; update issue #23's text to match this design (remove the dependency on #28), once the owner approves. — No tier: docs.
8.  **Real use** (after the owner's `afr analyse` runs; doesn't block step 7): run `accepted`, and record the owner's grades and the counts in `docs/evals/analyst.md`. — No tier.

| File | Change | Why |
|---|---|---|
| `src/flight_recorder/evals/analyst_eval.py` | Create | `match_hand`, `adjusted_rand` (steps 1-2) |
| `src/flight_recorder/evals/judge_suite.py` | Modify | `agent` parameter and messages (step 3) |
| `scripts/analyst_eval.py` | Create | `build`, `agreement`, `accepted` (steps 4-5) |
| `tests/evals/test_analyst_eval.py` | Create | steps 1-2 |
| `tests/test_analyst_eval_script.py` | Create | steps 4-5 |
| `tests/evals/test_judge_suite.py` | Modify | step 3 |
| `tests/evals/test_analyst_suite.py` | Create | the committed cases (step 6) |
| `evals/cases/analyst/suite.yaml`, `labelled.yaml`, `labelled-cut.yaml`, `outputs.jsonl`, `baseline.json` | Create | the suite (step 6) |
| `.github/workflows/ci.yml` | Modify | run the suite (step 6) |
| `docs/evals/analyst.md` | Create | results (steps 7-8) |
| `docs/evals/harness.md` | Modify | link; CI exception (step 7) |
