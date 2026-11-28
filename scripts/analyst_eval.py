"""Evaluate the analyst against the hand labels (#23, docs/designs/analyst-eval.md).

    uv run python scripts/analyst_eval.py build       # the analyst suite, from the store
    uv run python scripts/analyst_eval.py agreement   # signature against hand mode
    uv run python scripts/analyst_eval.py accepted    # names, causes and kept cases from
                                                      # your afr analyse logs

`build` reads the store (read-only) and writes evals/cases/analyst/; `agreement` reads only
the committed case; `accepted` reads evals/analyst-log/. None calls a model. Exit codes:
0 printed, 2 an input can't be read or `build` found nothing to write.
"""

from __future__ import annotations

import copy
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, NoReturn, cast

import typer
from sqlalchemy import select

from flight_recorder.analyst.core import VERSION, analyse
from flight_recorder.analyst.items import items_for
from flight_recorder.analyst.select import select_failed
from flight_recorder.analyst.write import LOG_DIR, LOG_VERSION
from flight_recorder.cli import render
from flight_recorder.cli.analyse import MAX_GROUPS, MAX_SHOWN
from flight_recorder.cli.case import DEFAULT_ROOT
from flight_recorder.cli.runs import open_store
from flight_recorder.evals.analyst_eval import MODES, adjusted_rand, match_hand
from flight_recorder.evals.cases import CaseError, dump, kept, load, suite_dir
from flight_recorder.evals.checks import convert
from flight_recorder.evals.judge_suite import write_suite
from flight_recorder.safe_text import strip_fingerprints
from flight_recorder.store.labels import HUMAN, mode_key
from flight_recorder.store.models import Label

AGENT = "issue-triager"
ATTRS = {"triager.grade": ("wrong",)}
CORE = "flight_recorder.analyst.core:analyse"
SUITE = "analyst"
CUT_GROUPS = 3  # fewer than the labelled items' signatures, so the cut is exercised
NOTE = "Built by scripts/analyst_eval.py build from the store; rebuild it rather than edit it."

app = typer.Typer(add_completion=False, no_args_is_help=True)
RootOpt = Annotated[Path, typer.Option(help="Where the suites are.")]


def _fail(message: object) -> NoReturn:
    render.console().print(render.text(f"error: {message}"), soft_wrap=True)
    raise typer.Exit(code=2)


def _say(message: str) -> None:
    render.console().print(render.text(message), soft_wrap=True)


# --- build ---------------------------------------------------------------------------------


def _hand_modes(session: Any, run_ids: list[Any]) -> dict[str, dict[str, str]]:
    """Run id -> mode key -> spelling, for the runs' own human labels (no span labels); on
    each run the earliest spelling of a key wins."""
    rows = session.execute(
        select(Label.run_id, Label.mode_key, Label.failure_mode)
        .where(Label.run_id.in_(run_ids), Label.span_id.is_(None), Label.source == HUMAN)
        .order_by(Label.created_at, Label.id)
    )
    found: dict[str, dict[str, str]] = {}
    for run_id, key, spelling in rows:
        if key:
            found.setdefault(str(run_id), {}).setdefault(key, spelling)
    return found


def _case(name: str, items: list[dict[str, Any]], max_groups: int, redactor: Any,
          hand: dict[str, Any] | None) -> dict[str, Any]:  # fmt: skip
    params = {"model": None, "max_groups": max_groups, "max_shown": MAX_SHOWN}
    core_input = {"version": VERSION, "items": items, "params": params}
    # what the harness will store: redacted, without fingerprints (evals/run.py `_line`)
    output = strip_fingerprints(redactor.redact(convert(analyse(copy.deepcopy(core_input)))).value)
    case: dict[str, Any] = {
        "id": name,
        "note": NOTE,
        "input": core_input,
        "checks": [{"type": "equals", "field": key, "value": output[key]}
                   for key in ("groups", "dropped_groups", "dropped_items")],
    }  # fmt: skip
    if hand is not None:
        case["hand"] = hand
    return kept(case)


