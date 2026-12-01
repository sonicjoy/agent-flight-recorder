"""`recorded_text`: a structured recorded value as one text, newlines kept (#24)."""

from __future__ import annotations

import random
from typing import Any

from flight_recorder.payloads import SEND_DEPTH, recorded_text, too_deep


def test_strings_are_joined_by_lines_and_keep_their_own_newlines() -> None:
    value = {
        "messages": [
            {"role": "user", "content": "Traceback:\n  File x\nValueError"},
            {"role": "assistant", "content": "   "},
        ],
        "n": 3,
    }

    assert recorded_text(value) == "user\nTraceback:\n  File x\nValueError\nassistant"


def test_plain_text_and_nothing() -> None:
    assert recorded_text("one\ntwo") == "one\ntwo"
    assert recorded_text(None) == ""
    assert recorded_text({"n": 1}) == ""


def test_none_as_null_decodes_only_the_recorders_nothing() -> None:
    from flight_recorder.payloads import none_as_null

    assert none_as_null("(none)") is None
    assert [none_as_null(v) for v in ("", "none", ["(none)"], 0)] == ["", "none", ["(none)"], 0]


def test_decided_and_expected_pair_by_prefix_and_field() -> None:
    from flight_recorder.payloads import decided_expected_pairs

    pairs = decided_expected_pairs({
        "t.decided.labels": ["a"], "t.expected.labels": ["a"],
        "t.decided.lonely": "x",  # no truth: not a pair
        "u.expected.only": "y",  # no decision: not a pair
    })  # fmt: skip

    assert pairs == [("t", "labels", "t.decided.labels", "t.expected.labels")]


def nested(depth: int, rng: random.Random) -> Any:
    """A value whose deepest branch has exactly `depth` lists and dicts, with shallower
    siblings along the way."""
    value: Any = rng.choice(["bottom", 1, None, 2.5, True])
    for i in range(depth):  # a sibling list or dict is one level, so only above the first
        sibling: Any = rng.choice(["s", [], {}, [0], {"k": "v"}]) if i else "s"
        value = rng.choice([[value], [sibling, value], {"a": value}, {"z": sibling, "a": value}])
    return value


def test_a_value_deeper_than_the_limit_is_too_deep_on_any_shape() -> None:
    rng = random.Random(29)
    for depth in [*range(4), SEND_DEPTH - 1, SEND_DEPTH, SEND_DEPTH + 1, SEND_DEPTH + 50]:
        for _ in range(20):
            assert too_deep(nested(depth, rng)) == (depth > SEND_DEPTH), depth


def test_the_limit_is_the_same_everywhere_and_far_below_any_recursion_limit() -> None:
    """Deep values from a trace export are refused by this count, not by where `json` or
    the redactor happen to run out of stack on this machine (#86's Linux CI)."""
    deep: Any = "bottom"
    for _ in range(100_000):
        deep = {"a": deep}
    assert too_deep(deep)
    assert 100 < SEND_DEPTH < 400  # the redactor uses two frames per dict level
