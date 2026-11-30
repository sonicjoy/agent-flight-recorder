"""Evaluating the analyst against the hand labels (#23, docs/designs/analyst-eval.md).

Two rules worth their own tests: which hand mode each item gets (`match_hand`), and the
adjusted Rand index between two partitions (`adjusted_rand`). The script
`scripts/analyst_eval.py` does the reading, writing and printing around them.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from math import comb
from typing import Any

# Each failure mode of the error analysis's taxonomy, and the field it names
# (docs/evals/error-analysis.md). Truth-quality modes aren't here: selection drops their runs.
MODES: dict[str, str] = {
    "extra-label": "labels",
    "wrong-label": "labels",
    "missed-label": "labels",
    "wrong-duplication": "duplicate_of",
    "missed-regression": "regression_of",
    "wrong-milestone": "milestone",
}


def match_hand(
    items: Iterable[str],
    modes_by_run: Mapping[str, Mapping[str, str]],
    table: Mapping[str, tuple[str, str]],
) -> tuple[dict[str, str], list[dict[str, Any]], list[str]]:
    """Give each item `<run>#<field>` the hand modes of its run that name its field.

    `modes_by_run` is run id -> mode key -> stored spelling; `table` is mode key ->
    (spelling, field). Matching is by key, so a respelling still matches. Two modes on one
    field join, sorted, with `+`. Returns `(hand, unmatched, unlabelled)`: item id -> hand
    class, by item id; the modes no item took, as `{run, mode}` sorted by run then mode (the table's
    spelling, else the stored one); and the item ids with no mode, sorted."""
    ids = set(items)
    fields_of: dict[str, set[str]] = {}
    for item in ids:
        run, field = item.split("#", 1)
        fields_of.setdefault(run, set()).add(field)
    taken: dict[str, list[str]] = {}
    unmatched: list[dict[str, Any]] = []
    for run, modes in modes_by_run.items():
        for key, stored in modes.items():
            spelling, field = table.get(key, (stored, None))
            if field is not None and field in fields_of.get(run, set()):
                taken.setdefault(f"{run}#{field}", []).append(spelling)
            else:
                unmatched.append({"run": run, "mode": spelling})
    hand = {item: "+".join(sorted(taken[item])) for item in sorted(taken)}
    unmatched.sort(key=lambda u: (u["run"], u["mode"]))
    return hand, unmatched, sorted(ids - hand.keys())


def adjusted_rand(a: Mapping[str, str], b: Mapping[str, str]) -> float | None:
    """The adjusted Rand index of two partitions of the same items, each item id -> class:
    (index - expected) / (max - expected), counting pairs. None when there are fewer than
    two items or the denominator is 0 (both one group, or both all singletons), since any
    number there would overstate agreement. Raises ValueError for different items."""
    if a.keys() != b.keys():
        raise ValueError("adjusted_rand needs two partitions of the same items")
    n = len(a)
    if n < 2:
        return None
    both = Counter((a[i], b[i]) for i in a)
    index = sum(comb(c, 2) for c in both.values())
    in_a = sum(comb(c, 2) for c in Counter(a.values()).values())
    in_b = sum(comb(c, 2) for c in Counter(b.values()).values())
    expected = in_a * in_b / comb(n, 2)
    top = (in_a + in_b) / 2
    if top == expected:
        return None
    return (index - expected) / (top - expected)
