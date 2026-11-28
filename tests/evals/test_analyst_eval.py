"""Matching hand modes to items, and the ARI (#23, docs/designs/analyst-eval.md §2-§3)."""

from __future__ import annotations

import random
from collections.abc import Sequence
from itertools import combinations

import pytest

from flight_recorder.evals.analyst_eval import MODES, adjusted_rand, match_hand

# keys as the store makes them: the mode's words sorted and joined with "-"
TABLE = {"-".join(sorted(s.split("-"))): (s, f) for s, f in MODES.items()}


def key(spelling: str) -> str:
    return "-".join(sorted(spelling.split("-")))


def modes(*spellings: str) -> dict[str, str]:
    return {key(s): s for s in spellings}


def test_the_table_names_the_field_of_every_mode_in_the_error_analysis() -> None:
    assert MODES == {
        "extra-label": "labels", "wrong-label": "labels", "missed-label": "labels",
        "wrong-duplication": "duplicate_of", "missed-regression": "regression_of",
        "wrong-milestone": "milestone",
    }  # fmt: skip


def test_an_item_gets_its_runs_mode_for_its_field_in_the_tables_spelling() -> None:
    hand, unmatched, unlabelled = match_hand(
        ["r1#labels", "r1#milestone"],
        {"r1": {"label-missed": "Missed-Label", "milestone-wrong": "wrong-milestone"}},
        TABLE,
    )

    assert hand == {"r1#labels": "missed-label", "r1#milestone": "wrong-milestone"}
    assert unmatched == [] and unlabelled == []


def test_two_modes_on_one_field_join_sorted() -> None:
    hand, _, _ = match_hand(["r1#labels"], {"r1": modes("wrong-label", "extra-label")}, TABLE)

    assert hand == {"r1#labels": "extra-label+wrong-label"}


def test_an_unknown_mode_is_unmatched_with_its_stored_spelling() -> None:
    hand, unmatched, unlabelled = match_hand(
        ["r1#labels"], {"r1": {"tone-wrong": "Wrong-Tone"}}, TABLE
    )

    assert hand == {}
    assert unmatched == [{"run": "r1", "mode": "Wrong-Tone"}]
    assert unlabelled == ["r1#labels"]


def test_a_mode_whose_field_has_no_item_in_its_run_is_unmatched() -> None:
    hand, unmatched, _ = match_hand(
        ["r1#labels", "r2#milestone"], {"r1": modes("extra-label", "wrong-milestone")}, TABLE
    )

    assert hand == {"r1#labels": "extra-label"}  # r2's milestone item is not r1's
    assert unmatched == [{"run": "r1", "mode": "wrong-milestone"}]


def test_outputs_are_sorted_so_a_rebuild_writes_the_same_file() -> None:
    _, unmatched, unlabelled = match_hand(
        ["r2#error", "r1#labels", "r1#error"],
        {"r2": modes("wrong-milestone", "extra-label"), "r1": {"x": "x"}},
        TABLE,
    )

    assert unmatched == [{"run": "r1", "mode": "x"}, {"run": "r2", "mode": "extra-label"},
                         {"run": "r2", "mode": "wrong-milestone"}]  # fmt: skip
    assert unlabelled == ["r1#error", "r1#labels", "r2#error"]


def test_hand_items_come_out_sorted_whatever_order_items_and_modes_came_in() -> None:
    hand, _, _ = match_hand(
        ["r9#labels", "r1#milestone", "r5#labels"],
        {"r9": modes("extra-label"), "r5": modes("missed-label"), "r1": modes("wrong-milestone")},
        TABLE,
    )

    assert list(hand) == ["r1#milestone", "r5#labels", "r9#labels"]


def test_an_error_item_is_always_unlabelled() -> None:
    hand, _, unlabelled = match_hand(["r1#error"], {"r1": modes("extra-label")}, TABLE)

    assert hand == {} and unlabelled == ["r1#error"]


SPELLINGS = [*MODES, "wrong-tone", "bad-real-truth"]
FIELDS = ["labels", "milestone", "duplicate_of", "regression_of", "error"]


