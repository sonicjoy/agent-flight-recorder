"""What may leave the store (#29, docs/designs/replay-ui.md §1): the published builders."""

from __future__ import annotations

import random
import uuid
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy.orm import Session

from flight_recorder.store.models import Label, Run
from flight_recorder.store.published import body, run_row, span_rows
from flight_recorder.store.read import RunSummary, SpanContent, SpanNode, build_tree, span_body

T0 = datetime(2026, 11, 12, 9, 0, tzinfo=UTC)
RUN_KEYS = {
    "id", "external_id", "source", "agent", "name", "state", "started_at", "ended_at",
    "duration_ms", "input_tokens", "output_tokens", "cost_usd", "unpriced", "grades",
    "failure_modes",
}  # fmt: skip
SPAN_KEYS = {
    "id", "parent_id", "depth", "kind", "name", "model", "status", "error", "started_at",
    "ended_at", "offset_ms", "duration_ms", "input_tokens", "output_tokens", "cost_usd",
    "unpriced",
}  # fmt: skip


def make_run(**overrides: Any) -> Run:
    values: dict[str, Any] = {
        "id": uuid.UUID(int=1),
        "source": "otel",
        "external_id": "trace-1",
        "agent": "issue-triager",
        "name": "triage #3",
        "status": "ok",
        "started_at": T0,
        "ended_at": T0 + timedelta(seconds=2, milliseconds=500),
        "input_tokens": 120,
        "output_tokens": 30,
        "attributes": {},
    }
    return Run(**(values | overrides))


def summary(run: Run | None = None, **overrides: Any) -> RunSummary:
    values: dict[str, Any] = {
        "run": run or make_run(),
        "state": "ok",
        "known_cost": Decimal("0.0123"),
        "unpriced": False,
    }
    return RunSummary(**(values | overrides))


def label(mode: str, source: str = "human", **overrides: Any) -> Label:
    values: dict[str, Any] = {
        "run_id": uuid.UUID(int=1),
        "failure_mode": mode,
        "source": source,
        "author": "someone",
        "note": "a private note",
    }
    return Label(**(values | overrides))


def node(n: int, parent: int | None = None, **overrides: Any) -> SpanNode:
    values: dict[str, Any] = {
        "id": uuid.UUID(int=n),
        "external_id": f"s{n:04d}",
        "parent_id": uuid.UUID(int=parent) if parent is not None else None,
        "kind": "llm",
        "name": f"span {n}",
        "model": "openai:gpt-6-luna",
        "status": "ok",
        "error": None,
        "started_at": T0 + timedelta(milliseconds=n),
        "ended_at": T0 + timedelta(milliseconds=n + 10),
        "input_tokens": 10,
        "output_tokens": 5,
        "cost_usd": Decimal("0.001"),
        "usage": {"cache_read_tokens": 3, "host": "secret-host"},
    }
    return SpanNode(**(values | overrides))


# --- run row ------------------------------------------------------------------------------


def test_a_run_row_has_exactly_the_published_fields_in_json_form() -> None:
    row = run_row(summary(), [])
    assert set(row) == RUN_KEYS
    assert row["id"] == str(uuid.UUID(int=1))
    assert row["started_at"] == "2026-11-12T09:00:00+00:00"
    assert row["ended_at"] == "2026-11-12T09:00:02.500000+00:00"
    assert row["duration_ms"] == 2500
    assert row["cost_usd"] == "0.0123"
    assert row["unpriced"] is False
    assert (row["state"], row["input_tokens"], row["output_tokens"]) == ("ok", 120, 30)


def test_times_are_given_in_utc_whatever_zone_they_were_read_in() -> None:
    later = timezone(timedelta(hours=5))
    run = make_run(started_at=T0.astimezone(later), ended_at=None)
    row = run_row(summary(run, state="running"), [])
    assert row["started_at"] == "2026-11-12T09:00:00+00:00"
    assert (row["ended_at"], row["duration_ms"], row["state"]) == (None, None, "running")


