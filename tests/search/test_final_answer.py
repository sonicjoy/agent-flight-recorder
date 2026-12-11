"""One rule for a LangChain run's final answer: `pick_answer` over a run's model-call outputs.

Written from .review/claude-one-final-answer/spec.md and rigor/basis.md before the code
(level 3, properties). There is no property-testing library in the project, so the main
property is a bounded exhaustive check: every newest-first sequence of up to three outputs
drawn from a fixed set of shapes, with repeats, against an oracle that reads only the label
each shape was built with, never the output itself.
"""

from __future__ import annotations

import copy
import itertools
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import pytest

from flight_recorder.search.summary import Answer, pick_answer

TOOLS = frozenset({"search", "lookup"})


def lc(content: Any = "", tool_calls: list[Any] | None = None) -> dict[str, Any]:
    """A LangChain model output, as the recorder stores it."""
    kwargs: dict[str, Any] = {"content": content}
    if tool_calls is not None:
        kwargs["tool_calls"] = tool_calls
    return {"generations": [[{"message": {"kwargs": kwargs}}]]}


def call(name: Any, marker: str) -> dict[str, Any]:
    return {"name": name, "args": {"marker": marker}}


@dataclass(frozen=True)
class Shape:
    """An output with the answer the spec says it gives on its own.

    kind: "structured" (it has a tool call no tool span ran; `value` is the winning call),
    "spoken" (no tool calls and some text; `value` is the text), or "nothing" (a step, a call
    that said nothing, or an output that isn't LangChain's).
    """

    name: str
    output: Any
    kind: str
    value: Any = None


def _structured(name: str, calls: list[dict[str, Any]], content: Any = "") -> Shape:
    # Spec rule 2: within one call, the last tool call no tool span ran wins.
    unran = [c for c in calls if not (isinstance(c["name"], str) and c["name"] in TOOLS)]
    return Shape(name, lc(content, calls), "structured", unran[-1])


SHAPES: list[Shape] = [
    # Steps (rule 4): every tool call ran, so no answer, even beside text.
    Shape("step", lc("", [call("search", "step")]), "nothing"),
    Shape("step-two", lc("", [call("search", "s2a"), call("lookup", "s2b")]), "nothing"),
    Shape("step-with-text", lc("STEP-TEXT", [call("lookup", "swt")]), "nothing"),
    # Structured output (rule 2).
    _structured("struct-one", [call("decide", "one")]),
    _structured("struct-two", [call("decide", "two-first"), call("report", "two-last")]),
    _structured("struct-beside-ran", [call("decide", "beside"), call("search", "beside-ran")]),
    _structured("struct-ran-after", [call("search", "after-ran"), call("decide", "after")]),
    _structured("struct-with-text", [call("decide", "with-text")], "STRUCT-TEXT"),
    _structured("struct-name-list", [call(["decide"], "name-list")]),
    _structured("struct-name-dict", [call({"n": "search"}, "name-dict")]),
    _structured("struct-name-int", [call(7, "name-int")]),
    _structured("struct-name-none", [call(None, "name-none")]),
    # Spoken replies (rule 3); text is returned in full, as recorded.
    Shape("spoken", lc("  SPOKEN-A answer\n"), "spoken", "  SPOKEN-A answer\n"),
    Shape("spoken-blocks", lc([{"text": "SPOKEN-BLOCKS"}]), "spoken", "SPOKEN-BLOCKS"),
    Shape("spoken-empty-calls", lc("SPOKEN-EC", []), "spoken", "SPOKEN-EC"),
    # Calls that said nothing, and outputs that aren't LangChain's (rule 3: skip them).
    Shape("whitespace", lc("  \n\t "), "nothing"),
    Shape("empty", lc(""), "nothing"),
    Shape("blank-blocks", lc([{"text": "   "}]), "nothing"),
    Shape("plain-string", "NOT-LANGCHAIN", "nothing"),
    Shape("none", None, "nothing"),
    Shape("no-generations", {"generations": []}, "nothing"),
]

BOUND = 3


def oracle(seq: tuple[Shape, ...]) -> Answer | None:
    """The spec's rule, read off each shape's label. `seq` is newest first."""
    for shape in seq:
        if shape.kind == "structured":
            return Answer(call=shape.value, text=None)
    for shape in seq:
        if shape.kind == "spoken":
            return Answer(call=None, text=shape.value)
    return None


