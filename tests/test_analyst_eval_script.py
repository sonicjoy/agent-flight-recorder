"""`scripts/analyst_eval.py`: build, agreement, accepted (#23, docs/designs/analyst-eval.md)."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import uuid
from collections.abc import Callable, Generator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any, Literal

import pytest
import yaml
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from typer.testing import CliRunner

from flight_recorder.analyst.core import analyse
from flight_recorder.evals.cases import PLACEHOLDER
from flight_recorder.redact import Redactor
from flight_recorder.store.db import upgrade
from flight_recorder.store.labels import add_label
from flight_recorder.store.models import Label, Span
from flight_recorder.store.write import RunIn, SpanIn, record_run

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "analyst_eval.py"
runner = CliRunner()
REDACTOR = Redactor(b"test-key-0123456789abcdef0123456789abcdef")
T0 = datetime(2026, 11, 12, 9, 0, tzinfo=UTC)
TOKEN = "ghp_" + "Z9y8" * 9


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("analyst_eval_script", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


script = load_script()


def graded(decided: list[str], expected: list[str]) -> dict[str, Any]:
    return {"triager.decided.labels": decided, "triager.expected.labels": expected,
            "triager.grade": "wrong"}  # fmt: skip


def _record(session: Session, external_id: str, *, attributes: dict[str, Any] | None = None,
            status: Literal["ok", "error"] = "ok", minute: int = 0,
            agent: str = "issue-triager") -> uuid.UUID:  # fmt: skip
    at = T0 + timedelta(minutes=minute)
    span = SpanIn(external_id=f"root-{external_id}", kind="agent", name="triage", started_at=at,
                  ended_at=at + timedelta(seconds=5), status=status, input="Triage: an issue",
                  error="TimeoutError: 30s" if status == "error" else None,
                  attributes=attributes or {})  # fmt: skip
    return record_run(
        session,
        RunIn(
            source="otel",
            external_id=external_id,
            agent=agent,
            name=external_id,
            status=status,
            started_at=at,
            ended_at=at + timedelta(seconds=5),
            attributes=attributes or {},
        ),
        [span],
        redactor=REDACTOR,
    )


def label(session: Session, run_id: uuid.UUID, *modes: str) -> None:
    for mode in modes:
        add_label(session, run_id, mode, None, author="owner", redactor=REDACTOR)


@pytest.fixture
def store(make_database: Callable[[], str]) -> Generator[tuple[str, dict[str, uuid.UUID]]]:
    url = make_database()
    upgrade(url)
    engine = create_engine(url)
    with Session(engine) as session, session.begin():
        ids = {
            "extra": _record(session, "extra", attributes=graded(["a", "b"], ["a"]), minute=1),
            "missed": _record(session, "missed", attributes=graded(["a"], ["a", "b"]), minute=2),
            "secret": _record(session, "secret", attributes=graded(["a", TOKEN], ["a"]), minute=3),
            "unlabelled": _record(session, "unlabelled", attributes=graded(["c"], []), minute=4),
            "errored": _record(session, "errored", status="error", minute=5),
            "truth": _record(session, "truth", attributes=graded(["d"], ["e"]), minute=6),
        }
        label(session, ids["extra"], "extra-label")
        label(session, ids["missed"], "Label Missed")  # stored with its own spelling and key
        label(session, ids["secret"], "extra-label", "wrong-milestone")  # no milestone item
        label(session, ids["errored"], "tool-timeout")  # not in the table
        label(session, ids["truth"], "extra-label", "bad-real-truth")  # vetoed by selection
        session.add(Label(run_id=ids["unlabelled"], failure_mode="extra-label",
                          source="judge"))  # not a human's: never read  # fmt: skip
        span = session.scalar(select(Span.id).where(Span.run_id == ids["extra"]))
        add_label(session, ids["extra"], "wrong-label", None, author="owner", redactor=REDACTOR,
                  span_id=span)  # a span's label is not the run's: never read  # fmt: skip
    yield url, ids
    engine.dispose()


@pytest.fixture
def cli(clean_env: pytest.MonkeyPatch, tmp_path: Path) -> Callable[..., Any]:
    clean_env.chdir(tmp_path)
    clean_env.setenv("AFR_HOME", str(tmp_path / "home"))
    clean_env.setenv("COLUMNS", "200")

    def invoke(*args: str) -> Any:
        return runner.invoke(script.app, list(args))

    return invoke


def read(path: Path) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


# --- build ---------------------------------------------------------------------------------


@pytest.mark.db
def test_build_writes_the_labelled_runs_items_with_their_hand_modes(
    store: tuple[str, dict[str, uuid.UUID]], cli: Callable[..., Any], clean_env: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:  # fmt: skip
    url, ids = store
    clean_env.setenv("AFR_DATABASE_URL", url)

    result = cli("build")

    assert result.exit_code == 0, result.output
    folder = tmp_path / "evals" / "cases" / "analyst"
    assert sorted(p.name for p in folder.iterdir()) == ["labelled-cut.yaml", "labelled.yaml",
                                                         "suite.yaml"]  # fmt: skip
    assert read(folder / "suite.yaml") == {"agent": "flight_recorder.analyst.core:analyse",
                                           "model": "none"}  # fmt: skip
    case = read(folder / "labelled.yaml")
    runs = {item["run"] for item in case["input"]["items"]}
    assert runs == {str(ids[k]) for k in ("extra", "missed", "secret", "errored")}  # labelled only
    assert case["hand"]["items"] == {
        f"{ids['extra']}#labels": "extra-label",
        f"{ids['missed']}#labels": "missed-label",  # matched by key, in the table's spelling
        f"{ids['secret']}#labels": "extra-label",
    }
    assert case["hand"]["unmatched"] == sorted(
        [{"run": str(ids["secret"]), "mode": "wrong-milestone"},
         {"run": str(ids["errored"]), "mode": "tool-timeout"}],
        key=lambda u: (u["run"], u["mode"]),
    )  # fmt: skip
    assert "unlabelled" not in case and case["input"]["params"] == {
        "model": None, "max_groups": 10, "max_shown": 5}  # fmt: skip
    assert "runs 4, matched items 3, unlabelled items 1, unmatched modes 2" in result.output


@pytest.mark.db
def test_built_cases_expect_what_the_core_returns_and_keep_no_fingerprint(
    store: tuple[str, dict[str, uuid.UUID]], cli: Callable[..., Any], clean_env: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:  # fmt: skip
    clean_env.setenv("AFR_DATABASE_URL", store[0])
    assert cli("build").exit_code == 0
    folder = tmp_path / "evals" / "cases" / "analyst"

    for name, max_groups in (("labelled", 10), ("labelled-cut", script.CUT_GROUPS)):
        text = (folder / f"{name}.yaml").read_text(encoding="utf-8")
        case = yaml.safe_load(text)
        assert TOKEN not in text
        assert [m for m in PLACEHOLDER.finditer(text) if m["fp"]] == []
        assert case["placeholders"] is True  # the secret's placeholder, kept without its print
        assert "unreviewed" not in case
        assert case["input"]["params"]["max_groups"] == max_groups
        output = analyse(case["input"])
        assert case["checks"] == [
            {"type": "equals", "field": "groups", "value": output["groups"]},
            {"type": "equals", "field": "dropped_groups", "value": output["dropped_groups"]},
            {"type": "equals", "field": "dropped_items", "value": output["dropped_items"]},
        ]
    cut = read(folder / "labelled-cut.yaml")
    assert "hand" not in cut and cut["input"]["items"] == case_items(folder)


def case_items(folder: Path) -> list[dict[str, Any]]:
    return read(folder / "labelled.yaml")["input"]["items"]


@pytest.mark.db
def test_the_built_suite_passes_in_the_harness(
    store: tuple[str, dict[str, uuid.UUID]], cli: Callable[..., Any], clean_env: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    from flight_recorder.cli import app

    clean_env.setenv("AFR_DATABASE_URL", store[0])
    assert cli("build").exit_code == 0

    result = runner.invoke(app, ["eval", "run", "--suite", "analyst"])

    assert result.exit_code == 0, result.output
    assert "2/2 passed" in result.output


@pytest.mark.db
def test_a_rebuild_writes_the_same_files(
    store: tuple[str, dict[str, uuid.UUID]], cli: Callable[..., Any], clean_env: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:  # fmt: skip
    clean_env.setenv("AFR_DATABASE_URL", store[0])
    folder = tmp_path / "evals" / "cases" / "analyst"
    assert cli("build").exit_code == 0
    first = {p.name: p.read_bytes() for p in folder.iterdir()}

    assert cli("build").exit_code == 0

    assert {p.name: p.read_bytes() for p in folder.iterdir()} == first


@pytest.mark.db
def test_build_refuses_a_folder_holding_another_agents_suite(
    store: tuple[str, dict[str, uuid.UUID]], cli: Callable[..., Any], clean_env: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:  # fmt: skip
    clean_env.setenv("AFR_DATABASE_URL", store[0])
    folder = tmp_path / "evals" / "cases" / "analyst"
    folder.mkdir(parents=True)
    (folder / "suite.yaml").write_text("agent: flight_recorder.evals.judge:judge\n",
                                       encoding="utf-8")  # fmt: skip

    result = cli("build")

    assert result.exit_code == 2
    assert "not a suite for flight_recorder.analyst.core:analyse" in result.output


@pytest.mark.db
def test_build_with_no_labelled_runs_exits_2(
    make_database: Callable[[], str], cli: Callable[..., Any], clean_env: pytest.MonkeyPatch,
) -> None:  # fmt: skip
    url = make_database()
    upgrade(url)
    clean_env.setenv("AFR_DATABASE_URL", url)

    result = cli("build")

    assert result.exit_code == 2
    assert "no labelled failed runs" in result.output


def test_build_with_a_bad_redaction_key_exits_2(
    cli: Callable[..., Any], clean_env: pytest.MonkeyPatch
) -> None:
    clean_env.setenv("AFR_REDACTION_KEY", "short")

    result = cli("build")

    assert result.exit_code == 2
    assert "redaction key" in result.output


@pytest.mark.db
def test_build_redacts_every_item_id_and_unmatched_mode_before_writing(
    store: tuple[str, dict[str, uuid.UUID]], cli: Callable[..., Any], clean_env: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:  # fmt: skip
    """A field name is a recorded attribute key and a mode is stored as typed: neither has
    been through the redactor, and both reach a committed file."""
    url, ids = store
    clean_env.setenv("AFR_DATABASE_URL", url)
    secret = "sk-ant-" + "a1" * 15  # survives check_mode's lowercasing and joining
    engine = create_engine(url)
    with Session(engine) as session, session.begin():
        label(session, ids["extra"], secret)
    engine.dispose()
    real = script.items_for

    def with_secret_field(*args: Any) -> Any:
        found, empty = real(*args)
        extra = dict(found[0]) | {"id": f"{found[0]['run']}#{secret}"}
        return [*found, extra], empty

    clean_env.setattr(script, "items_for", with_secret_field)

    assert cli("build").exit_code == 0

    for path in (tmp_path / "evals" / "cases" / "analyst").glob("*.yaml"):
        assert secret not in path.read_text(encoding="utf-8"), path.name
    case = read(tmp_path / "evals" / "cases" / "analyst" / "labelled.yaml")
    assert any(u["mode"].startswith("[REDACTED:") for u in case["hand"]["unmatched"])


@pytest.mark.db
def test_build_leaves_signatures_as_the_items_made_them(
    store: tuple[str, dict[str, uuid.UUID]], cli: Callable[..., Any], clean_env: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:  # fmt: skip
    """`token:extra` reads as a secret to whole-text redaction; redacting a signature again
    would merge groups that the case's own checks keep apart."""
    from flight_recorder.cli import app

    clean_env.setenv("AFR_DATABASE_URL", store[0])
    real = script.items_for

    def with_token_fields(*args: Any) -> Any:
        found, empty = real(*args)
        extra = [
            dict(found[0]) | {"id": f"{found[0]['run']}#token", "signature": "token:extra"},
            dict(found[1]) | {"id": f"{found[1]['run']}#token", "signature": "token:wrong"},
        ]
        return [*found, *extra], empty  # fmt: skip

    clean_env.setattr(script, "items_for", with_token_fields)

    assert cli("build").exit_code == 0
    case = read(tmp_path / "evals" / "cases" / "analyst" / "labelled.yaml")
    assert {"token:extra", "token:wrong"} <= {i["signature"] for i in case["input"]["items"]}
    result = runner.invoke(app, ["eval", "run", "--suite", "analyst"])
    assert result.exit_code == 0, result.output
    assert "2/2 passed" in result.output  # with no baseline yet, the exit code alone says little


