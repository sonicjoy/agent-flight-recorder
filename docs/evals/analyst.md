# Evaluating the analyst (#23)

The analyst (`afr analyse`, [#22](https://github.com/sonicjoy/agent-flight-recorder/issues/22)) is the second agent afr's eval tools have measured, after the issue triager. The design, with the alternatives turned down, is [designs/analyst-eval.md](../designs/analyst-eval.md).

**In short:**
- **The groups match the hand labels almost exactly:** ARI 0.98 over 48 items. The one difference is the one the error analysis predicted: `wrong-duplication` splits into "linked a duplicate where there is none" (9) and "linked the wrong issue" (1).
- **No signature hides two causes** in this data: every signature's row holds one hand mode.
- **That agreement is partly built in.** The hand modes and the signatures name failures the same way, by field and direction, so the number mostly confirms that the signature code does what the labeller did by hand.
- **The model's part and the acceptance rate are pending** until the owner's first real `afr analyse` run (below).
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

## Names, causes and acceptance (pending)

Both come from the owner's real use, not from a fixture:

```powershell
uv run afr analyse --agent issue-triager --attr triager.grade=wrong --model openai:gpt-6-luna
uv run python scripts/analyst_eval.py accepted
```

`accepted` lists each logged group's signature, name and cause for grading, the share of groups kept, and how many written cases are still unedited, were edited or were deleted, printing the path of each missing one: a case is looked for where it was written, so a moved checkout or an unmerged branch also shows as deleted. A case counts as unedited when its file still has the hash logged when it was written, also after a checkout turns its line endings into CRLF. The owner's grades and the counts go here, with the log's date.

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
- **One model** for the names and causes, once the owner's run exists: `openai:gpt-6-luna`.
- **The suite is frozen:** rebuilding it needs the owner's store. Rebuild after relabelling or a change to `items.py`, and git shows what moved.