def sequences() -> Iterator[tuple[Shape, ...]]:
    for length in range(BOUND + 1):
        yield from itertools.product(SHAPES, repeat=length)


def by_name(*names: str) -> list[Any]:
    index = {s.name: s for s in SHAPES}
    return [copy.deepcopy(index[n].output) for n in names]


def test_pick_answer_matches_the_rule_for_every_sequence_up_to_three() -> None:
    """Bounded exhaustive: all 9,724 newest-first sequences of length 0-3 over the 21 shapes
    (repeats allowed), with tools = {"search", "lookup"}. The answer equals the oracle's and
    the outputs are left as they were."""
    failures: list[str] = []
    count = 0
    for seq in sequences():
        count += 1
        outputs = [copy.deepcopy(s.output) for s in seq]
        before = copy.deepcopy(outputs)
        got = pick_answer(outputs, TOOLS)
        want = oracle(seq)
        if got != want:
            failures.append(f"{[s.name for s in seq]}: got {got!r}, want {want!r}")
        if outputs != before:
            failures.append(f"{[s.name for s in seq]}: outputs were changed")
    assert count == sum(len(SHAPES) ** n for n in range(BOUND + 1))
    assert not failures, f"{len(failures)} of {count} failed, first: " + "\n".join(failures[:10])


def test_the_shapes_cover_every_kind() -> None:
    """The enumeration sees each answer kind, so the check above isn't vacuous."""
    kinds = {s.kind for s in SHAPES}
    assert kinds == {"structured", "spoken", "nothing"}
    answers = {type(oracle(seq)).__name__ for seq in sequences()}
    assert answers == {"Answer", "NoneType"}


# I1: structured output wins, the newest such output, its last unran call.


def test_i1_an_older_structured_output_beats_a_newer_spoken_reply() -> None:
    got = pick_answer(by_name("spoken", "step", "struct-one"), TOOLS)
    assert got == Answer(call=call("decide", "one"), text=None)


def test_i1_within_one_call_the_last_unran_tool_call_wins() -> None:
    got = pick_answer(by_name("struct-two"), TOOLS)
    assert got == Answer(call=call("report", "two-last"), text=None)


def test_i1_a_ran_tool_call_beside_it_does_not_make_it_a_step() -> None:
    assert pick_answer(by_name("struct-beside-ran"), TOOLS) == Answer(
        call=call("decide", "beside"), text=None
    )
    assert pick_answer(by_name("struct-ran-after"), TOOLS) == Answer(
        call=call("decide", "after"), text=None
    )


def test_i1_its_text_is_none_even_when_the_call_spoke() -> None:
    got = pick_answer(by_name("struct-with-text"), TOOLS)
    assert got == Answer(call=call("decide", "with-text"), text=None)


@pytest.mark.parametrize("name", [["decide"], {"n": "search"}, 7, 1.5, True, None])
def test_i1_a_tool_call_whose_name_is_not_a_string_is_structured(name: Any) -> None:
    got = pick_answer([lc("", [call(name, "odd")])], TOOLS)
    assert got == Answer(call=call(name, "odd"), text=None)


# I2: else the newest call with no tool calls and non-blank text.


def test_i2_the_newest_spoken_reply_wins() -> None:
    got = pick_answer(by_name("spoken-blocks", "spoken"), TOOLS)
    assert got == Answer(call=None, text="SPOKEN-BLOCKS")


@pytest.mark.parametrize(
    "silent", ["whitespace", "empty", "blank-blocks", "plain-string", "none", "no-generations"]
)
def test_i2_a_newer_call_that_said_nothing_is_skipped(silent: str) -> None:
    got = pick_answer(by_name(silent, "spoken"), TOOLS)
    assert got == Answer(call=None, text="  SPOKEN-A answer\n")


def test_i2_the_text_is_returned_as_recorded() -> None:
    assert pick_answer(by_name("spoken"), TOOLS) == Answer(call=None, text="  SPOKEN-A answer\n")


def test_i2_steps_are_passed_over_to_an_older_spoken_reply() -> None:
    got = pick_answer(by_name("step-with-text", "step", "spoken-empty-calls"), TOOLS)
    assert got == Answer(call=None, text="SPOKEN-EC")


# I3: else no answer; a step never supplies text.


def test_i3_no_outputs_is_no_answer() -> None:
    assert pick_answer([], TOOLS) is None


