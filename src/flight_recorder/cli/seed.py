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
        # ValueError: bad UTF-8, bad JSON, or an integer past Python's 4,300-digit limit
        seed = json.loads(path.read_bytes().decode("utf-8"))
    except (ValueError, RecursionError):
        _fail(f"{path} is not a JSON seed file", 1)
    if not isinstance(seed, dict):
        _fail(f"{path} is not a JSON seed file", 1)
    seed = cast(dict[str, Any], seed)
    version = seed.get("schema_version")
    if version != demo.SEED_VERSION:
        shown = version if isinstance(version, int) else "missing or not a number"
        _fail(f"seed schema_version {shown}, expected {demo.SEED_VERSION}", 1)
    runs = seed.get("runs")
    if not isinstance(runs, list) or not runs:
        _fail(f"{path} holds no runs", 1)
    try:
        # JSON can escape a lone surrogate, which no UTF-8 text (the store, the terminal) holds
        json.dumps(seed, ensure_ascii=False).encode("utf-8")
    except UnicodeEncodeError:
        _fail(f"{path} holds text that isn't valid Unicode", 1)
    except RecursionError:
        _fail(f"{path} is not a JSON seed file", 1)
    return seed


def _name(run: dict[str, Any]) -> str:
    """The run's agent, or its source when it has none (the run list's rule), made safe to print:
    the file's own text, so an odd agent value can't crash the count or reach the terminal raw."""
    from flight_recorder.safe_text import clean

    agent = run.get("agent")
    name = clean(agent if isinstance(agent, str) and agent else run["source"])
    return name.replace("\n", "\\n").replace("\t", "\\t")  # one line: clean keeps these


def _counts(seed: dict[str, Any]) -> str:
    """Runs by agent or source (see `_name`); highest first, then by name."""
    names = Counter(_name(e["run"]) for e in seed["runs"])
    shown = sorted(names.items(), key=lambda item: (-item[1], item[0]))
    total = sum(names.values())
    return f"{total} runs ({', '.join(f'{count} {name}' for name, count in shown)})"


def seed(
    path: Annotated[Path, typer.Argument(help="The seed file, e.g. demo/seed.json.")],
) -> None:
    """Load the demo runs into an empty store; report them if they are already there."""
    from sqlalchemy import func, select
    from sqlalchemy.exc import DBAPIError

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
        _fail(str(error), 1)  # its messages name an entry number, never the file's text

    # Errors below never print an exception's own text: a database error quotes the seed's
    # values as its SQL parameters. Closing the session without a commit leaves none of it.
    n: int | None = None  # the entry being loaded, for the message
    with open_store(readonly=False) as session:
        try:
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
            except (OSError, UnicodeDecodeError) as error:  # its text can hold the key's bytes
                at = getattr(error, "filename", None)  # OSError's path; never the key itself
                where = f" at {at}" if at else ""
                _fail(f"can't read or create the redaction key{where} ({type(error).__name__})", 2)
            # One entry at a time, so a failure names its entry; one commit at the end.
            for n, entry in enumerate(document["runs"], start=1):
                try:
                    demo.load_seed(session, {**document, "runs": [entry]}, redactor)
                except (KeyError, TypeError, ValueError, AttributeError,
                        RecursionError) as error:  # fmt: skip
                    _fail(f"seed entry {n} is malformed ({type(error).__name__})", 1)
            n = None
            session.commit()
        except DBAPIError as error:
            # By cause, wherever it is raised: a dropped connection is the store's (exit 2);
            # anything else the database refused is the seed's (exit 1).
            if error.connection_invalidated:
                typer.echo(f"error: {UNREACHABLE}", err=True)
                raise typer.Exit(code=2) from error
            # psycopg's class (ProgramLimitExceeded, QueryCanceled) says which fault it was
            where = "the seed" if n is None else f"seed entry {n}"
            _fail(f"the store refused {where} ({type(error.orig or error).__name__})", 1)
    typer.echo(f"Loaded {_counts(document)} from {path}. Open {UI_URL}")
