# 7. Eval cases live in git as YAML

- **Status:** Accepted, with results still in files (see Consequences)
- **Decided:** 2026-11-04, in the [plan](../PLAN.md#key-decisions)

## Context

Eval cases and eval results change in different ways. A case is a claim about what the right answer is, and a wrong one quietly makes every later score wrong: in the error analysis, 9 of 50 "wrong" triager runs (18%) were wrong only because the truth was ([error-analysis.md](../evals/error-analysis.md)). Results pile up with every run and are only useful as history.

## Decision

Cases are YAML files in git, so a new or changed case is reviewed in a pull request like code. Results were meant to go in the database (`eval_results`). Until [#34](https://github.com/sonicjoy/agent-flight-recorder/issues/34) loads them, each suite's results are a file in git: `outputs.jsonl` holds the last run, `baseline.json` the accepted results. Cases drawn from Claude Code sessions go to the git-ignored `evals/cases/local/`.

## Alternatives

*Written down on 2026-12-03: the plan recorded the decision, not what was weighed against it, except where a source is linked.*

- **Cases as database rows.** Easy to write from a run, but a changed truth would skip review.
- **A suite in this repo for every agent.** Rejected for the triager: its golden suite lives in its own repo, next to the code it tests, so a prompt change and the outputs that measure it land in one PR ([triager-suite.md](../designs/triager-suite.md)).

## Consequences

- Earlier runs are commits: `git log` on an `outputs.jsonl` shows each run, and for the LLM judge those commits are also the evidence that the hand grades came before the judge's ([harness.md](../evals/harness.md#the-llm-judge-and-its-agreement)).
- There are no pass-rate trends across runs yet, and eval runs aren't linked to the recorded runs they produced ([#34](https://github.com/sonicjoy/agent-flight-recorder/issues/34)).
