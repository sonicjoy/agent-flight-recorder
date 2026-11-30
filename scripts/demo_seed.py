"""Export the demo seed from the store (#29, docs/designs/replay-ui.md §3).

    uv run python scripts/demo_seed.py export --run REF [--run REF ...]

Reads the store read-only and writes `demo/seed.json`: the published fields of each run,
repriced, plus what `record_run` needs to load them, with your home folder written as
`<home>` (any other home folder is still refused). It refuses to run without your
identifier list in `demo/.denylist` (git-ignored: one name, user name, host or email per
line), and writes nothing when the leak check finds anything or the file would pass 5 MB.
Findings name where a leak is, never the leaked text.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, NoReturn

import typer

from flight_recorder import demo
from flight_recorder.cli.runs import open_store
from flight_recorder.redact import default_redactor
from flight_recorder.safe_text import clean
from flight_recorder.store.read import AmbiguousRunError, RunNotFoundError, resolve_run

app = typer.Typer(add_completion=False, no_args_is_help=True)


@app.callback()
def main() -> None:
    """The demo seed."""


def _fail(message: str) -> NoReturn:
    typer.echo(message, err=True)
    raise typer.Exit(2)


@app.command()
def export(
    runs: Annotated[
        list[str], typer.Option("--run", help="A run to export (id prefix or source id).")
    ],
    out: Annotated[Path, typer.Option(help="Where to write the seed.")] = Path("demo/seed.json"),
    denylist: Annotated[
        Path, typer.Option(help="Your identifiers, one per line (git-ignored).")
    ] = Path("demo/.denylist"),
) -> None:
    """Write the seed from these runs, newest first."""
    if not denylist.is_file():
        _fail(f"no {denylist}: write your name, user names, host names and emails there first")
    entries = [e for e in denylist.read_text(encoding="utf-8").splitlines() if e.strip()]
    if not entries:
        _fail(f"{denylist} is empty: write your name, user names, host names and emails there")
    now = datetime.now(UTC)
    with open_store() as session:
        exported: list[dict[str, Any]] = []
        for ref in runs:
            try:
                run = resolve_run(session, ref)
                exported.append(demo.export_entry(session, run, now))
            except (RunNotFoundError, AmbiguousRunError, demo.SeedError) as error:
                _fail(f"{ref}: {error}")
    try:
        document = demo.without_home(demo.seed_document(exported, now), str(Path.home()))
        for entry in document["runs"]:
            size = len(demo.dumps(entry).encode())
            typer.echo(f"{clean(str(entry['run']['external_id']))}: {size} bytes")
        text = demo.dumps(document).encode()
    except demo.SeedError as error:
        _fail(str(error))
    findings = demo.find_leaks(document, entries) + demo.find_unredacted(
        document, default_redactor()
    )
    if findings:
        _fail("not written, the seed would publish:\n" + "\n".join(f"  {f}" for f in findings))
    if len(text) > demo.MAX_SEED_BYTES:
        _fail(
            f"not written: {len(text)} bytes is over the {demo.MAX_SEED_BYTES}-byte cap; drop a run"
        )
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(text)
    typer.echo(f"wrote {out}: {len(exported)} runs, {len(text)} bytes")


if __name__ == "__main__":
    app()
