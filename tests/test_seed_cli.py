"""`afr seed`: load the demo seed only into an empty store (#30, docs/designs/quickstart.md §1)."""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, create_engine, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session
from typer.testing import CliRunner

from flight_recorder.cli import app
from flight_recorder.ingest.app import create_app
from flight_recorder.redact import Redactor
from flight_recorder.store.db import upgrade
from flight_recorder.store.models import Run, Span
from flight_recorder.store.write import RunIn, record_run

pytestmark = pytest.mark.db

runner = CliRunner()
ROOT = Path(__file__).resolve().parents[1]
SEED = json.loads((ROOT / "demo" / "seed.json").read_text(encoding="utf-8"))
REDACTOR = Redactor(b"test-key-0123456789abcdef0123456789abcdef")
PLANTED = "PLANTED-seed-text-7f3a"
URL = "http://127.0.0.1:8080"


def small_seed() -> dict[str, Any]:
    """The claude-code run (the seed's first) and two issue-triager runs."""
    return {**SEED, "runs": copy.deepcopy(SEED["runs"][:3])}


def write(tmp_path: Path, seed: Any, name: str = "seed.json") -> Path:
    path = tmp_path / name
    path.write_text(json.dumps(seed), encoding="utf-8")
    return path


@pytest.fixture
def url(make_database: Callable[[], str]) -> str:
    url = make_database()
    upgrade(url)
    return url


@pytest.fixture
def engine(url: str) -> Any:
    engine = create_engine(url)
    yield engine
    engine.dispose()


@pytest.fixture
def seed_cli(url: str, clean_env: pytest.MonkeyPatch, tmp_path: Path) -> Callable[..., Any]:
    clean_env.setenv("AFR_DATABASE_URL", url)
    clean_env.setenv("AFR_HOME", str(tmp_path / "home"))
    clean_env.delenv("K_SERVICE", raising=False)

    def invoke(path: Path) -> Any:
        return runner.invoke(app, ["seed", str(path)])

    return invoke


def snapshot(engine: Engine) -> tuple[list[Any], list[Any]]:
    with Session(engine) as session:
        runs = sorted(session.execute(select(Run.id, Run.updated_at)).all())
        spans = sorted(session.execute(select(Span.id, Span.updated_at)).all())
    return runs, spans


def mine(engine: Engine, external_id: str = "mine") -> None:
    from datetime import UTC, datetime

    at = datetime(2026, 12, 1, tzinfo=UTC)
    with Session(engine) as session, session.begin():
        record_run(
            session,
            RunIn(source="otel", external_id=external_id, name="mine", status="ok",
                  started_at=at, ended_at=at),
            [],
            redactor=REDACTOR,
        )  # fmt: skip


# --- loading -------------------------------------------------------------------------------


def test_an_empty_store_gets_the_seed(
    seed_cli: Callable[..., Any], tmp_path: Path, engine: Engine
) -> None:
    path = write(tmp_path, small_seed())
    result = seed_cli(path)
    assert result.exit_code == 0, result.output
    assert result.stdout.strip() == (
        f"Loaded 3 runs (2 issue-triager, 1 claude-code) from {path}. Open {URL}"
    )
    with Session(engine) as session:
        keys = {tuple(row) for row in session.execute(select(Run.source, Run.external_id))}
    assert keys == {(r["run"]["source"], r["run"]["external_id"]) for r in small_seed()["runs"]}


def test_the_committed_seed_loads_and_the_read_api_lists_every_run(
    seed_cli: Callable[..., Any], engine: Engine
) -> None:
    result = seed_cli(ROOT / "demo" / "seed.json")
    assert result.exit_code == 0, result.output
    assert f"Loaded {len(SEED['runs'])} runs" in result.stdout
    api = TestClient(create_app(engine, REDACTOR, auth=None), base_url="http://127.0.0.1:4318")
    listed = api.get("/v1/runs", params={"limit": 100}).json()["runs"]
    assert sorted(r["external_id"] for r in listed) == sorted(
        r["run"]["external_id"] for r in SEED["runs"]
    )


