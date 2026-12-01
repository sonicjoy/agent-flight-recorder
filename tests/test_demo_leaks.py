"""The demo seed's leak check (#29, docs/designs/replay-ui.md §5)."""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any

import pytest

from flight_recorder.demo import (
    DEMO_EMAIL,
    PUBLIC_STRINGS,
    find_leaks,
    find_unredacted,
    without_home,
)
from flight_recorder.redact import Redactor

ROOT = Path(__file__).resolve().parents[1]


def full_width(text: str) -> str:
    """The text in full-width forms (U+FF01-FF5E, U+3000 for a space)."""
    return "".join("　" if c == " " else chr(ord(c) + 0xFEE0) for c in text)


SEED = ROOT / "demo" / "seed.json"
DENYLIST = ROOT / "demo" / ".denylist"
REDACTOR = Redactor(b"test-key-0123456789abcdef0123456789abcdef")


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
        "C:\\\\\\\\Users\\\\\\\\someone",  # escaped twice: JSON inside a JSON string
        "\\Users\\someone\\repo",  # no drive letter
        "\\\\wsl.localhost\\Ubuntu\\home\\someone",
        "/c/Users/someone/repo",  # Git Bash
        "/mnt/c/Users/someone",  # WSL
        "C%3A%5CUsers%5Csomeone",  # URL-encoded
        "someone%40example.org",
        full_width("someone@example.org"),  # full-width
        "line one\\n/home/someone/x",  # after an escaped newline in JSON text
        "docker run -v/home/someone/data:/data",
        "cd ./home/someone",
    ],
)
def test_home_folders_and_emails_are_found(text: str) -> None:
    assert find_leaks({"a": [text]}) != []


@pytest.mark.parametrize(
    "text",
    [
        "GET https://api.github.com/users/someone/repos",  # a URL path, not a home folder
        "see https://example.org/home/page",
        '{"url": "http://localhost:8080/users/me"}',
    ],
)
def test_url_paths_are_not_home_folders(text: str) -> None:
    assert find_leaks(text) == []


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


@pytest.mark.parametrize(
    "text",
    [
        "Ada.Lovelace",
        "ada  lovelace",
        "ada%20lovelace",
        "ada\u00a0lovelace",  # a non-breaking space
        "ada lo\u200bvelace",  # a zero-width space inside the word
        full_width("ADA LOVELACE"),  # full-width letters and space
        "by ada_lovelace,",
    ],
)
def test_denylist_entries_are_found_however_they_are_written(text: str) -> None:
    assert find_leaks(text, ["Ada Lovelace"]) != []


@pytest.mark.parametrize("text", ["on adalovelacepc", "AdaLovelace2", "ada-lovelace_notes"])
def test_denylist_entries_are_found_joined_to_other_words(text: str) -> None:
    assert find_leaks(text, ["Ada Lovelace"]) != []


def test_letters_of_any_script_count() -> None:
    assert find_leaks("José Núñez wrote this", ["josé núñez"]) != []
    assert find_leaks("Jose Nunez wrote this", ["josé núñez"]) == []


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
    """The value with the leak put somewhere in it: in a string (joined to its neighbours or
    not), a new item or a key."""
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
        before, after = rng.choice([(" ", " "), ("", ""), ("\\n", ""), ("-v", ":"), (".", "/")])
        if "@" in leak and not after:
            after = ">"  # an address ends where a word can't go on ("x@y.org7" is no address)
        return value[:cut] + before + leak + after + value[cut:]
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


def test_the_committed_seed_has_no_leaks() -> None:
    denylist = DENYLIST.read_text(encoding="utf-8").splitlines() if DENYLIST.exists() else []
    seed = json.loads(SEED.read_text(encoding="utf-8"))
    assert find_leaks(seed, denylist) == []
    assert find_unredacted(seed, REDACTOR) == []  # a pattern added since would fail here


