"""The demo seed (#29, docs/designs/replay-ui.md §3 and §5).

The seed is published: it ships in the public demo site and in the repo. Redaction keeps
names, paths and hosts on purpose, so before anything is written the exporter's own home
folder is replaced with `<home>`, and the leak check below scans every string for home
folders, email addresses and the owner's own identifiers.
"""

from __future__ import annotations

import json
import re
import unicodedata
import uuid
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import PurePosixPath, PureWindowsPath
from typing import Any, Literal, cast
from urllib.parse import unquote

from sqlalchemy import func, select, tuple_
from sqlalchemy.orm import Session

from flight_recorder.payloads import too_deep
from flight_recorder.redact import Redactor
from flight_recorder.redact.patterns import PATTERNS
from flight_recorder.safe_text import map_strings
from flight_recorder.store.labels import HUMAN, add_label, labels_of
from flight_recorder.store.models import Run, Span
from flight_recorder.store.published import money, run_row, span_rows
from flight_recorder.store.read import is_unpriced, span_content, span_tree, summaries_of
from flight_recorder.store.write import RunIn, SpanIn, record_run, span_cost

DEMO_EMAIL = "afr-demo@example.com"
"""The git identity the demo Claude Code session is recorded with."""

HOME = re.compile(
    r"""
      [a-z]:(?:\\*/|\\+)users(?:\\*/|\\+)  # C:\Users\, C:\\Users\\, C:/Users/, C:\/Users\/
    | \\+(?:users|home)\\+              # \Users\x with no drive, \\wsl.localhost\...\home\x
    | /(?:home|users)\\*/                # /home/x, /Users/x, /c/Users/x, -v/home/x, \/home\/x
    | ~/
    """,
    re.IGNORECASE | re.VERBOSE,
)
WEB_PATH = re.compile(r"https?://[^\s\"'<>\\?#,;|()]+", re.IGNORECASE)
"""A web address up to its query, its fragment or punctuation: a /users/ or /home/ there is
not a folder."""
EMAIL = next(p.regex for p in PATTERNS if p.name == "email")
EMAIL_AT_IP = re.compile(r"[\w.+-]+@\[[0-9a-f.:]+\]", re.IGNORECASE)

ALLOWED_PATHS = re.compile(r"/home/afr/|~/\.afr(?![\w.-])", re.IGNORECASE)
"""The container's own home: expected in recorded text and nobody's."""
ALLOWED_EMAILS = frozenset({DEMO_EMAIL, "noreply@anthropic.com"})
PUBLIC_STRINGS = ("sonicjoy",)
"""Public names skipped, as whole words, before denylist matching (the repository owner's
handle, in every link to the repo), so the owner can list a user name that is part of one.
An entry that itself holds a public name ("sonicjoy-pc") is matched with nothing skipped."""
PUBLIC_WORDS = re.compile(rf"(?<!\w)(?:{'|'.join(map(re.escape, PUBLIC_STRINGS))})(?!\w)")
HOME_PLACEHOLDER = "<home>"
HOME_END = r"(?=[\\/\"'<>|\r\n\t]|$)"
"""Where the exporter's home folder can end: a separator, a quote, a prompt's `>`, a line
end. Anything else may go on as another folder's name ("C:\\Users\\Ada Lovelace"), which
is left for the leak check to refuse."""
PLAIN_KEY = re.compile(r"[a-z_]{1,30}")
INVISIBLE = re.compile(r"[\u200b-\u200f\u2060\ufeff\u00ad]")
SEPARATORS = re.compile(r"[\W_]+")  # keeps letters of any script: "José" stays "josé"


def _plain(text: str) -> str:
    """Text as the checks read it: URL-decoded, full-width and other compatibility forms
    folded (NFKC), invisible characters dropped, lower case."""
    return INVISIBLE.sub("", unicodedata.normalize("NFKC", unquote(text))).lower()


def _squashed(text: str) -> str:
    """Letters and digits only: "Ada.Lovelace", "ada  lovelace", "ada%20lovelace" and
    "AdaLovelace" all read "adalovelace"."""
    return SEPARATORS.sub("", _plain(text))


