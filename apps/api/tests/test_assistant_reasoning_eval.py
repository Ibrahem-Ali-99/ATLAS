"""Phase 3.1 reasoning evaluation. Writes results when ATLAS_EVAL_OUT is set."""

import json
import os
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.assistant_reasoning import run_all


def test_reasoning_evaluation(client: TestClient, db: Session) -> None:
    report = run_all(client, db)
    target = os.environ.get("ATLAS_EVAL_OUT")
    if target:
        Path(target).write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    failed = [r["id"] for r in report["results"] if not r["passed"]]
    expected = os.environ.get("ATLAS_EVAL_ALLOW_FAIL")
    if expected is None:
        assert not failed, f"failed cases: {failed}"
