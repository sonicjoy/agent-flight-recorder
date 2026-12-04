# Evaluating the analyst (#23)

The analyst (`afr analyse`, [#22](https://github.com/sonicjoy/agent-flight-recorder/issues/22)) is the second agent afr's eval tools have measured, after the issue triager. The design, with the alternatives turned down, is [designs/analyst-eval.md](../designs/analyst-eval.md).

**In short:**
- **The groups match the hand labels almost exactly:** ARI 0.98 over 48 items. The one difference is the one the error analysis predicted: `wrong-duplication` splits into "linked a duplicate where there is none" (9) and "linked the wrong issue" (1).
- **No signature hides two hand modes** in this data: every signature's row holds one. The real run below found one signature holding two kinds of mistake that the hand labels don't separate.
- **That agreement is partly built in.** The hand modes and the signatures name failures the same way, by field and direction, so the number mostly confirms that the signature code does what the labeller did by hand.
- **On the owner's first real run (4 Dec, 126 failed runs), the model's causes were right for all 10 groups,** checked against the runs in each group; three overstate in a word. Its names passed but mostly reword the signature.
- **All 18 cases it wrote were kept unedited, and all 10 groups were kept.** Both numbers say less than they seem: the two error groups wrote no cases, and a case's expected answer is the recorded truth, so "unedited" mostly confirms the labels (below).
- **For a second agent, the harness itself needed no change.**

## The suite

`evals/cases/analyst/` runs `flight_recorder.analyst.core:analyse` with no model, so its groups are plain code and stable. CI runs it on every PR (`afr eval run --suite analyst`, no API key needed), and a change to how the core groups items, picks representatives or cuts to the largest groups fails it.

- **`labelled`**: the items `afr analyse` builds for the 38 triager runs graded wrong that carry a hand label, 51 items in all. It is built by `scripts/analyst_eval.py build` from the store, read-only, and carries each item's hand mode under `hand`, which the harness ignores.
- **`labelled-cut`**: the same items with at most 3 groups, so the cut and the dropped counts are tested (the items have 7 signatures).

Each case's checks are what the core returned when it was built. A change to the signature function (`items.py`) isn't caught here, since the signatures are frozen into the case; its unit tests catch that. The 12 runs with a truth-quality label are left out, by the analyst's own selection, as `afr analyse` leaves them out.

## Agreement with the hand labels

`uv run python scripts/analyst_eval.py agreement`, on 28 November 2026:

```text
signature             extra-label  missed-label  missed-regression  wrong-duplication  wrong-label  wrong-milestone  unlabelled
duplicate_of:extra    -            -             -                  9                  -            -                1
duplicate_of:wrong    -            -             -                  1                  -            -                -
labels:extra          20           -             -                  -                  -            -                -
labels:missed         -            4             -                  -                  -            -                -
labels:wrong          -            -             -                  -                  8            -                -
milestone:wrong       -            -             -                  -                  -            5                1
regression_of:missed  -            -             1                  -                  -            -                1
ARI 0.98 over 48 matched items
items 51, matched 48, unlabelled 3, unmatched modes 0
```

**Predicted before it ran** (design §3): the three `-label` modes on `labels:extra`, `labels:missed` and `labels:wrong`, and `wrong-duplication` mostly on `duplicate_of:extra`, since 9 of its 10 runs link a duplicate where there is none. Every cell is where the prediction put it.

- **Read the rows, not the score.** A row spread over several hand modes would be a signature merging causes, the risk the analyst design asked #23 to check. None is. A column spread over several rows is a hand mode the signatures split, which costs ARI but is harmless, because the model names each group. `wrong-duplication` is the only one.
- **Three items have no hand mode.** They are fields the triager got wrong that the labeller didn't name: one duplicate link, one milestone and one missed regression. The error analysis labelled one failure per independent cause, and a milestone that followed a wrong label wasn't always named.
- **One hand label is left out with its run:** the error analysis has 49 labels on agent failures and 21 `extra-label`; here 48 and 20. One of the 12 runs with a truth-quality label also has an `extra-label`, and selection leaves out the whole run.

## Names, causes and acceptance

Both come from the owner's real use, not from a fixture:

```powershell
uv run afr analyse --agent issue-triager --attr triager.grade=wrong --model openai:gpt-6-luna
uv run python scripts/analyst_eval.py accepted
```

`accepted` lists each logged group's signature, name and cause for grading, the share of groups kept, and how many written cases are still unedited, were edited or were deleted, printing the path of each missing one: a case is looked for where it was written, so a moved checkout or an unmerged branch also shows as deleted. A case counts as unedited when its file still has the hash logged when it was written, also after a checkout turns its line endings into CRLF.

### The first run: 4 December 2026

One run of the command above on the owner's store (log `20261204T130307Z.json`, git-ignored). It selected 126 failed runs: 117 graded wrong and 9 error runs, with 3 more runs left out for a truth marked bad. One run recorded no difference, and the 169 items fell into 12 groups: the 10 largest were shown and named, and 2 groups of one item each were not shown. These counts were recomputed afterwards with no model, from the same store; the 10 groups match the log's. Before grading, each cause was checked against the decided and expected values of every run in its group, and each error group's cause against a stored error. The owner graded each name and cause from that evidence.

| Group (items) | Name | Cause (shortened) | Grade (name / cause) | Evidence |
|---|---|---|---|---|
| `labels:extra` (57) | extra-label | Added labels beyond the single expected label, introducing irrelevant categories | pass / pass | True of all 57. "Irrelevant" overstates it: in 17 the extra label is `stretch`, a priority call; the rest add a neighbouring component |
| `duplicate_of:extra` (35) | spurious-duplicate-links | Marked items as duplicates though none had a valid match | pass / pass | All 35 link a duplicate where none was expected |
| `labels:wrong` (22) | wrong-label-substitution | Plausible but wrong labels, repeatedly missing the expected `demo-agent` and `stretch` labels, "in favor of unrelated categories" | pass / pass | 15 of 22 runs miss `stretch` (10) or `demo-agent` (6), one of them both; `recorder` and `infra` 3 each. "Unrelated categories" overstates it: the label chosen was usually a neighbouring one |
| `milestone:wrong` (19) | milestone-misclassification | The wrong roadmap stage, usually a later milestone than expected | pass / pass | Later in 14 of 19 |
| `labels:missed` (17) | missed-secondary-label | Gave the primary label but missed the additional one | pass / pass | All 17 give one label and miss a second; "primary" is a guess |
| Google API error (5) | provider-unavailable | A transient 503 during high demand | pass / pass | The stored error is a 503, "high demand" |
| `duplicate_of:missed` (4) | missed-duplicate-detection | No duplicate where one was expected | pass / pass | All 4 |
| Anthropic API error (3) | insufficient-api-credits | Requests rejected for a low credit balance | pass / pass | The stored error says so |
| `regression_of:missed` (3) | missed-regression-detection | No regression link where one was expected | pass / pass | All 3 |
| `milestone:extra` (2) | extra-milestones | A milestone where none was expected | pass / pass | Both |

**Names 10 of 10, causes 10 of 10.** The `labels:wrong` cause was first graded fail on a count taken from only the commonest value pairs; the full count above supports it, and the owner regraded it pass. The owner kept all 10 groups shown. The run wrote 18 cases to `evals/cases/drafts/`, and all 18 were still unedited when `accepted` ran after the owner's review: unedited share 100%, with 0 edited and 0 deleted.

What these numbers do and don't show:

- **The names add little.** Each one rewords its signature (`labels:extra` becomes `extra-label`). The model's value is in the causes, and the useful ones claim a pattern the signature doesn't: a later milestone in 14 of 19, `stretch` or `demo-agent` missed in 15 of 22. Those are also the claims that need checking against the runs, and three of ten overstate in a word (`irrelevant`, `unrelated`, `primary`).
- **Ten kept groups wrote cases for eight.** The six representatives of the two error groups were all skipped as having "nothing to check": a provider outage or an empty credit balance isn't a decision a case can expect. Keeping those groups only records that the owner saw them.
- **"Unedited" is a weak signal for this agent.** A drafted case expects the run's recorded truth, so leaving it unedited mostly confirms that the labels were right. It doesn't show that each case is worth keeping. In `labels:extra`, the 17 runs that added `stretch` test a priority call, not a mistake about what the issue covers.
- **`labels:extra` holds two kinds of mistake that the hand labels don't separate.** Adding `stretch` and adding a neighbouring component are both `extra-label` by hand, so the agreement table above can't see the split. Grouping by meaning within a signature stays out of scope; this is the first evidence for it.
- **The cases aren't committed here.** They are the triager's cases, in the triager's format. Moving the ones worth keeping into its golden suite is a change to that repo.

## What had to change for a second agent

- **Nothing in the harness.** The agent contract (`@agent`, a dict in and out), the case format, the checks, the baseline and the outputs file served the analyst as they serve the triager. The analyst was designed for it ([analyst.md](../designs/analyst.md), CUJ 2).
- **One reused helper took a parameter.** The judge suite's guard and writer (`check_target`, `write_suite`) now take the agent they serve, so the analyst suite is written with the same protection: a folder holding another agent's suite is refused.
- **CI runs one suite instead of only grading it.** [harness.md](harness.md) explains why CI only grades: a `suite.yaml` from someone else could load any installed module. The analyst suite and its agent are this repo's own code, which CI already runs, and it calls no model.
- **Two harness limits shaped the checks.** A field path can't index a list, so the whole `groups` field is one `equals` check rather than one per group. Lists of plain values compare as multisets, so a change to the order of members or representatives alone passes, while a change to group order fails.
- **The label store answers by key.** It returns each mode's words sorted (`label-missed` for `missed-label`), so matching hand modes to items goes by key, never by spelling.

## Limits

- **Circular in part:** both partitions start from the same field, and the hand modes were named by direction too.
- **Small:** 48 matched items, and some hand modes have one item (`missed-regression`), so one item moves the score; read the table.
- **One labeller and one labelling pass**, from the error analysis.
- **One model, one run, one grader** for the names and causes: `openai:gpt-6-luna`, on 4 December, graded by the owner. Ten causes can't support a rate; read the table.
- **The suite is frozen:** rebuilding it needs the owner's store. Rebuild after relabelling or a change to `items.py`, and git shows what moved.