def test_an_unpriced_run_with_no_known_cost_has_a_null_cost() -> None:
    row = run_row(summary(known_cost=None, unpriced=True), [])
    assert (row["cost_usd"], row["unpriced"]) == (None, True)


def test_only_grade_attributes_are_published() -> None:
    attributes = {
        "triager.grade": "wrong",
        "triager.grade.labels": "wrong",
        "cwd": "C:\\Users\\someone\\repo",
        "host.name": "laptop",
        "grade": "bare key, no prefix",
        "triager.grades": "not the convention",
        "triager.grade.labels.extra": "too deep",
    }
    row = run_row(summary(make_run(attributes=attributes)), [])
    assert row["grades"] == {"triager.grade": "wrong", "triager.grade.labels": "wrong"}


def test_failure_modes_are_sorted_and_never_carry_author_or_note() -> None:
    row = run_row(summary(), [label("wrong-label"), label("extra-label", "judge")])
    assert row["failure_modes"] == [
        {"failure_mode": "extra-label", "source": "judge"},
        {"failure_mode": "wrong-label", "source": "human"},
    ]
    assert "someone" not in repr(row)
    assert "private" not in repr(row)


# --- span rows -----------------------------------------------------------------------------


def test_a_span_row_has_exactly_the_published_fields() -> None:
    (row,) = span_rows(build_tree([node(1)]))
    assert set(row) == SPAN_KEYS
    assert row["parent_id"] is None
    assert (row["offset_ms"], row["duration_ms"], row["depth"]) == (0, 10, 0)
    assert row["cost_usd"] == "0.001"
    assert "secret-host" not in repr(row)
    assert "s0001" not in repr(row)


def test_offsets_count_from_the_runs_earliest_span_and_open_spans_have_no_duration() -> None:
    late = node(5, ended_at=None)
    early = node(2, started_at=T0 - timedelta(milliseconds=7))
    rows = {r["id"]: r for r in span_rows(build_tree([late, early]))}
    assert rows[str(early.id)]["offset_ms"] == 0
    assert rows[str(late.id)]["offset_ms"] == 12
    assert (rows[str(late.id)]["duration_ms"], rows[str(late.id)]["ended_at"]) == (None, None)


def test_the_origin_is_the_earliest_span_even_a_child_that_starts_before_its_root() -> None:
    root = node(1)
    child = node(
        2, 1, started_at=T0 - timedelta(milliseconds=4), ended_at=T0 - timedelta(microseconds=2500)
    )
    rows = {r["id"]: r for r in span_rows(build_tree([root, child]))}
    assert rows[str(child.id)]["offset_ms"] == 0
    assert rows[str(root.id)]["offset_ms"] == 5  # the root starts at T0 + 1 ms
    assert rows[str(child.id)]["duration_ms"] == 1.5  # sub-millisecond parts are kept


@pytest.mark.parametrize(
    ("tokens", "cost", "unpriced"),
    [
        ((10, 5), None, True),  # tokens but no price: its model isn't in pricing.yaml
        ((None, 5), None, True),
        ((10, None), None, True),
        ((None, None), None, False),  # a tool or step span: nothing to price
        ((10, 5), Decimal("0.01"), False),
        ((0, 0), Decimal("0"), False),
    ],
)
def test_span_unpriced_follows_the_stores_rule(
    tokens: tuple[int | None, int | None], cost: Decimal | None, unpriced: bool
) -> None:
    (row,) = span_rows(
        build_tree([node(1, input_tokens=tokens[0], output_tokens=tokens[1], cost_usd=cost)])
    )
    assert row["unpriced"] is unpriced
    assert row["cost_usd"] == (None if cost is None else str(cost))


def test_an_empty_run_has_no_rows() -> None:
    assert span_rows([]) == []


def test_body_is_the_stored_input_and_output() -> None:
    assert body(SpanContent({"q": [1, 2]}, "answer")) == {
        "input": {"q": [1, 2]},
        "output": "answer",
    }


