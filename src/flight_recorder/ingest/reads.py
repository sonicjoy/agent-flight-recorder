"""The read routes for the replay UI (#29, docs/designs/replay-ui.md §2).

`create_app` includes them only when the app runs without API keys (loopback, or compose
published on 127.0.0.1): with keys, on Cloud Run, they don't exist, so no ingest key can
read what was recorded. They return the published fields only (store/published.py).

Answers are JSONResponse, serialized with the standard library: FastAPI's own serializer
gives up at about 100 levels of nesting, and the store keeps recorded values far deeper.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import JSONResponse
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from flight_recorder.payloads import TOO_DEEP, too_deep
from flight_recorder.store.db import readonly_session
from flight_recorder.store.labels import labels_of
from flight_recorder.store.models import Label, Run
from flight_recorder.store.published import body, run_row, span_rows
from flight_recorder.store.read import RunFilter, find_runs, span_body, span_tree, summaries_of

SCHEMA_VERSION = 1
MAX_LIMIT = 200


def _labels(session: Session, run_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[Label]]:
    found: dict[uuid.UUID, list[Label]] = defaultdict(list)
    for label in session.scalars(select(Label).where(Label.run_id.in_(run_ids))):
        found[label.run_id].append(label)
    return found


def shown(value: Any) -> Any:
    """A recorded value as it can be sent: one nested past `SEND_DEPTH` is named instead
    (ingest stores values up to the redactor's own depth). The seed export refuses the
    same values, so the API and the demo agree on every platform."""
    return TOO_DEEP if too_deep(value) else value


def _answer(document: dict[str, Any]) -> JSONResponse:
    return JSONResponse({"schema_version": SCHEMA_VERSION} | document)


def _row(row: dict[str, Any]) -> dict[str, Any]:
    return row | {"grades": {key: shown(value) for key, value in row["grades"].items()}}


def read_router(engine: Engine) -> APIRouter:
    router = APIRouter()

    @router.get("/v1/runs")
    def runs(  # pyright: ignore[reportUnusedFunction]
        limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = 100,
    ) -> JSONResponse:
        """The newest runs, in `find_runs` order."""
        with readonly_session(engine) as session:
            summaries = find_runs(session, RunFilter(limit=limit), datetime.now(UTC))
            labels = _labels(session, [s.run.id for s in summaries])
            rows = [_row(run_row(s, labels[s.run.id])) for s in summaries]
        return _answer({"runs": rows})

    @router.get("/v1/runs/{run_id}")
    def run(run_id: uuid.UUID) -> JSONResponse:  # pyright: ignore[reportUnusedFunction]
        with readonly_session(engine) as session:
            found = session.get(Run, run_id)
            if found is None:
                raise HTTPException(404, "no run with that id")
            (summary,) = summaries_of(session, [found], datetime.now(UTC))
            row = _row(run_row(summary, labels_of(session, run_id)))
            spans = span_rows(span_tree(session, run_id))
        return _answer({"run": row, "spans": spans})

    @router.get("/v1/runs/{run_id}/spans/{span_id}")
    def span(run_id: uuid.UUID, span_id: uuid.UUID) -> JSONResponse:  # pyright: ignore[reportUnusedFunction]
        with readonly_session(engine) as session:
            content = span_body(session, run_id, span_id)
        if content is None:
            raise HTTPException(404, "no span with that id in that run")
        return _answer({key: shown(value) for key, value in body(content).items()})

    return router
