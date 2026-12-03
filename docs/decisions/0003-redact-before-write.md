# 3. Redact before write

- **Status:** Accepted
- **Decided:** 2026-11-04, in the [plan](../PLAN.md#key-decisions)

## Context

Agent runs carry whatever the agent saw: prompts, tool output, file contents, keys pasted into a terminal, email addresses. A recorder that stores them raw turns every backup, replay page and eval case into a copy of those secrets.

## Decision

Raw values are never stored. Every free-text field a source sends, not just inputs and outputs, is scanned and each secret or personal detail is replaced with `[REDACTED:<pattern>:<fingerprint>]` before the write ([redaction.md](../redaction.md)).

- **Twice.** The Claude Code hook redacts before anything leaves the machine or is spooled to disk ([`hook/client.py`](../../src/flight_recorder/hook/client.py)); the server redacts again before storing ([`store/write.py`](../../src/flight_recorder/store/write.py)), so an exporter that skipped the first pass is still covered.
- **Fingerprints, not values.** The fingerprint is 8 hex characters of an HMAC-SHA256 under a per-installation key. The same value gets the same placeholder throughout a database, so a replay shows a key moving from one step to another, but the value can't be recovered and, without the key, a guess can't be checked.
- **Counts only.** `runs.redactions` and `spans.redactions` record how many values each pattern replaced.

## Alternatives

*Written down on 2026-12-03: the plan recorded the decision, not what was weighed against it, except where a source is linked.*

- **Redact only `input` and `output`.** Prompts also arrive as attributes (`gen_ai.input.messages`), so redacting only the mapped columns would leak them ([schema.md](../schema.md#design-decisions)).
- **Store raw values and redact on read.** Every backup and every future reader would hold the secrets.

## Consequences

- A secret the patterns don't recognise is stored. The patterns are a list, not a guarantee.
- The key never goes in the database; with a dump and the key, someone could test guesses against fingerprints. Changing the key changes placeholders from then on.
- The same rule applies elsewhere: eval outputs pass through the redactor before they are saved, and the public demo seed is checked for leaks before it is written ([ADR 10](0010-public-demo-is-a-file.md)).
