"""The read routes (#29, docs/designs/replay-ui.md §2): mounted only without API keys."""

from __future__ import annotations

import base64
import hashlib
import json
import re
import uuid
from collections.abc import Callable, Generator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from random import Random
from typing import Any
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, select
from sqlalchemy.orm import Session

from flight_recorder.ingest.app import create_app
from flight_recorder.ingest.auth import ApiKeys
from flight_recorder.ingest.reads import shown
from flight_recorder.payloads import SEND_DEPTH, TOO_DEEP
from flight_recorder.redact import Redactor
from flight_recorder.store.db import upgrade
from flight_recorder.store.labels import add_label
from flight_recorder.store.models import Run, Span
from flight_recorder.store.published import body, run_row, span_rows
from flight_recorder.store.read import (
    RUN_STATES,
    RunFilter,
    find_runs,
    span_body,
    span_tree,
    summaries_of,
)
from flight_recorder.store.write import RunIn, SpanIn, record_run

pytestmark = pytest.mark.db

REDACTOR = Redactor(b"test-key-0123456789abcdef0123456789abcdef")
T0 = datetime(2026, 11, 12, 9, 0, tzinfo=UTC)
KEY = "afr_" + "k" * 40


def record(session: Session, external_id: str, minute: int) -> uuid.UUID:
    at = T0 + timedelta(minutes=minute)
    spans = [
        SpanIn(external_id="root", kind="agent", name="triage", started_at=at,
               ended_at=at + timedelta(seconds=3), input="Triage issue #3", output="ui"),
        SpanIn(external_id="llm", parent_external_id="root", kind="llm", name="chat",
               model="anthropic:claude-opus-5-5", started_at=at + timedelta(seconds=1),
               ended_at=at + timedelta(seconds=2), input_tokens=100, output_tokens=10,
               input={"messages": ["Triage issue #3"]}, output="labels: ui"),
    ]  # fmt: skip
    run = RunIn(source="otel", external_id=external_id, agent="issue-triager", name=external_id,
                status="ok", started_at=at, ended_at=at + timedelta(seconds=3),
                attributes={"triager.grade": "wrong", "host.name": "laptop"})  # fmt: skip
    return record_run(session, run, spans, redactor=REDACTOR)


@pytest.fixture
def store(make_database: Callable[[], str]) -> Generator[tuple[Engine, dict[str, uuid.UUID]]]:
    url = make_database()
    upgrade(url)
    engine = create_engine(url)
    with Session(engine) as session, session.begin():
        ids = {name: record(session, name, minute) for minute, name in enumerate(["a", "b", "c"])}
        add_label(
            session, ids["b"], "wrong-label", "a private note", author="owner", redactor=REDACTOR
        )
    yield engine, ids
    engine.dispose()


def client(engine: Engine, auth: ApiKeys | None = None, host: str = "127.0.0.1:4318") -> TestClient:
    return TestClient(create_app(engine, REDACTOR, auth=auth), base_url=f"http://{host}")


def first_span(engine: Engine, run_id: uuid.UUID) -> uuid.UUID:
    with Session(engine) as session:
        found = session.scalar(select(Span.id).where(Span.run_id == run_id, Span.kind == "llm"))
    assert found is not None
    return found


def test_the_run_list_is_the_builders_output_newest_first(
    store: tuple[Engine, dict[str, uuid.UUID]],
) -> None:
    engine, _ = store
    response = client(engine).get("/v1/runs?limit=2")
    assert response.status_code == 200
    document = response.json()
    assert document["schema_version"] == 1
    assert [r["external_id"] for r in document["runs"]] == ["c", "b"]
    with Session(engine) as session:
        expected = [
            run_row(s, []) for s in find_runs(session, RunFilter(limit=2), datetime.now(UTC))
        ]
    expected[1]["failure_modes"] = [{"failure_mode": "wrong-label", "source": "human"}]
    assert document["runs"] == expected
    assert "laptop" not in response.text and "private note" not in response.text


def test_the_default_limit_is_100(store: tuple[Engine, dict[str, uuid.UUID]]) -> None:
    engine, _ = store
    assert len(client(engine).get("/v1/runs").json()["runs"]) == 3


