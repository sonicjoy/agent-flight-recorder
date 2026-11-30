"""The demo seed (#29, docs/designs/replay-ui.md §3 and §5).

The seed is published: it ships in the public demo site and in the repo. Redaction keeps
names, paths and hosts on purpose, so before anything is written the leak check below scans
every string for home folders, email addresses and the owner's own identifiers.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Sequence
from typing import Any, cast

from flight_recorder.redact.patterns import PATTERNS

DEMO_EMAIL = "afr-demo@example.com"
"""The git identity the demo Claude Code session is recorded with."""

HOME = re.compile(r"[a-z]:(?:\\{1,2}|/)users(?:\\{1,2}|/)|/home/|/users/|~/", re.IGNORECASE)
EMAIL = next(p.regex for p in PATTERNS if p.name == "email")

ALLOWED_PATHS = re.compile(r"/home/afr/|~/\.afr(?![\w.-])", re.IGNORECASE)
"""The container's own home: expected in recorded text and nobody's."""
ALLOWED_EMAILS = frozenset({DEMO_EMAIL, "noreply@anthropic.com"})
PLAIN_KEY = re.compile(r"[a-z_]{1,30}")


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
    entries = [e.strip().lower() for e in denylist if e.strip()]
    findings: list[str] = []
    for where, text in _strings(value):
        place = where.removeprefix("$.").removeprefix("$")
        if HOME.search(ALLOWED_PATHS.sub(" ", text)):
            findings.append(f"{place}: home folder")
        if any(m.group().lower() not in ALLOWED_EMAILS for m in EMAIL.finditer(text)):
            findings.append(f"{place}: email address")
        lowered = text.lower()
        if any(e in lowered for e in entries):
            findings.append(f"{place}: denylist entry")
    return sorted(findings)
