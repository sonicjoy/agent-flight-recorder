# 6. Build the eval harness before using a library

- **Status:** Accepted
- **Decided:** 2026-11-04, in the [plan](../PLAN.md#key-decisions); designed on 2026-11-17 ([eval-harness.md](../designs/eval-harness.md))

## Context

The project needs evals for any agent: golden cases, an LLM judge, a red-team set. Libraries such as promptfoo and DeepEval do this already. Using one first would make the eval design theirs, and every rule in it something to look up rather than explain.

## Decision

Write `afr eval` from scratch ([harness.md](../evals/harness.md)): it runs an agent against YAML cases, saves what it answered, grades each answer with simple checks, and compares the result with a committed baseline instead of a fixed pass bar. A library comparison comes after ([#20](https://github.com/sonicjoy/agent-flight-recorder/issues/20)).

## Alternatives

From the [design](../designs/eval-harness.md#alternatives-considered):

- **A fixed pass bar (95% of cases).** Suites built partly from wrong runs fail it from the first run; the triager was right on 81 of 200 corpus runs. A bar that is red from day one carries no signal. A baseline answers the question an eval is for: did this change make things better or worse?
- **Live agent runs in this repo's CI.** Needs a model key in CI. CI grades saved outputs instead.
- **The full spec in one issue** (command agents, tool checks, judge, database results). Split into later issues.
- **Start with promptfoo or DeepEval** (the plan's alternative). Deferred to [#20](https://github.com/sonicjoy/agent-flight-recorder/issues/20), now a stretch task.

## Consequences

- The harness was checked against the triager's own grader before it was trusted: 200 of 200 runs agreed on every field, and when the harness was broken on purpose, 164 and 325 fields disagreed, so the check can fail ([harness.md](../evals/harness.md)).
- The same harness evaluated a second, different agent, the analyst, with no change to the harness itself ([analyst.md](../evals/analyst.md#what-had-to-change-for-a-second-agent)).
- The library comparison ([#20](https://github.com/sonicjoy/agent-flight-recorder/issues/20)) hasn't been done, so "own harness first" hasn't yet been weighed against what a library would have saved.