def test_a_run_is_its_row_and_its_flat_spans(store: tuple[Engine, dict[str, uuid.UUID]]) -> None:
    engine, ids = store
    response = client(engine).get(f"/v1/runs/{ids['b']}")
    assert response.status_code == 200
    with Session(engine) as session:
        run = session.get(Run, ids["b"])
        assert run is not None
        (summary,) = summaries_of(session, [run], datetime.now(UTC))
        spans = span_rows(span_tree(session, ids["b"]))
    assert response.json()["spans"] == spans
    assert response.json()["run"] == run_row(summary, []) | {
        "failure_modes": response.json()["run"]["failure_modes"]
    }
    assert response.json()["run"]["failure_modes"] == [
        {"failure_mode": "wrong-label", "source": "human"}
    ]


def test_a_span_body_is_the_stored_input_and_output(
    store: tuple[Engine, dict[str, uuid.UUID]],
) -> None:
    engine, ids = store
    span = first_span(engine, ids["a"])
    response = client(engine).get(f"/v1/runs/{ids['a']}/spans/{span}")
    assert response.status_code == 200
    with Session(engine) as session:
        found = span_body(session, ids["a"], span)
    assert found is not None
    assert response.json() == {"schema_version": 1} | body(found)


@pytest.mark.parametrize(
    "path",
    [
        "/v1/runs/00000000-0000-0000-0000-000000000000",
        "/v1/runs/00000000-0000-0000-0000-000000000000/spans/00000000-0000-0000-0000-000000000000",
    ],
)
def test_a_missing_run_or_span_is_404(
    store: tuple[Engine, dict[str, uuid.UUID]], path: str
) -> None:
    engine, _ = store
    assert client(engine).get(path).status_code == 404


def test_a_span_of_another_run_is_404(store: tuple[Engine, dict[str, uuid.UUID]]) -> None:
    engine, ids = store
    span = first_span(engine, ids["a"])
    response = client(engine).get(f"/v1/runs/{ids['b']}/spans/{span}")
    assert response.status_code == 404
    assert "labels: ui" not in response.text


@pytest.mark.parametrize(
    ("path", "field"),
    [
        ("/v1/runs?limit=0", "limit"),
        ("/v1/runs?limit=201", "limit"),
        ("/v1/runs?limit=many", "limit"),
        ("/v1/runs/not-a-uuid", "run_id"),
        ("/v1/runs/00000000-0000-0000-0000-000000000000/spans/nope", "span_id"),
    ],
)
def test_a_malformed_id_or_limit_is_400_naming_the_field(
    store: tuple[Engine, dict[str, uuid.UUID]], path: str, field: str
) -> None:
    engine, _ = store
    response = client(engine).get(path)
    assert response.status_code == 400
    assert field in response.json()["error"]


def test_with_keys_the_read_routes_do_not_exist(
    store: tuple[Engine, dict[str, uuid.UUID]],
) -> None:
    engine, ids = store
    digest = hashlib.sha256(KEY.encode()).hexdigest()
    keyed = client(engine, ApiKeys.parse(f"reader:{digest}"), host="recorder.example.run.app")
    headers = {"Authorization": f"Bearer {KEY}"}
    assert keyed.get("/v1/runs", headers=headers).status_code in (404, 405)
    assert keyed.get(f"/v1/runs/{ids['a']}", headers=headers).status_code == 404
    assert keyed.get("/v1/runs").status_code == 401  # and without a key, refused first


@pytest.mark.parametrize(
    ("host", "status"), [("127.0.0.1:8080", 200), ("evil.example:8080", 421), ("localhost", 200)]
)
def test_without_keys_only_loopback_hosts_may_read(
    store: tuple[Engine, dict[str, uuid.UUID]], host: str, status: int
) -> None:
    engine, _ = store
    assert client(engine, host=host).get("/v1/runs").status_code == status


def test_a_database_that_cant_be_reached_is_503() -> None:
    engine = create_engine(
        "postgresql+psycopg://afr:afr@127.0.0.1:1/afr", connect_args={"connect_timeout": 1}
    )
    response = client(engine).get("/v1/runs")
    assert response.status_code == 503
    assert response.headers["Retry-After"]
    assert "password" not in response.text.lower()