# --- what today's redactor would still catch ---------------------------------------------------


def test_text_todays_redactor_would_change_is_found_by_kind_never_quoted() -> None:
    token = "ghp_" + "Z9y8" * 9
    (finding,) = find_unredacted(seed_of({"output": f"token={token}"}), REDACTOR)
    assert finding.startswith("runs[0].spans[0].output: would be redacted today (")
    assert token not in finding


def test_rules_that_read_a_key_name_run_too() -> None:
    (finding,) = find_unredacted(seed_of({"input": {"password": "Hunter22!x"}}), REDACTOR)
    assert finding.startswith("runs[0].spans[0].input: would be redacted today (")
    assert "Hunter22" not in finding


def test_already_redacted_and_clean_text_pass() -> None:
    placeholder = REDACTOR.redact("token ghp_" + "Z9y8" * 9).value
    clean = seed_of({"input": placeholder, "output": "labels: ui, milestone 5"})
    assert find_unredacted(clean, REDACTOR) == []


# --- exempt spans: only a match inside one is skipped (fix review 2) ----------------------


@pytest.mark.parametrize(
    "text",
    [
        "http://localhost:5173/@fs/C:/Users/x/app.ts",  # a drive path inside a web address
        "https://example.org/search?cwd=/home/x",  # a folder in a query string
        "https://example.org/a#/Users/x/",  # or a fragment
        "/Users/home/afr/x",  # the allowlisted container home inside a real one
        "https://example.org,/home/someone/x",  # punctuation ends a web address
        "(https://example.org)/home/x/",
        "https://x.org/a;/Users/x/",
        "https://x.org/a|/home/x/",
        r"C:\/Users\/x\/a.py",  # slashes escaped as in JSON text
        r"\/home\/x\/a.py",
    ],
)
def test_a_home_folder_beside_or_inside_an_exempt_span_is_found(text: str) -> None:
    assert find_leaks(text) == [": home folder"]


@pytest.mark.parametrize(
    "text", ["https://github.com/users/x/repos", "see https://example.org/home/x/ for more"]
)
def test_a_web_addresses_own_path_is_still_not_a_home_folder(text: str) -> None:
    assert find_leaks(text) == []


def test_an_email_at_an_ip_address_is_found() -> None:
    assert find_leaks("mail joe@[10.0.0.1] now") == [": email address"]


# --- public strings: skipped before denylist matching -------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "https://github.com/sonicjoy/agent-flight-recorder",
        "SonicJoy/issue-triage-agent",
        "sonicjoy-solutions",  # the whole word, whatever follows it
    ],
)
def test_a_public_string_holding_a_denylisted_name_passes(text: str) -> None:
    assert find_leaks(text, ["sonic"]) == []


@pytest.mark.parametrize(
    "text",
    [
        "sonic's notes",
        "SONIC-PC",
        "sonicjoy and sonic",
        "sonicjoysonic",
        "sonic joy",  # two words that only squash into the public string
        "sonic, joy",
        "github.com/sonicj",  # a public string cut short is not that string
    ],
)
def test_a_denylisted_name_outside_the_public_strings_is_found(text: str) -> None:
    assert find_leaks(text, ["sonic"]) == [": denylist entry"]


@pytest.mark.parametrize(
    ("text", "entry"),
    [
        ("host SONICJOY-PC", "sonicjoy-pc"),
        ("mail from sonicjoy-solutions.example", "sonicjoy-solutions.example"),
        ("see github.com/sonicjoy/agent-flight-recorder", "sonicjoy"),
    ],
)
def test_an_entry_holding_a_public_string_is_still_found(text: str, entry: str) -> None:
    assert entry.replace("-", "").replace(".", "").lower().count(PUBLIC_STRINGS[0])
    assert find_leaks(text, [entry]) == [": denylist entry"]


# --- the exporter's own home folder is rewritten before the check -------------------------

