"""Score deterministic routing and continuity rewrite on the held-out corpus.

No inference providers are contacted. Intended as a zero-spend smoke check before
connected qualification runs.
"""

from __future__ import annotations

import argparse
import json
import sys

from app.domains.assistant.rewrite import rewrite_question
from app.domains.assistant.routing import route_question
from app.domains.evaluation.intelligence_heldout import (
    build_intelligence_heldout_workspace,
    cases_for_split,
)


def _intent_match(expected: str | None, predicted: str) -> bool | None:
    if expected is None:
        return None
    return predicted == expected


def _rewrite_changed(question: str, history: list[tuple[str, str]]) -> bool:
    if not history:
        return False
    rewritten = rewrite_question(question, history, [])
    return rewritten != question


def run_split(split: str) -> dict[str, object]:
    workspace = build_intelligence_heldout_workspace()
    cases = cases_for_split(split)
    intent_hits = 0
    intent_total = 0
    rewrite_hits = 0
    rewrite_total = 0
    rows: list[dict[str, object]] = []
    for case in cases:
        predicted = route_question(case.request, has_history=bool(case.conversation)).value
        intent_ok = _intent_match(case.expected_intent, predicted)
        if intent_ok is not None:
            intent_total += 1
            if intent_ok:
                intent_hits += 1
        history = list(case.conversation)
        rewritten = rewrite_question(case.request, history, [])
        rewrite_applied = _rewrite_changed(case.request, history)
        if history:
            rewrite_total += 1
            if rewrite_applied:
                rewrite_hits += 1
        rows.append(
            {
                "case_id": case.case_id,
                "category": case.category,
                "predicted_intent": predicted,
                "expected_intent": case.expected_intent,
                "intent_match": intent_ok,
                "rewrite_applied": rewrite_applied,
                "rewritten_query": rewritten,
            }
        )
    return {
        "split": split,
        "corpus_version": workspace.corpus_version,
        "case_count": len(cases),
        "intent_accuracy": (intent_hits / intent_total) if intent_total else None,
        "continuity_rewrite_rate": (rewrite_hits / rewrite_total) if rewrite_total else None,
        "rows": rows,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--split",
        choices=("heldout", "development", "all"),
        default="heldout",
        help="Which corpus split to score (default: heldout).",
    )
    args = parser.parse_args(argv)
    report: dict[str, object]
    if args.split == "all":
        report = {
            "heldout": run_split("heldout"),
            "development": run_split("development"),
        }
    else:
        report = run_split(args.split)
    json.dump(report, sys.stdout, indent=2, sort_keys=True)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