def test_i3_a_step_with_text_is_not_an_answer() -> None:
    assert pick_answer(by_name("step-with-text"), TOOLS) is None


def test_i3_only_steps_and_silence_is_no_answer() -> None:
    names = ["step", "step-two", "step-with-text", "whitespace", "empty", "blank-blocks"]
    names += ["plain-string", "none", "no-generations"]
    assert pick_answer(by_name(*names), TOOLS) is None


# I4: order matters only as I1/I2 say.

ANSWERING = [s for s in SHAPES if s.kind != "nothing"]


@pytest.mark.parametrize(
    "a, b",
    [(a, b) for a, b in itertools.combinations(ANSWERING, 2)],
    ids=[f"{a.name}~{b.name}" for a, b in itertools.combinations(ANSWERING, 2)],
)
def test_i4_swapping_two_answers_changes_the_answer_only_as_the_rule_says(
    a: Shape, b: Shape
) -> None:
    ab = pick_answer([copy.deepcopy(a.output), copy.deepcopy(b.output)], TOOLS)
    ba = pick_answer([copy.deepcopy(b.output), copy.deepcopy(a.output)], TOOLS)
    if a.kind == b.kind:
        # Between two of a kind, the newer wins.
        assert ab == oracle((a,))
        assert ba == oracle((b,))
    else:
        # Structured beats spoken whatever their order.
        structured = a if a.kind == "structured" else b
        assert ab == ba == oracle((structured,))


# I5: it never raises.

ODD_NAMES: list[Any] = ["search", "other", "", ["search"], {"name": "search"}, 0, -1.5, True]
ODD_NAMES += [False, None]

ODD_OUTPUTS: list[Any] = [
    None,
    "",
    "text",
    0,
    3.5,
    True,
    [],
    ["text"],
    {},
    {"generations": None},
    {"generations": []},
    {"generations": [[]]},
    {"generations": [None]},
    {"generations": ["x"]},
    {"generations": [[None]]},
    {"generations": [[{}]]},
    {"generations": [[{"message": None}]]},
    {"generations": [[{"message": "hi"}]]},
    {"generations": [[{"message": {}}]]},
    {"generations": [[{"message": {"kwargs": None}}]]},
    {"generations": [[{"message": {"kwargs": {}}}]]},
    {"generations": [[{"message": {"kwargs": {"content": None}}}]]},
    {"generations": [[{"message": {"kwargs": {"content": 42}}}]]},
    {"generations": [[{"message": {"kwargs": {"content": {"text": 1}}}}]]},
    {"generations": [[{"message": {"kwargs": {"content": [None, 3, {"text": None}]}}}]]},
    {"generations": [[{"message": {"kwargs": {"content": "", "tool_calls": None}}}]]},
    {"generations": [[{"message": {"kwargs": {"content": "", "tool_calls": "x"}}}]]},
    {"generations": [[{"message": {"kwargs": {"content": "", "tool_calls": [None, 1, "x"]}}}]]},
    {"generations": [[{"message": {"kwargs": {"content": "", "tool_calls": [{}]}}}]]},
]


@pytest.mark.parametrize("name", ODD_NAMES, ids=repr)
def test_i5_any_json_tool_call_name_never_raises(name: Any) -> None:
    """Every JSON type as a name, alone, beside a ran call, and before a spoken reply."""
    pick_answer([lc("", [call(name, "n")])], TOOLS)
    pick_answer([lc("t", [call("search", "r"), call(name, "n")])], TOOLS)
    pick_answer([lc("", [call(name, "n")]), lc("SPOKEN")], TOOLS)


def test_i5_outputs_that_are_not_langchain_never_raise() -> None:
    """Each odd output alone and before a spoken reply. These all said nothing usable as text,
    so a lone one gives no spoken answer."""
    for odd in ODD_OUTPUTS:
        alone = pick_answer([copy.deepcopy(odd)], TOOLS)
        assert alone is None or alone.text is None, odd
        pick_answer([copy.deepcopy(odd), lc("SPOKEN")], TOOLS)


def test_pick_answer_takes_any_iterable() -> None:
    """`outputs` is an Iterable, so a one-shot generator gives the same answer as a list."""
    outputs = by_name("spoken", "struct-one")
    assert pick_answer(iter(outputs), TOOLS) == pick_answer(outputs, TOOLS)
    assert pick_answer((o for o in outputs), set(TOOLS)) == Answer(
        call=call("decide", "one"), text=None
    )