def _redacted_id(item_id: str, redactor: Any) -> str:
    run, _, field = item_id.partition("#")
    return f"{run}#{redactor.redact(field).value}"


@app.command()
def build(root: RootOpt = DEFAULT_ROOT) -> None:
    """Write evals/cases/analyst/ from the store's labelled wrong triager runs."""
    from flight_recorder.redact import default_redactor

    try:
        redactor = default_redactor()
    except ValueError as error:  # RedactionKeyError: a bad AFR_REDACTION_KEY
        _fail(f"redaction key: {error}")
    with open_store(readonly=True) as session:
        selection = select_failed(session, AGENT, ATTRS, datetime.now(UTC))
        modes = _hand_modes(session, [f.run.run.id for f in selection.failed])
        labelled = [f for f in selection.failed if modes.get(str(f.run.run.id))]
        if not labelled:
            _fail(f"no labelled failed runs for {AGENT!r}: nothing to build")
        table = {mode_key(session, spelling): (spelling, field)
                 for spelling, field in MODES.items()}  # fmt: skip
        found, _ = items_for(session, labelled, redactor)
    # an id's field part is a recorded attribute key and a mode is stored as typed: both are
    # redacted before they are committed. Signatures and texts are left as items_for made
    # them (safe_signature redacts a signature part by part; whole-text redaction would
    # read `token:extra` as a secret and merge groups the checks keep apart)
    items = [item | {"id": _redacted_id(item["id"], redactor)} for item in found]
    hand, unmatched, unlabelled = match_hand([i["id"] for i in items], modes, table)
    unmatched = [u | {"mode": str(redactor.redact(u["mode"]).value)} for u in unmatched]
    files = {
        "suite.yaml": dump({"agent": CORE, "model": "none"}),
        "labelled.yaml": dump(_case("labelled", items, MAX_GROUPS, redactor,
                                    {"items": hand, "unmatched": unmatched})),
        "labelled-cut.yaml": dump(_case("labelled-cut", items, CUT_GROUPS, redactor, None)),
    }  # fmt: skip
    folder = suite_dir(root, SUITE, local=False)
    try:
        write_suite(folder, files, agent=CORE)
    except (CaseError, OSError) as error:
        _fail(error)
    _say(f"wrote {folder.as_posix()}: runs {len(labelled)}, matched items {len(hand)}, "
         f"unlabelled items {len(unlabelled)}, unmatched modes {len(unmatched)}")  # fmt: skip


# --- agreement -----------------------------------------------------------------------------


def _labelled(root: Path) -> tuple[dict[str, str], dict[str, str], list[Any]]:
    """Item id -> signature, item id -> hand class, and the unmatched modes. Exits 2 on a
    missing or damaged case."""
    path = suite_dir(root, SUITE, local=False) / "labelled.yaml"
    try:
        case = load(path.read_text(encoding="utf-8"))
        items = cast("list[dict[str, Any]]", case["input"]["items"])
        signatures = {str(i["id"]): str(i["signature"]) for i in items}
        hand = cast("dict[str, Any]", case["hand"])
        classes = {str(k): str(v) for k, v in cast("dict[str, Any]", hand["items"]).items()}
        unmatched = hand["unmatched"]
        if not isinstance(unmatched, list):
            raise TypeError("hand.unmatched is not a list")
    except (OSError, UnicodeDecodeError, CaseError) as error:
        _fail(f"{path.as_posix()}: {error}")
    except (KeyError, TypeError, AttributeError) as error:
        _fail(f"{path.as_posix()}: not a labelled analyst case ({error!r})")
    if strays := sorted(set(classes) - set(signatures)):
        _fail(f"{path.as_posix()}: hand modes for items the case doesn't hold: {strays[:3]}")
    return signatures, classes, cast("list[Any]", unmatched)


