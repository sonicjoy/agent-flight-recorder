"""A run's cost is incomplete only when one of its model calls has tokens and no price.

Other spans keep their own token counts (an `invoke_agent` span carries its model calls'
total, under the GenAI conventions) but are never priced, so they can't make a cost
incomplete. The rule has one Python form and one SQL form, side by side in read.py, and
write._total keeps its own copy for the stored run total; the tests check all three agree.
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from flight_recorder.redact import Redactor
from flight_recorder.store import read
from flight_recorder.store.models import Run, Span
from flight_recorder.store.write import RunIn, SpanIn, record_run

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
REDACTOR = Redactor(b"test-key-0123456789abcdef0123456789abcdef")
PRICED = "openai:gpt-5.4-mini"


def span_in(external_id: str, **overrides: Any) -> SpanIn:
    values = {"external_id": external_id, "kind": "step", "name": external_id, "started_at": T0}
    return SpanIn(**(values | overrides))


def a_run(session: Session, *spans: SpanIn) -> Run:
    run_in = RunIn(source="otel", external_id="trace-1", started_at=T0, ended_at=T0)
    run_id = record_run(session, run_in, list(spans), redactor=REDACTOR)
    session.expire_all()
    return session.get_one(Run, run_id)


def summary(session: Session, run: Run) -> read.RunSummary:
    (only,) = read.summaries_of(session, [run], T0 + timedelta(hours=1))
    return only


@pytest.mark.parametrize(
    ("kind", "cost", "tokens", "unpriced"),
    [
        ("llm", None, (10, 5), True),  # a model call with no price: its model isn't in pricing.yaml
        ("llm", None, (None, 5), True),
        ("llm", None, (10, None), True),
        ("llm", Decimal("0.01"), (10, 5), False),
        ("llm", None, (None, None), False),  # nothing to price
        ("agent", None, (10, 5), False),  # its model calls' total: they carry the price
        ("tool", None, (10, 5), False),
        ("step", None, (10, 5), False),
        ("other", None, (10, 5), False),
    ],
)
def test_only_a_model_call_with_tokens_and_no_price_is_unpriced(
    kind: str, cost: Decimal | None, tokens: tuple[int | None, int | None], unpriced: bool
) -> None:
    assert read.is_unpriced(kind, cost, *tokens) is unpriced


def test_an_agent_spans_usage_does_not_make_a_priced_run_incomplete(session: Session) -> None:
    run = a_run(
        session,
        span_in("agent", kind="agent", input_tokens=1000, output_tokens=65),
        span_in(
            "llm",
            kind="llm",
            parent_external_id="agent",
            model=PRICED,
            input_tokens=1000,
            output_tokens=65,
        ),
    )
    llm = session.scalars(select(Span).where(Span.external_id == "llm")).one()
    assert llm.cost_usd is not None and llm.cost_usd > 0

    found = summary(session, run)
    assert (found.known_cost, found.unpriced) == (llm.cost_usd, False)
    assert run.cost_usd == llm.cost_usd  # the run's own total agrees
    (root,) = read.span_tree(session, run.id)
    assert (root.kind, root.unpriced) == ("agent", False)


def test_a_model_call_with_no_price_still_makes_the_cost_incomplete(session: Session) -> None:
    run = a_run(
        session,
        span_in("agent", kind="agent", input_tokens=20, output_tokens=10),
        span_in(
            "priced",
            kind="llm",
            parent_external_id="agent",
            model=PRICED,
            input_tokens=10,
            output_tokens=5,
        ),
        span_in(
            "mystery",
            kind="llm",
            parent_external_id="agent",
            model="acme:unpriced-1",
            input_tokens=10,
            output_tokens=5,
        ),
    )
    priced = session.scalars(select(Span).where(Span.external_id == "priced")).one()

    found = summary(session, run)
    assert (found.known_cost, found.unpriced) == (priced.cost_usd, True)
    assert run.cost_usd is None


def test_the_sql_rule_and_the_python_rule_agree(session: Session) -> None:
    kinds = ["llm", "agent", "tool", "step", "other"]
    token_cases = [(10, 5), (None, 5), (10, None), (None, None)]
    spans = [
        span_in(f"{kind}-{n}", kind=kind, model=model, input_tokens=i, output_tokens=o)
        for kind in kinds
        for n, ((i, o), model) in enumerate(
            (t, m) for t in token_cases for m in (None, PRICED, "acme:unpriced-1")
        )
    ]
    run = a_run(session, *spans)

    rows = session.execute(
        select(
            Span.kind,
            Span.cost_usd,
            Span.input_tokens,
            Span.output_tokens,
            read.unpriced_span().label("unpriced"),
        ).where(Span.run_id == run.id)
    ).all()
    assert len(rows) == len(spans)
    assert any(r.unpriced for r in rows) and not all(r.unpriced for r in rows)
    for r in rows:
        expected = read.is_unpriced(r.kind, r.cost_usd, r.input_tokens, r.output_tokens)
        assert r.unpriced is expected, r
    # write._total keeps its own SQL copy of the rule for the run's total; it must agree
    assert (run.cost_usd is None) == any(r.unpriced for r in rows)
