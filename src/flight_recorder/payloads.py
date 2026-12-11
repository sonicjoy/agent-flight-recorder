"""Reading recorded payloads: LangChain's serialised prompts and results, and any value as
plain text. Pure, so the label screen (cli/story.py) and search's summaries
(search/summary.py) read a run the same way (#14).
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator
from typing import Any, cast

VALUE_CHARS = 400  # room for a rationale
CALL_CHARS = 1_000
ANSWER_CHARS = 400
PLAIN_DEPTH = 20
TOO_DEEP = "(nested too deeply to show)"
"""Shown in place of a recorded value too deeply nested to walk or send as JSON."""
SEND_DEPTH = 200
"""The most lists and dicts a value may nest and still be sent or published. A fixed count,
because where `json` or the redactor runs out of stack differs by OS and Python version."""


def too_deep(value: Any, limit: int = SEND_DEPTH) -> bool:
    """Whether `value` nests more than `limit` lists and dicts, counted without recursion."""
    nested = (dict, list, tuple)
    stack: list[tuple[Any, int]] = [(value, 0)] if isinstance(value, nested) else []
    while stack:
        item, depth = stack.pop()
        if depth == limit:
            return True
        children: Iterable[Any] = (
            cast("dict[Any, Any]", item).values()
            if isinstance(item, dict)
            else cast("Iterable[Any]", item)
        )
        for child in children:
            if isinstance(child, nested):
                stack.append((cast("Any", child), depth + 1))
    return False


def cut(value: str, width: int) -> str:
    """`value` shortened to `width` characters, ending in … when it was longer."""
    return value if len(value) <= width else value[: width - 1] + "…"


def flat(value: str) -> str:
    """All of `value` on one line: every run of whitespace, newlines too, is one space."""
    return " ".join(value.split())


def _strings(value: Any) -> Iterator[str]:
    """The text inside a recorded input or output: its strings, depth first."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in cast("dict[str, Any]", value).values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in cast("list[Any]", value):
            yield from _strings(item)


def recorded_text(value: Any) -> str:
    """A recorded value as text: its strings, depth first, one per line, each with its own
    newlines kept (a stack trace stays readable). Not cut: the caller caps it after cleaning."""
    return "\n".join(s for s in _strings(value) if s.strip())


def flat_text(value: Any, limit: int) -> str:
    """A recorded value as one line of plain text, cut to `limit` characters."""
    return cut(" ".join(flat(s) for s in _strings(value) if s.strip()), limit)


# The convention any agent can use to show its decision next to the truth: an attribute
# `<prefix>.decided.<field>`, and `<prefix>.expected.<field>` (docs/cli.md).
DECIDED = re.compile(r"(?P<prefix>.+)\.decided\.(?P<field>.+)")
EXPECTED = re.compile(r"(?P<prefix>.+)\.expected\.(?P<field>.+)")
# Other answers the truth accepts, each one string (a list field's joined by ", ")
ACCEPTED = re.compile(r"(?P<prefix>.+)\.accepted\.(?P<field>.+)")
NONE_TEXT = "(none)"  # how an empty list reads, and how the triager writes an empty decision


def none_as_null(value: Any) -> Any:
    """A recorded field value with the recorder's "nothing" (`(none)`: span attributes can't
    hold null) as null. Free text and agent output never go through this."""
    return None if value == NONE_TEXT else value


def decided_expected_pairs(attributes: dict[str, Any]) -> list[tuple[str, str, str, str]]:
    """(prefix, field, decided key, expected key) for each `<p>.decided.<f>` that has a
    `<p>.expected.<f>`, in key order."""
    found: list[tuple[str, str, str, str]] = []
    for key in sorted(attributes):
        match = DECIDED.fullmatch(key)
        if match:
            expected_key = f"{match['prefix']}.expected.{match['field']}"
            if expected_key in attributes:
                found.append((match["prefix"], match["field"], key, expected_key))
    return found