def test_every_mode_lands_exactly_once_and_only_on_its_own_runs_field() -> None:
    """Property, seeded: I1-I4 of the basis over random runs, items and modes."""
    rng = random.Random(23)
    for _ in range(500):
        runs = [f"r{n}" for n in range(rng.randint(1, 5))]
        items = [f"{r}#{f}" for r in runs for f in rng.sample(FIELDS, rng.randint(0, 4))]
        by_run = {r: modes(*rng.sample(SPELLINGS, rng.randint(0, 4))) for r in runs}
        hand, unmatched, unlabelled = match_hand(list(items), by_run, TABLE)

        shuffled = items[:]
        rng.shuffle(shuffled)
        again = {r: dict(reversed(list(m.items()))) for r, m in reversed(list(by_run.items()))}
        assert match_hand(shuffled, again, TABLE) == (hand, unmatched, unlabelled)  # I4

        assert set(hand) | set(unlabelled) == set(items)  # I3
        assert not set(hand) & set(unlabelled)
        placed: list[tuple[str, str]] = []
        for item, joined in hand.items():
            run, field = item.split("#", 1)
            for spelling in joined.split("+"):
                assert MODES[spelling] == field  # I2: its own field
                assert key(spelling) in by_run[run]  # I2: its own run
                placed.append((run, key(spelling)))
        placed += [(u["run"], key(u["mode"])) for u in unmatched]
        expected = [(r, k) for r, m in by_run.items() for k in m]
        assert sorted(placed) == sorted(expected)  # I1: each mode exactly once


# --- the ARI -------------------------------------------------------------------------------


def ids(classes: Sequence[object]) -> dict[str, str]:
    return {f"i{n}": str(c) for n, c in enumerate(classes)}


def test_the_ari_matches_a_hand_computed_value() -> None:
    # pairs: index 1, expected 1/3, max 3/2, so (1 - 1/3) / (3/2 - 1/3) = 4/7
    assert adjusted_rand(ids([0, 0, 1, 1]), ids([0, 0, 1, 2])) == pytest.approx(4 / 7)
    # index 1, expected 1, max 5/2: no better than chance
    assert adjusted_rand(ids([0, 0, 1, 1]), ids([0, 0, 0, 1])) == pytest.approx(0.0)


def test_renaming_classes_and_swapping_sides_change_nothing() -> None:
    a, b = ids([0, 0, 1, 1, 2]), ids([0, 0, 1, 2, 2])
    renamed = {k: f"x{v}" for k, v in a.items()}

    assert adjusted_rand(renamed, b) == adjusted_rand(a, b) == adjusted_rand(b, a)


def test_identical_partitions_agree_fully() -> None:
    a = ids([0, 0, 1, 1, 2])

    assert adjusted_rand(a, dict(a)) == pytest.approx(1.0)


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ([], []),  # no items
        ([0], [1]),  # one item: no pairs
        ([0, 0, 0], [1, 1, 1]),  # one group each
        ([0, 1, 2], [3, 4, 5]),  # all singletons each
    ],
)
def test_the_ari_is_undefined_without_pairs_or_with_a_zero_denominator(
    a: list[int], b: list[int]
) -> None:
    assert adjusted_rand(ids(a), ids(b)) is None


def test_partitions_over_different_items_are_refused() -> None:
    with pytest.raises(ValueError, match="same items"):
        adjusted_rand({"a": "x", "b": "x"}, {"a": "x", "c": "x"})


def test_the_ari_agrees_with_counting_every_pair() -> None:
    """Seeded: the formula against a brute-force count of agreeing pairs."""
    rng = random.Random(7)
    for _ in range(300):
        n = rng.randint(2, 12)
        a = ids([rng.randint(0, 3) for _ in range(n)])
        b = ids([rng.randint(0, 3) for _ in range(n)])
        pairs = list(combinations(a, 2))
        both = sum(a[x] == a[y] and b[x] == b[y] for x, y in pairs)
        in_a = sum(a[x] == a[y] for x, y in pairs)
        in_b = sum(b[x] == b[y] for x, y in pairs)
        expected = in_a * in_b / len(pairs)
        top = (in_a + in_b) / 2
        want = None if top == expected else (both - expected) / (top - expected)
        got = adjusted_rand(a, b)
        assert (got is None) if want is None else got == pytest.approx(want)