def without_home(value: Any, home: str) -> Any:
    """`value` with the folder `home` replaced by `<home>` in every string and key, however
    the path is written (either slash, escaped backslashes, any case, Git Bash's /c/, WSL's
    /mnt/c/). Only that folder: another user's home is left for the leak check to refuse."""
    windows = re.match(r"[A-Za-z]:", home) is not None
    path = PureWindowsPath(home) if windows else PurePosixPath(home)
    folders = [re.escape(part) for part in path.parts[1:]]
    if not folders:
        raise ValueError(f"no home folder in {home!r}")
    sep = r"(?:\\*/|\\+)"
    drive = path.drive[:1]
    start = rf"(?:{drive}:|/(?:mnt/)?{drive}){sep}" if windows else sep
    pattern = re.compile(start + sep.join(folders) + HOME_END, re.IGNORECASE)
    try:
        return map_strings(value, lambda text: pattern.sub(HOME_PLACEHOLDER, text))
    except RecursionError:  # the export's own depth check normally refuses first, by name
        raise SeedError("a value is nested too deeply to publish") from None


def _strings(value: Any) -> Iterator[tuple[str, str]]:
    """Every string in a JSON value, dict keys included, with where it is."""
    pending: list[tuple[str, Any]] = [("$", value)]
    while pending:  # not recursive: recorded values can nest deeply
        where, item = pending.pop()
        if isinstance(item, str):
            yield where, item
        elif isinstance(item, list):
            items = cast("list[Any]", item)
            pending.extend((f"{where}[{i}]", v) for i, v in enumerate(items))
        elif isinstance(item, dict):
            pairs = cast("dict[Any, Any]", item)
            for i, (key, v) in enumerate(pairs.items()):
                # a key is named only if it can't be a leak itself: a path or an email can't
                # look like this (denylist findings are only ever shown on the owner's machine)
                step = f".{key}" if PLAIN_KEY.fullmatch(str(key)) else f"{{key {i}}}"
                yield f"{where}{step} (key)", str(key)
                pending.append((f"{where}{step}", v))


def find_leaks(value: Any, denylist: Sequence[str] = ()) -> list[str]:
    """Where `value` holds a home-folder path, an email address or a denylist entry.

    Findings say where and what, never the matched text, so a failing check can be shown
    in a CI log without repeating the leak.
    """
    # Inside words too, so joined forms ("sonicpc", "AdaLovelace") are caught. Public names
    # are skipped as whole words, except for an entry that holds one itself.
    entries = [s for e in denylist if (s := _squashed(e))]
    own = [e for e in entries if any(p in e for p in PUBLIC_STRINGS)]
    rest = [e for e in entries if e not in own]
    findings: list[str] = []
    for where, text in _strings(value):
        place = _place(where)
        plain = _plain(text)
        if _home_folder(plain):
            findings.append(f"{place}: home folder")
        emails = [m.group() for m in EMAIL.finditer(plain)] + EMAIL_AT_IP.findall(plain)
        if any(e not in ALLOWED_EMAILS for e in emails):
            findings.append(f"{place}: email address")
        squashed = _squashed(text)
        # split at each public word, so the words either side of it never join
        skipped = [SEPARATORS.sub("", part) for part in PUBLIC_WORDS.split(plain)]
        if any(e in squashed for e in own) or any(e in s for e in rest for s in skipped):
            findings.append(f"{place}: denylist entry")
    return sorted(findings)


def _home_folder(plain: str) -> bool:
    """A home-folder path in the text. A match is skipped only when it lies inside an exempt
    span: the allowlisted container home, or the path of a web address (and only a /users/
    or /home/ there, never a drive letter)."""
    allowed = [m.span() for m in ALLOWED_PATHS.finditer(plain)]
    web = [m.span() for m in WEB_PATH.finditer(plain)]
    for m in HOME.finditer(plain):
        start, end = m.span()
        if any(a <= start and end <= b for a, b in allowed):
            continue
        if m.group().startswith("/") and any(a <= start and end <= b for a, b in web):
            continue
        return True
    return False