@pytest.mark.db
def test_build_writes_the_hand_modes_sorted_by_item(
    store: tuple[str, dict[str, uuid.UUID]], cli: Callable[..., Any], clean_env: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:  # fmt: skip
    clean_env.setenv("AFR_DATABASE_URL", store[0])
    assert cli("build").exit_code == 0

    hand = read(tmp_path / "evals" / "cases" / "analyst" / "labelled.yaml")["hand"]["items"]

    assert list(hand) == sorted(hand)


# --- agreement -----------------------------------------------------------------------------


def write_case(root: Path, items: list[tuple[str, str]], hand: dict[str, str],
               unmatched: list[dict[str, str]] | None = None) -> None:  # fmt: skip
    folder = root / "analyst"
    folder.mkdir(parents=True)
    case = {"id": "labelled",
            "input": {"items": [{"id": i, "signature": s} for i, s in items]},
            "hand": {"items": hand, "unmatched": unmatched or []}}  # fmt: skip
    (folder / "labelled.yaml").write_text(yaml.safe_dump(case), encoding="utf-8")


def test_agreement_prints_the_table_the_ari_and_the_counts(
    cli: Callable[..., Any], tmp_path: Path
) -> None:
    write_case(
        tmp_path / "evals" / "cases",
        [("r1#labels", "labels:extra"), ("r2#labels", "labels:extra"),
         ("r3#labels", "labels:wrong"), ("r4#labels", "labels:wrong"),
         ("r5#duplicate_of", "duplicate_of:extra"), ("r6#error", "error:tool:x:y")],
        {"r1#labels": "extra-label", "r2#labels": "extra-label", "r3#labels": "wrong-label",
         "r4#labels": "extra-label", "r5#duplicate_of": "wrong-duplication"},
        [{"run": "r6", "mode": "tool-timeout"}],
    )  # fmt: skip

    result = cli("agreement")

    assert result.exit_code == 0, result.output
    rows = {line.split()[0]: line.split()[1:] for line in result.output.splitlines()
            if line.startswith(("labels:", "duplicate_of:", "error:"))}  # fmt: skip
    header = next(line.split() for line in result.output.splitlines()
                  if line.startswith("signature"))  # fmt: skip
    assert header == ["signature", "extra-label", "wrong-duplication", "wrong-label",
                      "unlabelled"]  # fmt: skip
    assert rows == {"labels:extra": ["2", "-", "-", "-"], "labels:wrong": ["1", "-", "1", "-"],
                    "duplicate_of:extra": ["-", "1", "-", "-"],
                    "error:tool:x:y": ["-", "-", "-", "1"]}  # fmt: skip
    # the 5 matched items: signatures {r1 r2}, {r3 r4}, {r5}; hand {r1 r2 r4}, {r3}, {r5}.
    # Pairs: index 1, expected 2 * 3 / 10 = 0.6, max 2.5, so (1 - 0.6) / (2.5 - 0.6) = 0.21
    assert "ARI 0.21 over 5 matched items" in result.output
    assert "items 6, matched 5, unlabelled 1, unmatched modes 1" in result.output


def test_agreement_prints_n_a_when_the_ari_is_undefined(
    cli: Callable[..., Any], tmp_path: Path
) -> None:
    write_case(tmp_path / "evals" / "cases", [("r1#labels", "labels:extra")],
               {"r1#labels": "extra-label"})  # fmt: skip

    result = cli("agreement")

    assert result.exit_code == 0
    assert "ARI n/a over 1 matched items" in result.output


@pytest.mark.parametrize(
    "text",
    [
        None,
        "not: [a case",
        "id: labelled\ninput: {items: []}\n",
        "id: labelled\ninput: {items: []}\nhand: {items: {r9#labels: x}, unmatched: []}\n",
        "id: labelled\ninput: {items: []}\nhand: {items: {}, unmatched: null}\n",
    ],
)
def test_agreement_on_a_missing_or_damaged_case_exits_2(
    cli: Callable[..., Any], tmp_path: Path, text: str | None
) -> None:
    folder = tmp_path / "evals" / "cases" / "analyst"
    folder.mkdir(parents=True)
    if text is not None:
        (folder / "labelled.yaml").write_text(text, encoding="utf-8")

    result = cli("agreement")

    assert result.exit_code == 2
    assert "error:" in result.output


def test_agreement_reads_the_root_it_is_given(cli: Callable[..., Any], tmp_path: Path) -> None:
    write_case(tmp_path / "elsewhere", [("r1#labels", "labels:extra")], {})

    assert cli("agreement").exit_code == 2
    assert cli("agreement", "--root", str(tmp_path / "elsewhere")).exit_code == 0


# --- accepted ------------------------------------------------------------------------------


def log(folder: Path, name: str, written: list[Path], *, version: str = "1",
        groups: list[dict[str, Any]] | None = None) -> None:  # fmt: skip
    folder.mkdir(parents=True, exist_ok=True)
    record = {"version": version, "params": {},
              "groups": groups if groups is not None else [
                  {"signature": "labels:extra", "name": "Extra label", "cause": "It adds one.",
                   "error": None, "kept": True},
                  {"signature": "milestone:wrong", "name": "milestone:wrong", "cause": None,
                   "error": "the reply broke the rules", "kept": False}],
              "written": [{"path": p.resolve().as_posix(),
                           "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
                          for p in written],
              "skipped": []}  # fmt: skip
    (folder / name).write_text(json.dumps(record), encoding="utf-8")


def test_accepted_counts_unedited_edited_and_deleted_cases_and_lists_the_groups(
    cli: Callable[..., Any], tmp_path: Path
) -> None:
    cases = tmp_path / "evals" / "cases" / "found"
    cases.mkdir(parents=True)
    paths = [cases / f"run-{n}.yaml" for n in range(4)]
    for path in paths:
        path.write_bytes(b"id: x\nchecks: []\n")
    log(tmp_path / "evals" / "analyst-log", "20261128T090000Z.json", paths)
    paths[1].write_bytes(b"id: x\r\nchecks: []\r\n")  # a checkout's line endings: unedited
    paths[2].write_bytes(b"id: x\nchecks: [1]\n")  # edited
    paths[3].unlink()  # deleted

    result = cli("accepted")

    assert result.exit_code == 0, result.output
    assert "labels:extra  kept  Extra label  It adds one." in result.output
    assert "milestone:wrong  not kept  milestone:wrong  -  error: the reply broke the rules" in (
        result.output
    )
    assert "groups kept 1 of 2" in result.output
    assert "cases: unedited 2, edited 1, deleted 1, unedited share 50%" in result.output
    assert f"deleted: {paths[3].resolve().as_posix()}" in result.output
    assert "total: unedited 2, edited 1, deleted 1, unedited share 50%" in result.output


def test_accepted_with_no_logs_says_so(cli: Callable[..., Any]) -> None:
    result = cli("accepted")

    assert result.exit_code == 0
    assert "no logs in evals/analyst-log" in result.output


@pytest.mark.parametrize(
    "damage",
    [
        lambda d: (d / "a.json").write_text(
            '{"version": "1", "groups": [], "written": [{"sha256": "x"}]}', encoding="utf-8"
        ),
        lambda d: (d / "a.json").write_text(
            '{"version": "1", "groups": [], "written": ["x"]}', encoding="utf-8"
        ),
        lambda d: (d / "a.json").write_text(
            '{"version": "1", "groups": [], "written": [{"path": "p", "sha256": []}]}',
            encoding="utf-8",
        ),
        lambda d: (d / "a.json").write_text(
            '{"version": "1", "groups": ["x"], "written": []}', encoding="utf-8"
        ),
        lambda d: (d / "a.json").write_text(
            json.dumps(
                {
                    "version": "1",
                    "groups": [],
                    "written": [{"path": d.resolve().as_posix(), "sha256": "x"}],
                }
            ),
            encoding="utf-8",
        ),
        lambda d: log(d, "a.json", [], version="2"),
        lambda d: (d / "a.json").write_text("{not json", encoding="utf-8"),
        lambda d: (d / "a.json").write_text('{"version": "1", "groups": []}', encoding="utf-8"),
    ],
)
def test_accepted_on_a_damaged_log_exits_2(
    cli: Callable[..., Any], tmp_path: Path, damage: Callable[[Path], Any]
) -> None:
    folder = tmp_path / "evals" / "analyst-log"
    folder.mkdir(parents=True)
    damage(folder)

    result = cli("accepted")

    assert result.exit_code == 2
    assert re.search(r"error: .*analyst-log", result.output)
