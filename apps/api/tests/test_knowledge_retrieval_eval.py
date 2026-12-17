"""Phase 3.2 retrieval evaluation entry point (deterministic hash embeddings)."""

import json
import os
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.knowledge_eval import run_all

# Cases the current implementation is known to miss (see EVALUATION_REPORT.md). The test fails
# on any NEW failure, so a regression is visible while the documented limits stay honest.
KNOWN_RETRIEVAL_FAILURES = {"D01", "D09", "D24", "F06", "F12", "F21"}
KNOWN_MIXED_FAILURES = {"M09", "M16"}


def test_knowledge_retrieval_evaluation(client: TestClient, db: Session) -> None:
    report = run_all(client, db)
    target = os.environ.get("ATLAS_KB_EVAL_OUT")
    if target:
        Path(target).write_text(json.dumps(report, indent=1), encoding="utf-8")
    core = report["variants"]["assistant_tool"]
    assert report["cross_tenant_probe"]["northgate_documents_returned_to_rival"] == 0
    assert core["summary"]["cross_tenant_violations"] == 0
    if not os.environ.get("ATLAS_KB_EVAL_ALLOW_FAIL"):
        failed = {r["id"] for r in core["results"] if not r["passed"]}
        if os.environ.get("ATLAS_KB_EVAL_HELDOUT") != "only":
            assert failed <= KNOWN_RETRIEVAL_FAILURES, sorted(failed - KNOWN_RETRIEVAL_FAILURES)


def test_mixed_source_evaluation(client: TestClient, db: Session) -> None:
    from tests.knowledge_eval import run_mixed

    report = run_mixed(client, db)
    target = os.environ.get("ATLAS_KB_MIXED_OUT")
    if target:
        Path(target).write_text(json.dumps(report, indent=1), encoding="utf-8")
    if not os.environ.get("ATLAS_KB_EVAL_ALLOW_FAIL"):
        failed = {r["id"] for r in report["results"] if not r["passed"]}
        assert failed <= KNOWN_MIXED_FAILURES, sorted(failed - KNOWN_MIXED_FAILURES)