def find_unredacted(seed: dict[str, Any], redactor: Redactor) -> list[str]:
    """Where today's redactor would still redact something in a seed: a secret stored before
    a pattern for it existed. Each field is redacted with its name, so rules that look at a
    key ("password": ...) run too. Names the place and the kinds, never the text."""
    fields: list[tuple[str, dict[str, Any]]] = []
    for i, entry in enumerate(seed.get("runs", [])):
        fields += [(f"runs[{i}].run.{k}", {k: v}) for k, v in entry["run"].items()]
        for j, span in enumerate(entry["spans"]):
            fields += [(f"runs[{i}].spans[{j}].{k}", {k: v}) for k, v in span.items()]
        fields += [(f"runs[{i}].labels[{j}]", label) for j, label in enumerate(entry["labels"])]
    findings: list[str] = []
    for place, value in fields:
        counts = redactor.redact(value).counts
        if counts:
            findings.append(f"{place}: would be redacted today ({', '.join(sorted(counts))})")
    return sorted(findings)


def _place(where: str) -> str:
    return where.removeprefix("$.").removeprefix("$")


# --- the seed file ---------------------------------------------------------------------------

SEED_VERSION = 1
MAX_SEED_BYTES = 5_000_000
PRICING_INPUTS = ("cache_read_tokens", "cache_write_5m_tokens", "cache_write_1h_tokens", "fast")
"""What `record_run` prices a span with beyond its tokens: kept in the seed, never published."""


class SeedError(Exception):
    """A run that can't go into the seed, or a seed that can't be loaded."""


def export_entry(session: Session, run: Run, now: datetime) -> dict[str, Any]:
    """One run as the seed holds it: its published fields, repriced with today's
    pricing.yaml (so a load gives the same costs), and what `record_run` needs to load it."""
    if run.ended_at is None:
        raise SeedError(f"run {run.external_id} is still open: only ended runs are exported")
    roots = span_tree(session, run.id)
    nodes = {str(n.id): n for root in roots for n in root.walk()}
    parents = {
        row.id: row.parent_external_id
        for row in session.execute(
            select(Span.id, Span.parent_external_id).where(Span.run_id == run.id)
        )
    }
    spans: list[dict[str, Any]] = []
    for row in span_rows(roots):
        node = nodes[row["id"]]
        usage = {k: node.usage[k] for k in PRICING_INPUTS if node.usage.get(k) is not None}
        content = span_content(session, node.id)
        if too_deep(content.input) or too_deep(content.output):
            raise SeedError(
                f"run {run.external_id}: span {node.external_id} is nested too deeply to publish"
            )
        cost = span_cost(
            SpanIn(
                external_id=node.external_id,
                kind=node.kind,  # pyright: ignore[reportArgumentType]  # constrained by the schema
                name=node.name,
                model=node.model,
                started_at=node.started_at,
                input_tokens=node.input_tokens,
                output_tokens=node.output_tokens,
                **usage,
            )
        )
        spans.append(
            row
            | {
                "cost_usd": money(cost),
                "unpriced": is_unpriced(node.kind, cost, node.input_tokens, node.output_tokens),
                "external_id": node.external_id,
                "parent_external_id": parents[node.id],
                "usage": usage,
                "input": content.input,
                "output": content.output,
            }
        )
    by_span = {node.id: node.external_id for node in nodes.values()}
    labels = [la for la in labels_of(session, run.id) if la.source == HUMAN]
    (summary,) = summaries_of(session, [run], now)
    row = run_row(summary, labels)
    if any(too_deep(grade) for grade in row["grades"].values()):
        raise SeedError(f"run {run.external_id}: a grade is nested too deeply to publish")
    priced = [Decimal(s["cost_usd"]) for s in spans if s["cost_usd"] is not None]
    return {
        "run": row
        | {
            "cost_usd": money(sum(priced, Decimal(0))) if priced else None,
            "unpriced": any(s["unpriced"] for s in spans),
        },
        "spans": spans,
        "labels": sorted(
            (
                {
                    "failure_mode": la.failure_mode,
                    "source": la.source,
                    "span_external_id": by_span.get(la.span_id) if la.span_id else None,
                }
                for la in labels
            ),
            key=lambda la: (la["failure_mode"], la["span_external_id"] or ""),
        ),
    }


def seed_document(entries: Sequence[dict[str, Any]], exported_at: datetime) -> dict[str, Any]:
    """The seed file's content: its version, when it was exported, and the runs newest first."""
    ids = [e["run"]["id"] for e in entries]
    if len(set(ids)) != len(ids):
        raise SeedError("a run is in the seed twice")
    runs = sorted(entries, key=lambda e: (e["run"]["started_at"], e["run"]["id"]), reverse=True)
    return {
        "schema_version": SEED_VERSION,
        "exported_at": exported_at.astimezone(UTC).isoformat(),
        "runs": runs,
    }