WINDOWS_HOME = r"C:\Users\Ada"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (r"C:\Users\Ada\repo\x.py", r"<home>\repo\x.py"),
        (r"c:\users\ada\repo", r"<home>\repo"),
        (r"C:\\Users\\Ada\\repo", r"<home>\\repo"),  # escaped once, as in JSON text
        ("C:/Users/Ada/repo", "<home>/repo"),
        ("/c/Users/Ada/repo", "<home>/repo"),  # Git Bash
        ("/mnt/c/Users/Ada/repo", "<home>/repo"),  # WSL
        (r'File "C:\Users\Ada\a.py", line 3', r'File "<home>\a.py", line 3'),
        (r"cd C:\Users\Ada", "cd <home>"),
        ("C:\\Users\\Ada\nC:\\Users\\Ada\\b", "<home>\n<home>\\b"),
        (r"C:\/Users\/Ada\/repo", r"<home>\/repo"),  # slashes escaped as in JSON text
        (r"PS C:\Users\Ada> dir", "PS <home>> dir"),
    ],
)
def test_the_exporters_home_is_replaced_however_it_is_written(text: str, expected: str) -> None:
    assert without_home(text, WINDOWS_HOME) == expected
    assert find_leaks(without_home(text, WINDOWS_HOME)) == []


@pytest.mark.parametrize(
    "text",
    [
        r"C:\Users\Adam\repo",
        r"C:\Users\Ada.old\x",
        r"C:\Users\Ada-2\x",
        r"D:\Users\Ada\x",
        r"C:\Users\Ada Lovelace\x",  # folder names hold spaces and brackets too
        r"C:\Users\Ada old\x",
        r"C:\Users\Ada(1)\x",
        r"C:\Users\Ada~1\x",
    ],
)
def test_another_folder_is_left_alone_so_the_check_still_refuses_it(text: str) -> None:
    assert without_home(text, WINDOWS_HOME) == text
    assert find_leaks(text) == [": home folder"]


def test_a_posix_home_is_replaced() -> None:
    assert without_home("/home/ada/x and /home/adam/x", "/home/ada") == "<home>/x and /home/adam/x"


def test_keys_and_nested_values_are_rewritten_and_nothing_else_changes() -> None:
    value = {r"C:\Users\Ada\k": ["C:/Users/Ada/v", 3, None, True], "n": {"d": "ok"}}
    assert without_home(value, WINDOWS_HOME) == {
        r"<home>\k": ["<home>/v", 3, None, True],
        "n": {"d": "ok"},
    }


def test_a_home_with_no_folder_is_refused() -> None:
    with pytest.raises(ValueError, match="home"):
        without_home("x", "C:" + "\\")


HOME_SPELLINGS = [r"C:\Users\Ada", "c:/users/ada", r"C:\\Users\\Ada", "/c/Users/Ada"]


def test_a_planted_home_is_rewritten_anywhere_and_clean_values_are_unchanged() -> None:
    rng = random.Random(30)
    for _ in range(300):
        clean = random_json(rng)
        assert without_home(clean, WINDOWS_HOME) == clean
        # a home ends where a folder name can't go on: "C:\Users\Ada-demo" and "C:\Users\Ada x"
        # are other folders
        leak = rng.choice(HOME_SPELLINGS) + rng.choice([r"\x", "/x", '"', "\n", ">"])
        planted = plant(rng, json.loads(json.dumps(clean)), leak)
        once = without_home(planted, WINDOWS_HOME)
        assert find_leaks(once) == [], (leak, planted)
        assert without_home(once, WINDOWS_HOME) == once  # the placeholder is not rewritten again


def seed_of(span: dict[str, Any]) -> dict[str, Any]:
    run = {"id": "r1", "name": "triage #7", "grades": {"triager.grade": "wrong"}}
    return {"runs": [{"run": run, "spans": [span], "labels": [{"failure_mode": "extra-label"}]}]}