def test_counts_are_by_agent_or_source_highest_first_then_by_name(
    seed_cli: Callable[..., Any], tmp_path: Path
) -> None:
    seed = small_seed()
    seed["runs"][1]["run"]["agent"] = None  # counted under its source, otel
    seed["runs"][2]["run"]["agent"] = "b-agent"
    extra = copy.deepcopy(seed["runs"][2])
    extra["run"]["external_id"] = "extra"
    extra["run"]["agent"] = "a-agent"
    seed["runs"].append(extra)
    out = seed_cli(write(tmp_path, seed)).stdout
    assert "Loaded 4 runs (1 a-agent, 1 b-agent, 1 claude-code, 1 otel)" in out


# --- already loaded ------------------------------------------------------------------------


@pytest.mark.parametrize("others", [False, True], ids=["the seed only", "the seed and more"])
def test_a_second_run_reports_already_loaded_and_writes_nothing(
    seed_cli: Callable[..., Any], tmp_path: Path, engine: Engine, others: bool
) -> None:
    path = write(tmp_path, small_seed())
    assert seed_cli(path).exit_code == 0
    if others:
        mine(engine)  # the owner's case: every seed run, plus runs of their own
    before = snapshot(engine)
    again = seed_cli(path)
    assert again.exit_code == 0, again.output
    assert again.stdout.strip() == (
        f"The seed is already loaded: 3 runs (2 issue-triager, 1 claude-code). Open {URL}"
    )
    assert snapshot(engine) == before


# --- refused -------------------------------------------------------------------------------


@pytest.mark.parametrize("partial", [False, True], ids=["other runs", "part of the seed"])
def test_a_store_that_is_not_empty_and_lacks_seed_runs_is_refused(
    seed_cli: Callable[..., Any], tmp_path: Path, engine: Engine, partial: bool
) -> None:
    if partial:
        seed_cli(write(tmp_path, {**SEED, "runs": SEED["runs"][:1]}, "part.json"))
    else:
        mine(engine)
        mine(engine, "mine-2")
    before = snapshot(engine)
    result = seed_cli(write(tmp_path, small_seed()))
    assert result.exit_code == 1
    assert result.stdout == ""
    held = 1 if partial else 2
    assert f"the store holds {held} run" in result.stderr
    assert "loads only into an empty store" in result.stderr
    for line in (
        "docker compose down\n",
        "docker compose -p afr-demo up -d --build",
        "docker compose -p afr-demo run --rm --build seed",
        "docker compose down -v",
        "redaction key",
    ):
        assert line in result.stderr
    assert snapshot(engine) == before


# --- the seed file -------------------------------------------------------------------------


def planted(seed: dict[str, Any]) -> dict[str, Any]:
    seed["runs"][0]["run"]["name"] = PLANTED
    return seed


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (None, "error: no seed file at"),
        (b"\xff\xfe" + PLANTED.encode(), "is not a JSON seed file"),
        (f'{{"runs": [ "{PLANTED}" '.encode(), "is not a JSON seed file"),
        (json.dumps(planted({**small_seed(), "schema_version": 9})).encode(),
         "error: seed schema_version 9, expected 1"),
        (json.dumps({"schema_version": 1, "runs": [], "note": PLANTED}).encode(),
         "holds no runs"),
        (json.dumps(planted({**small_seed(), "runs": small_seed()["runs"] * 2})).encode(),
         "error: seed entry 4 has a duplicate or missing key"),
    ],
    ids=["missing", "not utf-8", "not json", "schema", "no runs", "duplicate"],
)  # fmt: skip
def test_a_bad_seed_file_is_named_without_its_content(
    seed_cli: Callable[..., Any],
    tmp_path: Path,
    engine: Engine,
    content: bytes | None,
    message: str,
) -> None:
    path = tmp_path / "seed.json"
    if content is not None:
        path.write_bytes(content)
    result = seed_cli(path)
    assert result.exit_code == 1
    assert message in result.stderr
    assert PLANTED not in result.output
    assert snapshot(engine) == ([], [])