def dumps(value: Any) -> str:
    """The seed's text. A value nested deeper than this writer can go is a SeedError."""
    try:
        return json.dumps(value, indent=1, ensure_ascii=False) + "\n"
    except RecursionError:
        raise SeedError("a value is nested too deeply to publish") from None


def load_seed(session: Session, seed: dict[str, Any], redactor: Redactor) -> list[uuid.UUID]:
    """Write the seed's runs through `record_run` (the one redacting write path) and add
    their labels; returns the new runs' ids, in the seed's order. A run already in the store
    under the same keys is written over (its spans lose their recorded attributes), so call
    it through `afr seed`, which loads only into an empty store."""
    if seed.get("schema_version") != SEED_VERSION:
        raise SeedError(
            f"seed schema_version {seed.get('schema_version')!r}, expected {SEED_VERSION}"
        )
    loaded: list[uuid.UUID] = []
    for entry in seed["runs"]:
        run = entry["run"]
        run_id = record_run(
            session,
            RunIn(
                source=run["source"],
                external_id=run["external_id"],
                agent=run["agent"],
                name=run["name"],
                status=run["state"],
                started_at=datetime.fromisoformat(run["started_at"]),
                ended_at=datetime.fromisoformat(run["ended_at"]),
                attributes=run["grades"],
            ),
            [
                SpanIn(
                    external_id=s["external_id"],
                    parent_external_id=s["parent_external_id"],
                    kind=s["kind"],
                    name=s["name"],
                    model=s["model"],
                    status=s["status"],
                    error=s["error"],
                    started_at=datetime.fromisoformat(s["started_at"]),
                    ended_at=datetime.fromisoformat(s["ended_at"]) if s["ended_at"] else None,
                    input_tokens=s["input_tokens"],
                    output_tokens=s["output_tokens"],
                    input=s["input"],
                    output=s["output"],
                    **s["usage"],
                )
                for s in entry["spans"]
            ],
            redactor=redactor,
        )
        span_ids = {
            row.external_id: row.id
            for row in session.execute(
                select(Span.external_id, Span.id).where(Span.run_id == run_id)
            )
        }
        for label in entry["labels"]:
            span = label["span_external_id"]
            add_label(session, run_id, label["failure_mode"], None, author=None,
                      redactor=redactor, span_id=span_ids[span] if span else None)  # fmt: skip
        loaded.append(run_id)
    return loaded


SeedState = Literal["empty", "loaded", "other"]


def _field(value: Any, key: str) -> Any:
    return cast(dict[str, Any], value).get(key) if isinstance(value, dict) else None


def seed_keys(seed: dict[str, Any]) -> frozenset[tuple[str, str]]:
    """The seed's runs as (source, external_id) pairs: what a run is unique on in the store.
    Messages name the entry (from 1), never its content."""
    entries = seed.get("runs")
    if not isinstance(entries, list) or not entries:
        raise SeedError("the seed holds no runs")
    keys: set[tuple[str, str]] = set()
    for n, entry in enumerate(cast(list[Any], entries), start=1):
        run = _field(entry, "run")
        source, external_id = _field(run, "source"), _field(run, "external_id")
        if not isinstance(source, str) or not isinstance(external_id, str):
            raise SeedError(f"seed entry {n} has a duplicate or missing key")
        if (source, external_id) in keys:
            raise SeedError(f"seed entry {n} has a duplicate or missing key")
        keys.add((source, external_id))
    return frozenset(keys)


def seed_state(session: Session, keys: frozenset[tuple[str, str]]) -> SeedState:
    """Where the store stands against the seed, reading only: `loaded` when every one of
    the seed's runs is there (other runs may be too), `empty` when the store has no runs,
    `other` otherwise. `afr seed` writes only on `empty` (docs/designs/quickstart.md §1)."""
    present = session.scalar(
        select(func.count()).select_from(Run).where(tuple_(Run.source, Run.external_id).in_(keys))
    )
    if present == len(keys):
        return "loaded"
    if session.scalar(select(func.count()).select_from(Run)) == 0:
        return "empty"
    return "other"
