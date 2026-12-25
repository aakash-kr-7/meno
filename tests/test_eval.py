"""Retrieval may not get worse than the numbers in docs/DESIGN.md."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "evals"))
import run

from meno import search

HELD_OUT = ["mobile", "infra"]


def test_unasked():
    r = run.measure(HELD_OUT, search.UNASKED, 3)
    assert r["all"] >= 0.70 and r["silent"] >= 0.80


def test_pasted_text_and_tiny_projects():
    pasted, tiny = run.hard_cases()
    assert pasted >= 0.85 and tiny >= 0.95


def test_asked():
    r = run.measure(HELD_OUT, search.ASKED, 5)
    assert r["all"] >= 0.78 and r["silent"] >= 0.65
    assert r["reversal caught"] >= 0.75 and r["needless question"] <= 0.10