def test_a_seed_over_the_size_cap_is_refused_before_it_is_read(
    seed_cli: Callable[..., Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import flight_recorder.demo as demo

    path = write(tmp_path, small_seed())
    monkeypatch.setattr(demo, "MAX_SEED_BYTES", path.stat().st_size - 1)
    monkeypatch.setattr(Path, "read_bytes", lambda _self: pytest.fail("read past the cap"))
    result = seed_cli(path)
    assert result.exit_code == 1
    assert f"error: {path} is over" in result.stderr


@pytest.mark.parametrize(
    ("break_entry", "kind"),
    [
        (lambda run: run["run"].pop("agent"), "KeyError"),
        (lambda run: run["run"].update(started_at=PLANTED), "ValueError"),
        (lambda run: run["spans"][0].update(kind=PLANTED), "ValidationError"),
    ],
    ids=["missing field", "bad timestamp", "invalid span"],
)
def test_a_malformed_entry_rolls_the_whole_load_back(
    seed_cli: Callable[..., Any],
    tmp_path: Path,
    engine: Engine,
    break_entry: Callable[[dict[str, Any]], Any],
    kind: str,
) -> None:
    seed = small_seed()
    break_entry(seed["runs"][2])  # the first two load before it fails
    result = seed_cli(write(tmp_path, seed))
    assert result.exit_code == 1
    assert f"error: seed entry 3 is malformed ({kind})" in result.stderr
    assert PLANTED not in result.output
    assert snapshot(engine) == ([], [])


def test_losing_the_store_during_the_load_rolls_back_and_exits_2(
    seed_cli: Callable[..., Any], tmp_path: Path, engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    import flight_recorder.demo as demo

    real = demo.record_run
    calls: list[int] = []

    def flaky(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        if len(calls) == 3:
            raise OperationalError("INSERT", {}, Exception("server closed the connection"))
        return real(*args, **kwargs)

    monkeypatch.setattr(demo, "record_run", flaky)
    result = seed_cli(write(tmp_path, small_seed()))
    assert result.exit_code == 2
    assert "can't reach the run store" in result.stderr
    assert snapshot(engine) == ([], [])


# --- where it runs -------------------------------------------------------------------------


def test_it_is_refused_on_cloud_run(
    seed_cli: Callable[..., Any], tmp_path: Path, engine: Engine, clean_env: pytest.MonkeyPatch
) -> None:
    clean_env.setenv("K_SERVICE", "afr-api")
    result = seed_cli(write(tmp_path, small_seed()))
    assert result.exit_code == 2
    assert "refused on Cloud Run" in result.stderr
    assert snapshot(engine) == ([], [])


def test_a_store_behind_its_migrations_exits_2(
    make_database: Callable[[], str], clean_env: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    old = make_database()
    upgrade(old, "0001")
    clean_env.setenv("AFR_DATABASE_URL", old)
    clean_env.setenv("AFR_HOME", str(tmp_path / "home"))
    result = runner.invoke(app, ["seed", str(write(tmp_path, small_seed()))])
    assert result.exit_code == 2
    assert "afr db upgrade" in result.stderr


def test_a_redaction_key_it_cannot_use_exits_2(
    seed_cli: Callable[..., Any], tmp_path: Path, engine: Engine, clean_env: pytest.MonkeyPatch
) -> None:
    clean_env.setenv("AFR_REDACTION_KEY", "too-short")
    result = seed_cli(write(tmp_path, small_seed()))
    assert result.exit_code == 2
    assert "error:" in result.stderr
    assert snapshot(engine) == ([], [])
