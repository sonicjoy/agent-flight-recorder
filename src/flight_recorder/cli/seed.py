"""`afr seed`: load the demo seed into an empty store (#30, docs/designs/quickstart.md §1)."""

from __future__ import annotations

import json
import os
from collections import Counter
from pathlib import Path
from typing import Annotated, Any, NoReturn, cast

import typer

from flight_recorder.cli.runs import open_store

UI_URL = "http://127.0.0.1:8080"
REFUSED = """\
error: the store holds {n} run{s} and not all of the seed's, so nothing was loaded: \
the seed loads only into an empty store.
To try the demo in a separate store and keep this one:
  docker compose down
  docker compose -p afr-demo up -d --build
  docker compose -p afr-demo run --rm --build seed
(`docker compose -p afr-demo down`, then `docker compose up -d`, brings this one back.)
Or delete this store, with every recorded run and the redaction key:
  docker compose down -v"""


def _fail(message: str, code: int) -> NoReturn:
    typer.echo(f"error: {message}", err=True)
    raise typer.Exit(code=code)


def _read(path: Path) -> dict[str, Any]:
    """The seed file, checked before the store is opened. Messages never quote its content."""
    from flight_recorder import demo

    if not path.is_file():
        _fail(f"no seed file at {path}", 1)
    if path.stat().st_size > demo.MAX_SEED_BYTES:
        _fail(f"{path} is over {demo.MAX_SEED_BYTES // 1_000_000} MB", 1)
    try:
        seed = json.loads(path.read_bytes().decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        _fail(f"{path} is not a JSON seed file", 1)
    if not isinstance(seed, dict):
        _fail(f"{path} is not a JSON seed file", 1)
    seed = cast(dict[str, Any], seed)
    version = seed.get("schema_version")
    if version != demo.SEED_VERSION:
        shown = version if isinstance(version, int) else "missing or not a number"
        _fail(f"seed schema_version {shown}, expected {demo.SEED_VERSION}", 1)
    return seed


def _counts(seed: dict[str, Any]) -> str:
    """Runs by agent, or by source when a run has none (the run list's rule); highest first."""
    names = Counter(e["run"].get("agent") or e["run"]["source"] for e in seed["runs"])
    shown = sorted(names.items(), key=lambda item: (-item[1], item[0]))
    total = sum(names.values())
    return f"{total} runs ({', '.join(f'{count} {name}' for name, count in shown)})"


def seed(
    path: Annotated[Path, typer.Argument(help="The seed file, e.g. demo/seed.json.")],
) -> None:
    """Load the demo runs into an empty store; report them if they are already there."""
    from sqlalchemy import func, select
    from sqlalchemy.exc import OperationalError

    from flight_recorder import demo
    from flight_recorder.redact import default_redactor
    from flight_recorder.redact.key import RedactionKeyError
    from flight_recorder.store.db import UNREACHABLE
    from flight_recorder.store.models import Run

    if "K_SERVICE" in os.environ:
        _fail("afr seed loads demo data; it is refused on Cloud Run", 2)
    document = _read(path)
    try:
        keys = demo.seed_keys(document)
    except demo.SeedError as error:
        _fail(f"{path} holds no runs" if "no runs" in str(error) else str(error), 1)

    with open_store(readonly=False) as session:
        state = demo.seed_state(session, keys)
        if state == "loaded":
            typer.echo(f"The seed is already loaded: {_counts(document)}. Open {UI_URL}")
            return
        if state == "other":
            held = session.scalar(select(func.count()).select_from(Run)) or 0
            typer.echo(REFUSED.format(n=held, s="" if held == 1 else "s"), err=True)
            raise typer.Exit(code=1)
        try:
            redactor = default_redactor()
        except RedactionKeyError as error:
            _fail(str(error), 2)
        try:
            # One entry at a time, so a failure names its entry; one commit at the end, so a
            # failure anywhere leaves none of the seed (closing the session rolls back).
            for n, entry in enumerate(document["runs"], start=1):
                try:
                    demo.load_seed(session, {**document, "runs": [entry]}, redactor)
                except (KeyError, TypeError, ValueError, AttributeError) as error:
                    # the exception's text can quote the seed: name its type only
                    _fail(f"seed entry {n} is malformed ({type(error).__name__})", 1)
            session.commit()
        except OperationalError as error:
            typer.echo(f"error: {UNREACHABLE}", err=True)
            raise typer.Exit(code=2) from error
    typer.echo(f"Loaded {_counts(document)} from {path}. Open {UI_URL}")