@app.command()
def agreement(root: RootOpt = DEFAULT_ROOT) -> None:
    """Signature against hand mode for every item of the labelled case, with the ARI."""
    signatures, classes, unmatched = _labelled(root)
    columns = [*sorted(set(classes.values())), "unlabelled"]
    rows = [["signature", *columns]]
    for signature in sorted(set(signatures.values())):
        cells = {c: 0 for c in columns}
        for item, sig in signatures.items():
            if sig == signature:
                cells[classes.get(item, "unlabelled")] += 1
        rows.append([signature, *(str(cells[c] or "-") for c in columns)])
    # plain padded text, never cut to the terminal's width: it is pasted into the results doc
    widths = [max(len(row[n]) for row in rows) for n in range(len(rows[0]))]
    for row in rows:
        _say("  ".join(cell.ljust(width) for cell, width in zip(row, widths, strict=True)).rstrip())
    ari = adjusted_rand({i: signatures[i] for i in classes}, classes)
    _say(f"ARI {'n/a' if ari is None else f'{ari:.2f}'} over {len(classes)} matched items")
    unlabelled = len(signatures) - len(classes)
    _say(f"items {len(signatures)}, matched {len(classes)}, unlabelled {unlabelled}, "
         f"unmatched modes {len(unmatched)}")  # fmt: skip


# --- accepted ------------------------------------------------------------------------------


def _log(path: Path) -> dict[str, Any]:
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError) as error:
        _fail(f"{path.as_posix()}: {error}")
    if (
        not isinstance(record, dict)
        or record.get("version") != LOG_VERSION
        or not isinstance(record.get("groups"), list)
        or not isinstance(record.get("written"), list)
        or not all(isinstance(g, dict) for g in record["groups"])
        or not all(
            isinstance(w, dict)
            and isinstance(w.get("path"), str)
            and isinstance(w.get("sha256"), str)
            for w in record["written"]
        )
    ):
        _fail(f"{path.as_posix()}: not a version {LOG_VERSION} afr analyse log")
    return cast("dict[str, Any]", record)


def _state(entry: dict[str, Any]) -> str:
    """unedited, edited or deleted. write_case writes LF, so a CRLF checkout of an unedited
    case still counts as unedited."""
    path = Path(str(entry["path"]))
    if not path.exists():
        return "deleted"
    try:
        data = path.read_bytes()
    except OSError as error:  # a folder, or unreadable
        _fail(f"{path.as_posix()}: {error}")
    hashes = {hashlib.sha256(data).hexdigest(),
              hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()}  # fmt: skip
    return "unedited" if entry.get("sha256") in hashes else "edited"


def _counts(name: str, counts: dict[str, int]) -> str:
    total = sum(counts.values())
    share = f"{counts['unedited'] / total:.0%}" if total else "n/a"
    return (f"{name}: unedited {counts['unedited']}, edited {counts['edited']}, "
            f"deleted {counts['deleted']}, unedited share {share}")  # fmt: skip


@app.command()
def accepted() -> None:
    """The groups of each afr analyse log, for grading, and how many of its cases are
    unedited, edited or deleted."""
    logs = sorted(LOG_DIR.glob("*.json"))
    if not logs:
        _say(f"no logs in {LOG_DIR.as_posix()}: run afr analyse first")
        return
    total = {"unedited": 0, "edited": 0, "deleted": 0}
    for path in logs:
        record = _log(path)
        _say(f"\n{path.name}")
        groups = cast("list[dict[str, Any]]", record["groups"])
        for group in groups:
            line = (f"  {group.get('signature')}  {'kept' if group.get('kept') else 'not kept'}"
                    f"  {group.get('name')}  {group.get('cause') or '-'}")  # fmt: skip
            if group.get("error"):
                line += f"  error: {group['error']}"
            _say(line)
        _say(f"  groups kept {sum(bool(g.get('kept')) for g in groups)} of {len(groups)}")
        counts = {"unedited": 0, "edited": 0, "deleted": 0}
        for entry in cast("list[dict[str, Any]]", record["written"]):
            state = _state(entry)
            counts[state] += 1
            if state == "deleted":  # or moved: a path is where the case was written
                _say(f"  deleted: {entry['path']}")
        for state, n in counts.items():
            total[state] += n
        _say("  " + _counts("cases", counts))
    _say(_counts("total", total))


if __name__ == "__main__":
    app()
