"""The read routes for the replay UI (#29, docs/designs/replay-ui.md §2).

`create_app` includes them only when the app runs without API keys (loopback, or compose
published on 127.0.0.1): with keys, on Cloud Run, they don't exist, so no ingest key can
read what was recorded. They return the published fields only (store/published.py).

Answers are JSONResponse, serialized with the standard library: FastAPI's own serializer
gives up at about 100 levels of nesting, and the store keeps recorded values far deeper.
"""

from __future__ import annotations

import base64
import json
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
from flight_recorder.store.read import (
    RUN_STATES,
    RunFilter,
    RunState,
    filter_text,
    filter_time,
    find_runs,
    span_body,
    span_tree,
    summaries_of,
)

SCHEMA_VERSION = 1
MAX_LIMIT = 200
MAX_CURSOR = 200
"""Longer than any cursor `_cursor` writes (about 100 characters)."""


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


def _state(value: str | None) -> RunState | None:
    """A state filter, checked as `afr runs list --status` checks it."""
    if not value:
        return None
    for state in RUN_STATES:
        if value == state:
            return state
    raise ValueError(f"status {value!r}: use one of {', '.join(RUN_STATES)}")


def _cursor(run: Run) -> str:
    """Where the next page starts: after this run in `find_runs` order. Opaque to clients
    (base64url of its start time and id), so the format can change without breaking them."""
    raw = json.dumps([run.started_at.isoformat(), str(run.id)]).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _position(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        if len(cursor) > MAX_CURSOR:  # a count, not where `json` runs out of stack
            raise ValueError("too long")
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        at, run_id = json.loads(raw)
        started = datetime.fromisoformat(at)
        if started.tzinfo is None:
            raise ValueError("no time zone")
        return started, uuid.UUID(run_id)
    except (ValueError, TypeError, AttributeError):  # bad base64, JSON, shape, time or id
        raise ValueError("cursor: not one this API gave; use `next` from an earlier page") from None


def read_router(engine: Engine) -> APIRouter:
    router = APIRouter()

    @router.get("/v1/runs")
    def runs(  # pyright: ignore[reportUnusedFunction]
        limit: Annotated[int, Query(ge=1, le=MAX_LIMIT)] = 100,
        source: str | None = None,
        agent: str | None = None,
        status: str | None = None,
        since: str | None = None,
        until: str | None = None,
        cursor: str | None = None,
    ) -> JSONResponse:
        """The newest runs matching RunFilter's fields, in `find_runs` order, a page at a
        time: `next` is the cursor for the page after this one, null on the last page."""
        now = datetime.now(UTC)
        try:
            where = RunFilter(
                source=filter_text(source, "source") or None,
                agent=filter_text(agent, "agent") or None,
                status=_state(status),
                since=filter_time(since, now, "since"),
                until=filter_time(until, now, "until"),
                limit=limit + 1,  # one more than asked: whether a next page exists
            )
            after = _position(cursor) if cursor else None
        except ValueError as error:
            return JSONResponse({"error": str(error)}, status_code=400)
        with readonly_session(engine) as session:
            summaries = find_runs(session, where, now, after=after)
            page = summaries[:limit]
            labels = _labels(session, [s.run.id for s in page])
            rows = [_row(run_row(s, labels[s.run.id])) for s in page]
            following = _cursor(page[-1].run) if len(summaries) > limit else None
        return _answer({"runs": rows, "next": following})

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
