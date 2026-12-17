"""The known-miss guard must fail on anything other than the recorded misses."""

import copy
from typing import Any

from tests.knowledge_eval import KNOWN_MIXED_MISSES, known_miss_problems


def _results() -> list[dict[str, Any]]:
    misses = [
        {"id": case_id, "passed": False, "turns": [{"failed_checks": list(miss["failed_checks"])}]}
        for case_id, miss in KNOWN_MIXED_MISSES.items()
    ]
    return [{"id": "M01", "passed": True, "turns": [{"failed_checks": []}]}, *misses]


def _with(case_id: str, passed: bool, checks: list[str]) -> list[dict[str, Any]]:
    results = copy.deepcopy(_results())
    for item in results:
        if item["id"] == case_id:
            item["passed"] = passed
            item["turns"] = [{"failed_checks": checks}]
    return results


def test_exactly_the_recorded_misses_are_accepted() -> None:
    assert known_miss_problems(_results()) == []


def test_an_additional_miss_is_a_regression() -> None:
    assert known_miss_problems(_with("M01", False, ["answer lacks 'x'"])) == [
        "M01: new miss [\"answer lacks 'x'\"]"
    ]


def test_an_unexpected_pass_is_flagged_for_review() -> None:
    assert known_miss_problems(_with("M03", True, [])) == [
        "M03: unexpected pass, review and remove it from the known misses"
    ]


def test_a_known_miss_that_fails_further_is_a_regression() -> None:
    checks = [*KNOWN_MIXED_MISSES["M19"]["failed_checks"], "cites a forbidden document"]
    [problem] = known_miss_problems(_with("M19", False, checks))
    assert problem.startswith("M19: failed checks changed")


def test_a_known_miss_must_still_run() -> None:
    results = [item for item in _results() if item["id"] != "M03"]
    assert known_miss_problems(results) == ["M03: known miss did not run"]
