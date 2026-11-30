"""The committed analyst suite (#23, docs/designs/analyst-eval.md §1): every case's checks are
what the core returns for its input, and no placeholder keeps a key-dependent fingerprint."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from flight_recorder.analyst.core import analyse
from flight_recorder.evals.cases import PLACEHOLDER
from flight_recorder.evals.run import load_suite

ROOT = Path(__file__).resolve().parents[2]
SUITE = ROOT / "evals" / "cases" / "analyst"
CASES = sorted(p for p in SUITE.glob("*.yaml") if p.stem != "suite")


def test_the_suite_holds_the_two_cases_and_names_the_core() -> None:
    suite = load_suite(ROOT / "evals" / "cases", "analyst")

    assert suite.agent == "flight_recorder.analyst.core:analyse"
    assert sorted(case["id"] for case in suite.cases) == ["labelled", "labelled-cut"]
    assert (SUITE / "baseline.json").exists()


@pytest.mark.parametrize("path", CASES, ids=lambda p: p.stem)
def test_a_committed_case_expects_what_the_core_returns(path: Path) -> None:
    case: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    output = analyse(case["input"])

    assert case["input"]["params"]["model"] is None
    assert {c["field"]: c["value"] for c in case["checks"]} == {
        "groups": output["groups"],
        "dropped_groups": output["dropped_groups"],
        "dropped_items": output["dropped_items"],
    }


@pytest.mark.parametrize("path", CASES, ids=lambda p: p.stem)
def test_no_committed_placeholder_keeps_a_fingerprint(path: Path) -> None:
    text = path.read_text(encoding="utf-8")

    assert [m[0] for m in PLACEHOLDER.finditer(text) if m["fp"]] == []


def test_the_cut_case_drops_groups_and_the_labelled_case_carries_the_hand_modes() -> None:
    cut = yaml.safe_load((SUITE / "labelled-cut.yaml").read_text(encoding="utf-8"))
    labelled = yaml.safe_load((SUITE / "labelled.yaml").read_text(encoding="utf-8"))

    assert analyse(cut["input"])["dropped_groups"] >= 1  # the cut is exercised
    assert cut["input"]["items"] == labelled["input"]["items"]
    ids = {item["id"] for item in labelled["input"]["items"]}
    assert set(labelled["hand"]["items"]) <= ids