def test_a_body_deeper_than_fastapis_limit_is_sent(make_database: Callable[[], str]) -> None:
    """FastAPI's own serializer stops at about 100 levels; the store keeps far deeper."""
    depth = 150
    url = make_database()
    upgrade(url)
    engine = create_engine(url)
    deep: Any = "bottom"
    for _ in range(depth):
        deep = [deep]
    try:
        with Session(engine) as session, session.begin():
            span = SpanIn(external_id="deep", kind="tool", name="deep", started_at=T0, input=deep)
            run_id = record_run(session, RunIn(source="otel", external_id="deep", started_at=T0),
                                [span], redactor=REDACTOR)  # fmt: skip
        span_id = first_span_of(engine, run_id)
        response = client(engine).get(f"/v1/runs/{run_id}/spans/{span_id}")
        assert response.status_code == 200
        assert response.json()["input"] == deep
    finally:
        engine.dispose()


def first_span_of(engine: Engine, run_id: uuid.UUID) -> uuid.UUID:
    with Session(engine) as session:
        found = session.scalar(select(Span.id).where(Span.run_id == run_id))
    assert found is not None
    return found


def test_a_value_too_deep_to_send_is_named_not_sent() -> None:
    deep: Any = "bottom"
    for _ in range(SEND_DEPTH):
        deep = [deep]
    assert shown(deep) == deep  # at the limit: sent as it is
    assert shown([deep]) == TOO_DEEP  # one past it, on every platform
    assert shown({"a": [1]}) == {"a": [1]}


# --- step 10: filters and cursor paging -------------------------------------------------


def record_at(session: Session, external_id: str, at: datetime, **fields: Any) -> uuid.UUID:
    run = RunIn(source=fields.get("source", "otel"), external_id=external_id,
                agent=fields.get("agent", "issue-triager"), name=external_id,
                status=fields.get("status", "ok"), started_at=at,
                ended_at=at + timedelta(seconds=1))  # fmt: skip
    span = SpanIn(external_id="root", kind="agent", name="run", started_at=at,
                  ended_at=at + timedelta(seconds=1))  # fmt: skip
    return record_run(session, run, [span], redactor=REDACTOR)


def walk(api: TestClient, query: str, limit: int) -> list[str]:
    """Every page of `/v1/runs?<query>` at page size `limit`, following `next`."""
    found: list[str] = []
    cursor = ""
    for _ in range(1000):
        document = api.get(f"/v1/runs?limit={limit}&{query}{cursor}").json()
        found += [r["external_id"] for r in document["runs"]]
        if document["next"] is None:
            return found
        assert len(document["runs"]) == limit
        cursor = f"&cursor={quote(document['next'])}"
    raise AssertionError("paging never ended")


def test_paging_returns_every_run_once_in_list_order_for_any_page_size(
    make_database: Callable[[], str],
) -> None:
    """I1 (tier standard): `next` resumes at `started_at < t OR (started_at = t AND
    id > i)`, so runs sharing a start time are neither repeated nor skipped."""
    random = Random(10)
    micros = [0, 1, 500_000, 999_999]
    arrangements = {
        "shared times": [
            T0 + timedelta(seconds=random.choice([0, 1, 2]), microseconds=random.choice(micros))
            for _ in range(23)
        ],
        "one time": [T0] * 9,
    }
    for name, times in arrangements.items():
        url = make_database()
        upgrade(url)
        engine = create_engine(url)
        with Session(engine) as session, session.begin():
            for n, at in enumerate(times):
                record_at(session, f"{name}-{n}", at)
        api = client(engine)
        everything = [r["external_id"] for r in api.get("/v1/runs?limit=200").json()["runs"]]
        assert sorted(everything) == sorted(f"{name}-{n}" for n in range(len(times)))
        for limit in range(1, len(times) + 2):
            assert walk(api, "", limit) == everything, (name, limit)
        engine.dispose()