# --- properties ------------------------------------------------------------------------------


def random_spans(rng: random.Random, size: int) -> list[SpanNode]:
    """Spans with random parents: real ones, missing ones, and loops the store must cut."""
    spans: list[SpanNode] = []
    for n in range(1, size + 1):
        choice = rng.random()
        if choice < 0.15:
            parent = None
        elif choice < 0.25:
            parent = size + 1000 + n  # a parent that never arrived
        else:
            parent = rng.randint(1, size)  # any span, itself or a later one too: loops
        start = T0 + timedelta(milliseconds=rng.randint(-50, 500))
        end = None if rng.random() < 0.2 else start + timedelta(milliseconds=rng.randint(0, 300))
        spans.append(node(n, parent, started_at=start, ended_at=end))
    return spans


def test_the_flat_list_holds_every_span_once_in_tree_order() -> None:
    rng = random.Random(29)
    for _ in range(300):
        size = rng.randint(1, 40)
        spans = random_spans(rng, size)
        rows = span_rows(build_tree(spans))
        ids = [r["id"] for r in rows]
        assert sorted(ids) == sorted(str(s.id) for s in spans)  # every span, once
        position = {row_id: i for i, row_id in enumerate(ids)}
        for i, row in enumerate(rows):
            if row["depth"] == 0:
                assert row["parent_id"] is None
                continue
            parent = rows[position[row["parent_id"]]]
            assert position[row["parent_id"]] < i
            assert row["depth"] == parent["depth"] + 1
        # each subtree is contiguous: walking back from a row, the first shallower row is
        # its parent
        for i, row in enumerate(rows):
            if row["depth"] == 0:
                continue
            j = i - 1
            while rows[j]["depth"] >= row["depth"]:
                j -= 1
            assert rows[j]["id"] == row["parent_id"]


def test_no_attribute_other_than_a_grade_key_is_ever_published() -> None:
    rng = random.Random(23)
    parts = ["triager", "grade", "labels", "cwd", "host", "name", "x", "grades", ""]
    for _ in range(500):
        attributes = {
            ".".join(rng.choice(parts) for _ in range(rng.randint(1, 4))): rng.choice(["v", 1])
            for _ in range(rng.randint(0, 8))
        }
        grades = run_row(summary(make_run(attributes=attributes)), [])["grades"]
        assert all(attributes[key] == value for key, value in grades.items())
        for key in attributes:
            segments = key.split(".")
            convention = (
                len(segments) >= 2
                and all(segments)
                and (segments[-1] == "grade" or (len(segments) >= 3 and segments[-2] == "grade"))
            )
            assert (key in grades) == convention, key


# --- span_body (database) ------------------------------------------------------------------


@pytest.mark.db
def test_span_body_returns_a_span_only_from_its_own_run(session: Session) -> None:
    from flight_recorder.redact import Redactor
    from flight_recorder.store.write import RunIn, SpanIn, record_run

    redactor = Redactor(b"test-key-0123456789abcdef0123456789abcdef")
    span = SpanIn(external_id="a", kind="llm", name="a", started_at=T0, input="hi", output="yo")
    first = record_run(
        session, RunIn(source="otel", external_id="t1", started_at=T0), [span], redactor=redactor
    )
    second = record_run(
        session, RunIn(source="otel", external_id="t2", started_at=T0), [], redactor=redactor
    )
    from flight_recorder.store.read import span_tree

    (root,) = span_tree(session, first)
    assert span_body(session, first, root.id) == SpanContent("hi", "yo")
    assert span_body(session, second, root.id) is None
    assert span_body(session, first, uuid.uuid4()) is None


def test_costs_are_plain_decimal_text() -> None:
    (row,) = span_rows(build_tree([node(1, cost_usd=Decimal("0.00000003"))]))
    assert row["cost_usd"] == "0.00000003"  # never "3E-8"
    assert run_row(summary(known_cost=Decimal("0E-8")), [])["cost_usd"] == "0.00000000"
