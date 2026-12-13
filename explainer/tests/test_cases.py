import pathlib

import pytest

from casefile import run_case

CASES_DIR = pathlib.Path(__file__).parent / "cases"
CASES = sorted(p for p in CASES_DIR.iterdir() if p.is_dir()) if CASES_DIR.exists() else []


def test_corpus_is_not_empty():
    assert CASES, "no case folders found under explainer/tests/cases"


@pytest.mark.parametrize("case", CASES, ids=lambda p: p.name)
def test_case(case):
    r = run_case(case)
    exp = r.expected
    assert exp, f"{case.name}: expected.json is missing or empty"
    assert r.reason == exp["reason"], f"\n{r.contract}"
    if "fix_contains" in exp:
        assert exp["fix_contains"].lower() in r.fix.lower(), f"\n{r.contract}"
    if "why_contains" in exp:
        assert exp["why_contains"].lower() in r.why.lower(), f"\n{r.contract}"
    if "agrees" in exp:
        assert r.diagnosis.agrees is exp["agrees"], f"\n{r.contract}"
    if "confidence" in exp:
        assert r.confidence.startswith(exp["confidence"]), f"\n{r.contract}"
    lines = r.contract.splitlines()
    assert len(lines) == 4, "output contract must be exactly four lines"
    assert [l.split(" ", 1)[0] for l in lines[1:]] == ["Why:", "Fix:", "Confidence:"]
