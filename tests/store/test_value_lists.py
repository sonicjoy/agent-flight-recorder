"""Each list of allowed values has one owner, or a test that fails when its copies differ.

write.py's Literals type what sources send; models.py's tuples build the CHECK constraints.
A value added to one and not the other would pass validation and then be refused by
Postgres, so the ingest API would reject the whole trace.
"""

from typing import Any, get_args

import pytest
from typer.testing import CliRunner

from flight_recorder.cli import app
from flight_recorder.store import models, write
from flight_recorder.store.read import RUN_STATES, RunState


@pytest.mark.parametrize(
    ("literal", "values"),
    [
        (write.Source, models.SOURCES),
        (write.Status, models.STATUSES),
        (write.SpanStatus, models.SPAN_STATUSES),
        (write.Kind, models.SPAN_KINDS),
    ],
    ids=["source", "status", "span status", "span kind"],
)
def test_what_validation_accepts_is_what_the_database_allows(
    literal: Any, values: tuple[str, ...]
) -> None:
    assert get_args(literal) == values


def test_the_run_states_listed_are_the_run_state_type_in_order() -> None:
    assert get_args(RunState) == RUN_STATES


def test_kind_is_checked_against_the_span_kinds_the_store_allows() -> None:
    result = CliRunner().invoke(app, ["runs", "show", "last", "--kind", "nope"])

    assert result.exit_code == 2
    assert ", ".join(models.SPAN_KINDS) in " ".join(result.output.split())
