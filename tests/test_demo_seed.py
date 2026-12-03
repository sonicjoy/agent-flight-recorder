"""The demo seed: export, load through record_run, and the drift check (#29, design §3)."""

from __future__ import annotations

import importlib.util
import json
import uuid
from collections.abc import Callable, Generator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from random import Random
from types import ModuleType, SimpleNamespace
from typing import Any, cast

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from typer.testing import CliRunner

from flight_recorder.demo import (
    MAX_SEED_BYTES,
    SeedError,
    dumps,
    export_entry,
    load_seed,
    seed_document,
    seed_keys,
    seed_state,
)
from flight_recorder.payloads import SEND_DEPTH
from flight_recorder.redact import Redactor
from flight_recorder.store.db import upgrade
from flight_recorder.store.labels import add_label
from flight_recorder.store.models import Label, Run, Span
from flight_recorder.store.write import RunIn, Source, SpanIn, record_run

pytestmark = pytest.mark.db

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "demo_seed.py"
SEED = ROOT / "demo" / "seed.json"
REDACTOR = Redactor(b"test-key-0123456789abcdef0123456789abcdef")
T0 = datetime(2026, 11, 12, 9, 0, tzinfo=UTC)
NOW = T0 + timedelta(days=1)
MODEL = "anthropic:claude-opus-5-5"  # has fast-mode prices
runner = CliRunner()


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("demo_seed_script", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def record(session: Session, external_id: str, *, minute: int = 0, ended: bool = True) -> uuid.UUID:
    at = T0 + timedelta(minutes=minute)
    end = at + timedelta(seconds=9) if ended else None
    spans = [
        SpanIn(external_id=f"{external_id}-root", kind="agent", name="triage", started_at=at,
               ended_at=end, status="ok", input="Triage issue #3", output="labels: ui"),
        SpanIn(external_id=f"{external_id}-llm", parent_external_id=f"{external_id}-root",
               kind="llm", name="chat", model=MODEL, started_at=at + timedelta(seconds=1),
               ended_at=at + timedelta(seconds=4), status="ok", input_tokens=2000,
               output_tokens=300, cache_read_tokens=1500, cache_write_5m_tokens=100, fast=True,
               input={"messages": ["Triage issue #3"]}, output="labels: ui",
               attributes={"host.name": "laptop"}),
        SpanIn(external_id=f"{external_id}-tool", parent_external_id=f"{external_id}-root",
               kind="tool", name="search_issues", started_at=at + timedelta(seconds=5),
               ended_at=at + timedelta(seconds=6), status="error", error="TimeoutError: 30s",
               input={"q": "duplicate"}, output=None),
        SpanIn(external_id=f"{external_id}-mystery", parent_external_id=f"{external_id}-root",
               kind="llm", name="chat", model="acme:unknown-model",
               started_at=at + timedelta(seconds=7), ended_at=at + timedelta(seconds=8),
               input_tokens=10, output_tokens=2),
    ]  # fmt: skip
    run = RunIn(source="otel", external_id=external_id, agent="issue-triager",
                name=f"triage {external_id}", status="ok", started_at=at, ended_at=end,
                attributes={"triager.grade": "wrong", "triager.grade.labels": "wrong",
                            "cwd": "C:\\afr-demo", "host.name": "laptop"})  # fmt: skip
    return record_run(session, run, spans, redactor=REDACTOR)


def labelled(session: Session, run_id: uuid.UUID) -> None:
    add_label(session, run_id, "wrong-label", "my own note", author="owner", redactor=REDACTOR)
    tool = session.scalar(select(Span.id).where(Span.run_id == run_id, Span.kind == "tool"))
    add_label(session, run_id, "tool-timeout", None, author="owner", redactor=REDACTOR,
              span_id=tool)  # fmt: skip
    session.add(Label(run_id=run_id, failure_mode="extra-label", source="judge", author="judge"))
    session.flush()


def comparable(entry: dict[str, Any]) -> dict[str, Any]:
    """An entry with generated ids replaced by the spans' own ids, which a load keeps."""
    by_id = {s["id"]: s["external_id"] for s in entry["spans"]}
    spans = [
        s | {"id": s["external_id"], "parent_id": by_id.get(s["parent_id"])} for s in entry["spans"]
    ]
    return entry | {"run": entry["run"] | {"id": None}, "spans": spans}


def run_of(session: Session, run_id: uuid.UUID) -> Run:
    run = session.get(Run, run_id)
    assert run is not None
    return run


# --- export --------------------------------------------------------------------------------


def test_an_entry_has_the_published_run_and_what_a_load_needs(session: Session) -> None:
    run_id = record(session, "t1")
    labelled(session, run_id)
    entry = export_entry(session, run_of(session, run_id), NOW)

    assert entry["run"]["grades"] == {"triager.grade": "wrong", "triager.grade.labels": "wrong"}
    assert entry["run"]["failure_modes"] == [
        {"failure_mode": "tool-timeout", "source": "human"},
        {"failure_mode": "wrong-label", "source": "human"},
    ]  # the judge's label is left out
    assert entry["labels"] == [
        {"failure_mode": "tool-timeout", "source": "human", "span_external_id": "t1-tool"},
        {"failure_mode": "wrong-label", "source": "human", "span_external_id": None},
    ]
    spans = {s["external_id"]: s for s in entry["spans"]}
    assert [s["external_id"] for s in entry["spans"]] == [
        "t1-root",
        "t1-llm",
        "t1-tool",
        "t1-mystery",
    ]
    assert spans["t1-llm"]["parent_external_id"] == "t1-root"
    assert spans["t1-llm"]["usage"] == {
        "cache_read_tokens": 1500, "cache_write_5m_tokens": 100, "fast": True,
    }  # fmt: skip
    assert spans["t1-llm"]["input"] == {"messages": ["Triage issue #3"]}
    assert spans["t1-mystery"]["unpriced"] is True
    assert entry["run"]["unpriced"] is True
    text = json.dumps(entry)
    for private in ("laptop", "my own note", "owner", "C:\\\\afr-demo"):
        assert private not in text, private


def test_export_reprices_so_the_seed_has_what_a_load_gives_today(session: Session) -> None:
    run_id = record(session, "t1")
    llm = session.scalars(select(Span).where(Span.run_id == run_id, Span.kind == "llm",
                                             Span.model == MODEL)).one()  # fmt: skip
    priced_at_ingest = llm.cost_usd
    assert priced_at_ingest is not None
    llm.cost_usd = None  # as if priced with an older pricing.yaml
    mystery = session.scalars(select(Span).where(Span.run_id == run_id,
                                                 Span.model != MODEL)).one()  # fmt: skip
    mystery.model = MODEL  # its model is in pricing.yaml now
    session.flush()
    entry = export_entry(session, run_of(session, run_id), NOW)
    spans = {s["external_id"]: s for s in entry["spans"]}
    assert spans["t1-llm"]["cost_usd"] == str(priced_at_ingest)
    assert spans["t1-mystery"]["unpriced"] is False
    assert entry["run"]["unpriced"] is False  # the store still says unpriced; today's prices don't
    assert entry["run"]["cost_usd"] == str(
        priced_at_ingest + Decimal(spans["t1-mystery"]["cost_usd"])
    )
    assert spans["t1-llm"]["unpriced"] is False


def test_an_open_run_is_refused(session: Session) -> None:
    run_id = record(session, "open", ended=False)
    with pytest.raises(SeedError, match="still open"):
        export_entry(session, run_of(session, run_id), NOW)


def test_the_document_holds_runs_newest_first_and_says_its_version(session: Session) -> None:
    early = export_entry(session, run_of(session, record(session, "early", minute=1)), NOW)
    late = export_entry(session, run_of(session, record(session, "late", minute=5)), NOW)
    document = seed_document([early, late], NOW)
    assert [e["run"]["external_id"] for e in document["runs"]] == ["late", "early"]
    assert (document["schema_version"], document["exported_at"]) == (1, NOW.isoformat())
    assert dumps(document).endswith("}\n")


# --- load and the drift check ------------------------------------------------------------


def test_a_seed_loads_through_record_run_into_the_runs_it_describes(
    session: Session, make_database: Callable[[], str]
) -> None:
    run_id = record(session, "t1")
    labelled(session, run_id)
    document = json.loads(
        dumps(seed_document([export_entry(session, run_of(session, run_id), NOW)], NOW))
    )

    url = make_database()  # an empty store, as #30's `afr seed` gets
    upgrade(url)
    engine = create_engine(url)
    try:
        with Session(engine) as fresh, fresh.begin():
            (loaded,) = load_seed(fresh, document, REDACTOR)
            again = export_entry(fresh, run_of(fresh, loaded), NOW)
    finally:
        engine.dispose()
    assert comparable(again) == comparable(document["runs"][0])


def test_a_seed_of_another_version_is_refused(session: Session) -> None:
    with pytest.raises(SeedError, match="version"):
        load_seed(session, {"schema_version": 2, "runs": []}, REDACTOR)


def test_the_committed_seed_still_loads_into_what_it_describes(
    make_database: Callable[[], str],
) -> None:
    document = json.loads(SEED.read_text(encoding="utf-8"))
    frozen = datetime.fromisoformat(document["exported_at"])
    url = make_database()
    upgrade(url)
    engine = create_engine(url)
    try:
        with Session(engine) as fresh, fresh.begin():
            loaded = load_seed(fresh, document, REDACTOR)
            again = [export_entry(fresh, run_of(fresh, i), frozen) for i in loaded]
    finally:
        engine.dispose()
    assert [comparable(e) for e in again] == [comparable(e) for e in document["runs"]]
    seed_document(document["runs"], frozen)  # raises if a run is in it twice
    assert len(SEED.read_bytes()) <= MAX_SEED_BYTES


# --- the export script ---------------------------------------------------------------------


@pytest.fixture
def store(make_database: Callable[[], str]) -> Generator[str]:
    url = make_database()
    upgrade(url)
    engine = create_engine(url)
    with Session(engine) as session, session.begin():
        labelled(session, record(session, "t1", minute=1))
        record(session, "t2", minute=2)
        record(session, "open", minute=3, ended=False)
    yield url
    engine.dispose()


@pytest.fixture
def cli(store: str, clean_env: pytest.MonkeyPatch, tmp_path: Path) -> Callable[..., Any]:
    clean_env.chdir(tmp_path)
    clean_env.setenv("AFR_HOME", str(tmp_path / "home"))
    clean_env.setenv("AFR_DATABASE_URL", store)
    script = load_script()
    (tmp_path / "demo").mkdir()

    def invoke(*args: str) -> Any:
        return runner.invoke(script.app, list(args))

    return invoke


def test_export_writes_the_seed(cli: Callable[..., Any], tmp_path: Path) -> None:
    (tmp_path / "demo" / ".denylist").write_text("Ada Lovelace\n", encoding="utf-8")
    result = cli("export", "--run", "t1", "--run", "t2")
    assert result.exit_code == 0, result.output
    document = json.loads((tmp_path / "demo" / "seed.json").read_text(encoding="utf-8"))
    assert [e["run"]["external_id"] for e in document["runs"]] == ["t2", "t1"]
    assert "t1:" in result.output and "bytes" in result.output  # each run's size


def test_export_refuses_without_a_denylist(cli: Callable[..., Any], tmp_path: Path) -> None:
    result = cli("export", "--run", "t1")
    assert result.exit_code == 2
    assert ".denylist" in result.output
    assert not (tmp_path / "demo" / "seed.json").exists()


def test_export_refuses_an_empty_denylist(cli: Callable[..., Any], tmp_path: Path) -> None:
    (tmp_path / "demo" / ".denylist").write_text("\n  \n", encoding="utf-8")
    result = cli("export", "--run", "t1")
    assert result.exit_code == 2
    assert "is empty" in result.output
    assert not (tmp_path / "demo" / "seed.json").exists()


def test_export_refuses_an_open_run(cli: Callable[..., Any], tmp_path: Path) -> None:
    (tmp_path / "demo" / ".denylist").write_text("Ada Lovelace\n", encoding="utf-8")
    result = cli("export", "--run", "t1", "--run", "open")
    assert result.exit_code == 2
    assert "still open" in result.output
    assert not (tmp_path / "demo" / "seed.json").exists()


def test_export_refuses_a_leak_and_names_where_not_what(
    cli: Callable[..., Any], tmp_path: Path
) -> None:
    (tmp_path / "demo" / ".denylist").write_text("Triage issue\n", encoding="utf-8")
    result = cli("export", "--run", "t1")
    assert result.exit_code == 2
    assert "denylist entry" in result.output
    assert "Triage issue" not in result.output
    assert not (tmp_path / "demo" / "seed.json").exists()


def test_export_refuses_a_seed_over_the_size_cap(
    cli: Callable[..., Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import flight_recorder.demo as demo

    (tmp_path / "demo" / ".denylist").write_text("Ada Lovelace\n", encoding="utf-8")
    monkeypatch.setattr(demo, "MAX_SEED_BYTES", 100)
    result = cli("export", "--run", "t1")
    assert result.exit_code == 2
    assert "over the" in result.output
    assert not (tmp_path / "demo" / "seed.json").exists()


def test_export_refuses_an_unknown_run(cli: Callable[..., Any], tmp_path: Path) -> None:
    (tmp_path / "demo" / ".denylist").write_text("Ada Lovelace\n", encoding="utf-8")
    result = cli("export", "--run", "nope")
    assert result.exit_code == 2
    assert "nope" in result.output


def test_a_run_twice_is_refused(session: Session) -> None:
    entry = export_entry(session, run_of(session, record(session, "t1")), NOW)
    with pytest.raises(SeedError, match="twice"):
        seed_document([entry, entry], NOW)


def test_a_body_too_deep_to_publish_is_refused(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    import flight_recorder.demo as demo
    from flight_recorder.store.read import SpanContent

    deep: Any = "bottom"
    for _ in range(SEND_DEPTH + 1):  # one past the limit
        deep = [deep]
    monkeypatch.setattr(demo, "span_content", lambda _session, _id: SpanContent(deep, None))
    run_id = record(session, "t1")
    with pytest.raises(SeedError, match=r"run t1: span \S+ is nested too deeply"):
        export_entry(session, run_of(session, run_id), NOW)


def test_export_names_the_run_too_deep_to_publish(
    cli: Callable[..., Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import flight_recorder.demo as demo
    from flight_recorder.store.read import SpanContent

    deep: Any = "bottom"
    for _ in range(SEND_DEPTH + 1):
        deep = [deep]
    monkeypatch.setattr(demo, "span_content", lambda _session, _id: SpanContent(deep, None))
    (tmp_path / "demo" / ".denylist").write_text("Ada Lovelace\n", encoding="utf-8")
    result = cli("export", "--run", "t1")
    assert result.exit_code == 2, result.output  # a refusal, not a traceback
    assert "t1" in result.output
    assert "nested too deeply" in result.output
    assert not (tmp_path / "demo" / "seed.json").exists()


def test_export_refuses_a_run_named_twice(cli: Callable[..., Any], tmp_path: Path) -> None:
    (tmp_path / "demo" / ".denylist").write_text("Ada Lovelace\n", encoding="utf-8")
    result = cli("export", "--run", "t1", "--run", "t1")
    assert result.exit_code == 2
    assert "twice" in result.output
    assert not (tmp_path / "demo" / "seed.json").exists()


def test_export_writes_the_exporters_home_as_a_placeholder(
    cli: Callable[..., Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch, store: str
) -> None:
    engine = create_engine(store)
    with Session(engine) as session, session.begin():
        at = T0 + timedelta(minutes=9)
        span = SpanIn(external_id="h-root", kind="tool", name="Bash", started_at=at,
                      ended_at=at + timedelta(seconds=1), status="error",
                      error=r"C:\Users\Ada\python.exe: No module named pytest",
                      input={"cwd": "C:/Users/Ada/repo"}, output=None)  # fmt: skip
        run = RunIn(source="otel", external_id="h1", agent="claude-code", name="home",
                    status="error", started_at=at, ended_at=at + timedelta(seconds=1))  # fmt: skip
        record_run(session, run, [span], redactor=REDACTOR)
    engine.dispose()
    monkeypatch.setattr(Path, "home", classmethod(lambda _cls: Path(r"C:\Users\Ada")))
    (tmp_path / "demo" / ".denylist").write_text("Ada Lovelace\n", encoding="utf-8")
    result = cli("export", "--run", "h1")
    assert result.exit_code == 0, result.output
    text = (tmp_path / "demo" / "seed.json").read_text(encoding="utf-8")
    assert "Users" not in text
    (written,) = json.loads(text)["runs"][0]["spans"]
    assert written["error"] == r"<home>\python.exe: No module named pytest"
    assert written["input"] == {"cwd": "<home>/repo"}


def test_dumps_names_a_value_its_encoder_cannot_write(monkeypatch: pytest.MonkeyPatch) -> None:
    """The backstop under `export_entry`'s depth check: whatever depth this machine's
    encoder gives up at, the writer refuses by name instead of a traceback."""
    import flight_recorder.demo as demo

    def overflow(*_args: Any, **_kwargs: Any) -> str:
        raise RecursionError

    monkeypatch.setattr(demo, "json", SimpleNamespace(dumps=overflow))
    with pytest.raises(SeedError, match="nested too deeply"):
        dumps({"runs": []})


def test_a_body_at_the_depth_limit_is_published(
    session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    import flight_recorder.demo as demo
    from flight_recorder.store.read import SpanContent

    deep: Any = "bottom"
    for _ in range(SEND_DEPTH):
        deep = {"a": deep}
    monkeypatch.setattr(demo, "span_content", lambda _session, _id: SpanContent(deep, None))
    run_id = record(session, "t1")
    entry = export_entry(session, run_of(session, run_id), NOW)
    assert entry["spans"][0]["input"] == deep
    # every later step of the export, at the depth it allows (the redactor uses two
    # frames per dict level, so this is the shape nearest the recursion limit)
    seed = demo.without_home(seed_document([entry], NOW), r"C:\Users\Ada")
    assert demo.find_unredacted(seed, REDACTOR) == []
    assert json.loads(dumps(seed))["runs"][0]["spans"][0]["input"] == deep


def test_a_grade_too_deep_to_publish_is_refused(session: Session) -> None:
    deep: Any = "right"
    for _ in range(SEND_DEPTH + 1):
        deep = {"a": deep}
    run = run_of(session, record(session, "t1"))
    run.attributes = {**run.attributes, "triage.grade": deep}
    session.flush()
    with pytest.raises(SeedError, match="run t1: a grade is nested too deeply"):
        export_entry(session, run, NOW)


# --- the store rule (#30, docs/designs/quickstart.md §1) ----------------------------------


def seed_of(*keys: tuple[str, str]) -> dict[str, Any]:
    runs = [{"run": {"source": s, "external_id": e}} for s, e in keys]
    return {"schema_version": 1, "runs": runs}


def plain(session: Session, source: str, external_id: str) -> uuid.UUID:
    run = RunIn(source=cast(Source, source), external_id=external_id, name=external_id, status="ok",
                started_at=T0, ended_at=T0 + timedelta(seconds=1))  # fmt: skip
    return record_run(session, run, [], redactor=REDACTOR)


SEED_KEYS = frozenset({("otel", "a"), ("otel", "b"), ("claude_code", "a")})


def test_seed_keys_are_the_runs_source_and_external_id() -> None:
    assert seed_keys(seed_of(*SEED_KEYS)) == SEED_KEYS


@pytest.mark.parametrize(
    ("seed", "message"),
    [
        ({"schema_version": 1, "runs": []}, "holds no runs"),
        ({"schema_version": 1}, "holds no runs"),
        (seed_of(("otel", "a"), ("otel", "b"), ("otel", "a")), "seed entry 3 has a duplicate"),
        ({"schema_version": 1, "runs": [{"run": {"external_id": "a"}}]}, "seed entry 1 .* missing"),
        ({"schema_version": 1, "runs": [{"run": {"source": "otel"}}]}, "seed entry 1 .* missing"),
        ({"schema_version": 1, "runs": [{"run": {"source": "otel", "external_id": 7}}]},
         "seed entry 1 .* missing"),
        ({"schema_version": 1, "runs": [{}]}, "seed entry 1 .* missing"),
    ],
    ids=["empty", "no runs list", "duplicate", "no source", "no external_id", "not a string",
         "no run"],
)  # fmt: skip
def test_seed_keys_refuses_a_seed_with_no_runs_or_a_bad_key(
    seed: dict[str, Any], message: str
) -> None:
    with pytest.raises(SeedError, match=message):
        seed_keys(seed)


@pytest.mark.parametrize(
    ("present", "state"),
    [
        ([], "empty"),
        ([*SEED_KEYS], "loaded"),
        ([*SEED_KEYS, ("otel", "mine")], "loaded"),  # the owner's store: the seed and more
        ([("otel", "a")], "other"),  # part of the seed
        ([("otel", "mine")], "other"),  # other runs only
        ([("otel", "a"), ("otel", "b"), ("otel", "mine")], "other"),
    ],
    ids=["empty", "the seed", "the seed and more", "part", "others only", "part and others"],
)
def test_seed_state(session: Session, present: list[tuple[str, str]], state: str) -> None:
    for source, external_id in present:
        plain(session, source, external_id)
    assert seed_state(session, SEED_KEYS) == state


def test_seed_state_matches_on_the_pair_not_on_either_half(session: Session) -> None:
    plain(session, "otel", "a")
    plain(session, "otel", "b")
    plain(session, "claude_code", "b")  # claude_code/a is missing, though both halves are here
    assert seed_state(session, SEED_KEYS) == "other"


def test_seed_state_is_the_rule_for_any_store_and_writes_nothing(
    make_database: Callable[[], str],
) -> None:
    """I1 and I2 over generated stores: any subset of a five-run seed plus 0-3 other runs."""
    rng = Random(30)
    keys = [("otel", f"s{i}") for i in range(4)] + [("claude_code", "s0")]
    others = [("otel", "o1"), ("claude_code", "o2"), ("otel", "o3")]
    url = make_database()
    upgrade(url)
    engine = create_engine(url)
    try:
        for _ in range(50):
            present = rng.sample(keys, rng.randint(0, len(keys)))
            present += rng.sample(others, rng.randint(0, len(others)))
            with Session(engine) as store, store.begin():
                for source, external_id in present:
                    plain(store, source, external_id)
                before = sorted(store.execute(select(Run.id, Run.updated_at)).all())
                state = seed_state(store, frozenset(keys))
                after = sorted(store.execute(select(Run.id, Run.updated_at)).all())
                store.rollback()
            expected = (
                "loaded" if set(keys) <= set(present) else "empty" if not present else "other"
            )
            assert state == expected, present
            assert after == before, present
    finally:
        engine.dispose()


def test_load_seed_tells_callers_to_use_afr_seed() -> None:
    assert load_seed.__doc__ is not None
    assert "afr seed" in load_seed.__doc__ and "same keys" in load_seed.__doc__


def test_a_one_run_seed_is_loaded_once_its_run_is_there(session: Session) -> None:
    plain(session, "otel", "only")
    assert seed_state(session, frozenset({("otel", "only")})) == "loaded"