@pytest.fixture
def mixed(make_database: Callable[[], str]) -> Generator[Engine]:
    url = make_database()
    upgrade(url)
    engine = create_engine(url)
    with Session(engine) as session, session.begin():
        record_at(session, "ok-1", T0, status="ok")
        record_at(session, "err-1", T0 + timedelta(minutes=1), status="error")
        record_at(session, "ok-2", T0 + timedelta(minutes=2), status="ok")
        record_at(session, "cc", T0 + timedelta(minutes=3), source="claude_code", agent="cc")
    yield engine
    engine.dispose()


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("source=claude_code", ["cc"]),
        ("agent=issue-triager", ["ok-2", "err-1", "ok-1"]),
        ("status=error", ["err-1"]),
        ("status=ok&agent=issue-triager", ["ok-2", "ok-1"]),
        ("since=2026-11-12T09:01:00%2B00:00", ["cc", "ok-2", "err-1"]),
        ("until=2026-11-12T09:01:00%2B00:00", ["ok-1"]),
        ("since=2026-11-12T09:00:30Z&until=2026-11-12T09:02:30Z", ["ok-2", "err-1"]),
        ("since=1w", []),  # relative, as the CLI reads it: the runs are older than a week
        ("until=1w", ["cc", "ok-2", "err-1", "ok-1"]),
        ("agent=&source=", ["cc", "ok-2", "err-1", "ok-1"]),  # empty means no filter
        ("agent=nobody", []),
    ],
)
def test_the_run_list_takes_run_filters_fields(
    mixed: Engine, query: str, expected: list[str]
) -> None:
    document = client(mixed).get(f"/v1/runs?{query}").json()
    assert [r["external_id"] for r in document["runs"]] == expected
    assert document["next"] is None


def test_paging_through_a_filtered_list_gives_exactly_that_list(mixed: Engine) -> None:
    """I2."""
    assert walk(client(mixed), "status=ok", 1) == ["cc", "ok-2", "ok-1"]


def test_next_is_null_when_the_last_page_is_exactly_full(mixed: Engine) -> None:
    api = client(mixed)
    first = api.get("/v1/runs?limit=3").json()
    assert first["next"] is not None
    last = api.get(f"/v1/runs?limit=1&cursor={quote(first['next'])}").json()
    assert [r["external_id"] for r in last["runs"]] == ["ok-1"]
    assert last["next"] is None


@pytest.mark.parametrize(
    ("query", "field"),
    [
        ("status=finished", "status"),
        ("since=yesterday", "since"),
        ("until=2026-13-40", "until"),
        ("since=9999999w", "since"),  # out of range
        ("agent=a%00b", "agent"),
        ("source=a%00b", "source"),
        ("cursor=nonsense", "cursor"),
        ("cursor=WyJ4Il0", "cursor"),  # base64 of a JSON list that isn't a cursor
        ("cursor=WzEsMl0", "cursor"),  # [1, 2]: not a time and an id
    ],
)
def test_a_bad_filter_or_cursor_is_400_naming_it(mixed: Engine, query: str, field: str) -> None:
    response = client(mixed).get(f"/v1/runs?{query}")
    assert response.status_code == 400, response.text
    assert field in response.json()["error"]


def test_a_cursor_whose_time_has_no_zone_is_400(mixed: Engine) -> None:
    """A naive time would be read in the database session's zone: a wrong page, silently."""
    raw = json.dumps(["2026-11-12T09:01:00", str(uuid.uuid4())]).encode()
    cursor = base64.urlsafe_b64encode(raw).decode().rstrip("=")
    response = client(mixed).get(f"/v1/runs?cursor={cursor}")
    assert response.status_code == 400
    assert "cursor" in response.json()["error"]


def test_a_cursor_longer_than_any_the_api_gives_is_400_before_it_is_decoded(
    mixed: Engine,
) -> None:
    """A fixed length, not where `json` runs out of stack: 5000 nested `[` gave a 500."""
    deep = base64.urlsafe_b64encode(b"[" * 5000).decode()
    response = client(mixed).get(f"/v1/runs?cursor={deep}")
    assert response.status_code == 400
    assert "cursor" in response.json()["error"]


def test_the_uis_run_states_are_the_stores() -> None:
    """ui/src/filters.ts keeps its own copy of RUN_STATES; a state added to one only would
    vanish from shared links or be refused by the API."""
    source = (Path(__file__).parents[2] / "ui" / "src" / "filters.ts").read_text(encoding="utf-8")
    found = re.search(r"RUN_STATES = \[([^\]]*)\]", source)
    assert found is not None
    assert sorted(re.findall(r'"([^"]+)"', found[1])) == sorted(RUN_STATES)
