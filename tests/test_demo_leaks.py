"""The demo seed's leak check (#29, docs/designs/replay-ui.md §5)."""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any

import pytest

from flight_recorder.demo import DEMO_EMAIL, find_leaks

ROOT = Path(__file__).resolve().parents[1]
SEED = ROOT / "demo" / "seed.json"
DENYLIST = ROOT / "demo" / ".denylist"


@pytest.mark.parametrize(
    "text",
    [
        "C:\\Users\\someone\\repo",
        "d:\\users\\someone",
        "C:\\\\Users\\\\someone",  # as it appears inside an escaped JSON string
        "C:/Users/someone/repo",
        "/home/someone/repo",
        "/Users/someone/repo",
        "see ~/notes.txt",
        "write to someone@example.org please",
    ],
)
def test_home_folders_and_emails_are_found(text: str) -> None:
    assert find_leaks({"a": [text]}) != []


@pytest.mark.parametrize(
    "text",
    [
        "/home/afr/.afr/spool.jsonl",  # the container's own home
        "~/.afr/hook.log",
        f"Author: Demo <{DEMO_EMAIL}>",
        "Co-Authored-By: Claude <noreply@anthropic.com>",
        "C:\\afr-demo\\repo",
        "a run with nothing to hide",
    ],
)
def test_the_allowlist_and_clean_text_pass(text: str) -> None:
    assert find_leaks(text) == []


@pytest.mark.parametrize(
    "text",
    [
        "/home/afrx/notes",
        "/home/afr-owner/notes",
        "~/.afr-other/x",
        "~/.afrnotes",
        "someone@anthropic.com",
        f"x{DEMO_EMAIL}",
    ],
)
def test_near_misses_of_the_allowlist_are_still_found(text: str) -> None:
    assert find_leaks(text) != []


def test_denylist_entries_are_found_ignoring_case_in_keys_too() -> None:
    assert find_leaks({"by": "Ada Lovelace"}, ["ada lovelace"]) != []
    assert find_leaks({"ADA LOVELACE": 1}, ["Ada Lovelace"]) != []
    assert find_leaks({"by": "Ada"}, ["Ada Lovelace"]) == []


def test_a_blank_denylist_line_matches_nothing() -> None:
    assert find_leaks("anything", ["", "  "]) == []


def test_findings_name_where_and_what_but_never_repeat_the_value() -> None:
    (finding,) = find_leaks({"runs": [{"input": "C:\\Users\\someone"}]})
    assert "runs[0].input" in finding
    assert "home folder" in finding
    assert "someone" not in finding
    (finding,) = find_leaks({"files": {"C:\\Users\\someone": 1}})  # a leak in a key
    assert "home folder" in finding
    assert "someone" not in finding


def random_json(rng: random.Random, depth: int = 0) -> Any:
    words = ["triage", "issue", "label", "C:\\afr-demo", "run 7", "ok", "spans", "x"]
    kind = rng.randint(0, 5 if depth < 4 else 2)
    if kind <= 1:
        return " ".join(rng.choice(words) for _ in range(rng.randint(0, 4)))
    if kind == 2:
        return rng.choice([0, 1.5, True, None])
    if kind <= 3:
        return [random_json(rng, depth + 1) for _ in range(rng.randint(0, 4))]
    return {
        rng.choice(words) + str(i): random_json(rng, depth + 1) for i in range(rng.randint(0, 4))
    }


LEAKS = ["C:\\Users\\Someone", "/home/someone/", "~/secret", "Someone@Example.org", "Ada Lovelace"]


def plant(rng: random.Random, value: Any, leak: str) -> Any:
    """The value with the leak put somewhere in it: in a string, a new item or a key."""
    if isinstance(value, list) and value and rng.random() < 0.7:
        i = rng.randrange(len(value))
        value[i] = plant(rng, value[i], leak)
        return value
    if isinstance(value, dict) and value and rng.random() < 0.7:
        key = rng.choice(list(value))
        if rng.random() < 0.2:
            value[f"{key} {leak}"] = value.pop(key)
        else:
            value[key] = plant(rng, value[key], leak)
        return value
    if isinstance(value, str):
        cut = rng.randint(0, len(value))
        return value[:cut] + " " + leak + " " + value[cut:]
    return [value, leak]


def test_a_planted_leak_is_found_anywhere_and_a_clean_value_passes() -> None:
    rng = random.Random(29)
    for _ in range(500):
        clean = random_json(rng)
        assert find_leaks(clean, ["Ada Lovelace"]) == []
        leak = rng.choice(LEAKS)
        if leak.lower() == "ada lovelace" and rng.random() < 0.5:
            leak = leak.upper()
        planted = plant(rng, json.loads(json.dumps(clean)), leak)
        assert find_leaks(planted, ["ada lovelace"]) != [], (leak, planted)


@pytest.mark.skipif(not SEED.exists(), reason="no demo/seed.json yet (step 4 exports it)")
def test_the_committed_seed_has_no_leaks() -> None:
    denylist = DENYLIST.read_text(encoding="utf-8").splitlines() if DENYLIST.exists() else []
    assert find_leaks(json.loads(SEED.read_text(encoding="utf-8")), denylist) == []