def value_text(value: object) -> str:
    """An attribute's value as typed and shown: a list comma-separated, `(none)` if empty."""
    if isinstance(value, list):
        return ", ".join(str(v) for v in cast("list[Any]", value)) or NONE_TEXT
    return str(value)


def as_dict(value: Any) -> dict[str, Any] | None:
    return cast("dict[str, Any]", value) if isinstance(value, dict) else None


def as_list(value: Any) -> list[Any] | None:
    return cast("list[Any]", value) if isinstance(value, list) else None


def plain(value: Any, depth: int = 0) -> str:
    """Any value as words: keys and values, numbers too; nothing for None."""
    if value is None or depth > PLAIN_DEPTH:
        return ""
    found = as_dict(value)
    if found is not None:
        pairs = (
            f"{flat(str(key))} {plain(v, depth + 1)}".strip()
            for key, v in found.items()
            if v is not None
        )
        return " ".join(pairs)
    items = as_list(value)
    if items is not None:
        return ", ".join(p for v in items if (p := plain(v, depth + 1)))
    return flat(str(value))


def message_text(content: Any) -> str:
    """A message's content: a string, or text blocks joined."""
    if isinstance(content, str):
        return content
    blocks = as_list(content) or []
    parts = [str(b.get("text") or "") for block in blocks if (b := as_dict(block)) is not None]
    return "\n".join(part for part in parts if part)


def human(prompt: Any) -> str | None:
    """The last human message of a LangChain chat prompt: {"messages": [[message, ...]]}."""
    batches = as_list((as_dict(prompt) or {}).get("messages"))
    messages = as_list(batches[0]) if batches else None
    for item in reversed(messages or []):
        kwargs = as_dict((as_dict(item) or {}).get("kwargs")) or {}
        if kwargs.get("type") == "human":
            return message_text(kwargs.get("content")) or None
    return None


def ai(result: Any) -> dict[str, Any] | None:
    """The message kwargs of a LangChain LLMResult: generations[0][0].message.kwargs."""
    generations = as_list((as_dict(result) or {}).get("generations"))
    first = as_list(generations[0]) if generations else None
    generation = as_dict(first[0]) if first else None
    message = as_dict((generation or {}).get("message"))
    return as_dict((message or {}).get("kwargs"))


def _value(value: Any) -> str:
    items = as_list(value)
    if items is not None:
        return cut(", ".join(flat(str(v)) for v in items if v is not None), VALUE_CHARS)
    return cut(flat(str(value)), VALUE_CHARS)


def call_line(tool_call: Any) -> str:
    found = as_dict(tool_call) or {}
    args = as_dict(found.get("args")) or {}
    shown = "; ".join(
        f"{flat(str(name))}: {_value(v)}" for name, v in args.items() if v is not None
    )
    return cut(f"{flat(str(found.get('name') or '?'))}({shown})", CALL_CHARS)


def tool_calls(output: Any) -> list[Any]:
    """The tool calls a LangChain model call made (empty if none, or not LangChain)."""
    kwargs = ai(output)
    return (as_list(kwargs.get("tool_calls")) or []) if kwargs is not None else []


def langchain_text(output: Any) -> str | None:
    """What a LangChain model call said, quoted; None if the output isn't LangChain's or
    says nothing (a failed call)."""
    return quoted(said(output))


def said(output: Any) -> str:
    """What a LangChain model call said, in full; empty if the output isn't LangChain's."""
    return message_text((ai(output) or {}).get("content"))


def quoted(text: str) -> str | None:
    """Said text on one line, cut and quoted, as an answer is shown; None if it's blank."""
    said = flat(text)
    return f'"{cut(said, ANSWER_CHARS)}"' if said else None


def model_answer(output: Any) -> str:
    """Any model call's answer, for a reader: its tool calls, else what it said, else the
    output as text."""
    calls = tool_calls(output)
    if calls:
        return ", ".join(call_line(c) for c in calls)
    return (
        langchain_text(output)
        or flat_text(output, ANSWER_CHARS)
        or cut(plain(output), ANSWER_CHARS)
    )
