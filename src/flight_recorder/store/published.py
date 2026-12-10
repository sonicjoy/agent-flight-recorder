"""What may leave the store: the fields the read API and the demo seed publish (#29).

Everything public is built here and nowhere else (docs/designs/replay-ui.md §1). Redaction
keeps working folders, host names, label authors and label notes on purpose, so raw
`attributes`, `usage`, label authors and notes never appear: only the fields below.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from flight_recorder.store.models import Label
from flight_recorder.store.read import RunSummary, SpanContent, SpanNode

GRADE_KEY = re.compile(r"[^.]+(?:\.[^.]+)*\.grade(?:\.[^.]+)?")
"""`<prefix>.grade` or `<prefix>.grade.<field>`: an agent's own right/wrong mark (PLAN.md)."""

_MS = timedelta(milliseconds=1)


def _time(value: datetime | None) -> str | None:
    return None if value is None else value.astimezone(UTC).isoformat()


def money(value: Decimal | None) -> str | None:
    return None if value is None else format(value, "f")  # never "0E-8"


def _ms(start: datetime, end: datetime | None) -> float | None:
    if end is None:
        return None
    ms = (end - start) / _MS
    return int(ms) if ms == int(ms) else ms


def run_row(summary: RunSummary, labels: Sequence[Label]) -> dict[str, Any]:
    run = summary.run
    return {
        "id": str(run.id),
        "external_id": run.external_id,
        "source": run.source,
        "agent": run.agent,
        "name": run.name,
        "state": summary.state,
        "started_at": _time(run.started_at),
        "ended_at": _time(run.ended_at),
        "duration_ms": _ms(run.started_at, run.ended_at),
        "input_tokens": run.input_tokens,
        "output_tokens": run.output_tokens,
        "cost_usd": money(summary.known_cost),
        "unpriced": summary.unpriced,
        "grades": {k: v for k, v in run.attributes.items() if GRADE_KEY.fullmatch(k)},
        "failure_modes": sorted(
            ({"failure_mode": la.failure_mode, "source": la.source} for la in labels),
            key=lambda m: (m["failure_mode"], m["source"]),
        ),
    }


def span_rows(roots: Sequence[SpanNode]) -> list[dict[str, Any]]:
    """The run's spans as a flat list in tree order (never nested: a trace can be thousands
    of levels deep), each with its depth and its offset from the earliest span's start."""
    nodes = [n for root in roots for n in root.walk()]
    if not nodes:
        return []
    origin = min(n.started_at for n in nodes)
    return [
        {
            "id": str(n.id),
            "parent_id": None if n.parent is None else str(n.parent.id),
            "depth": n.depth,
            "kind": n.kind,
            "name": n.name,
            "model": n.model,
            "status": n.status,
            "error": n.error,
            "started_at": _time(n.started_at),
            "ended_at": _time(n.ended_at),
            "offset_ms": _ms(origin, n.started_at),
            "duration_ms": _ms(n.started_at, n.ended_at),
            "input_tokens": n.input_tokens,
            "output_tokens": n.output_tokens,
            "cost_usd": money(n.cost_usd),
            "unpriced": n.unpriced,  # the store's rule: a model call with tokens, no price
        }
        for n in nodes
    ]


def body(content: SpanContent) -> dict[str, Any]:
    """A span's input and output, as stored (redacted at ingest)."""
    return {"input": content.input, "output": content.output}
