import json
import os
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from tests.assistant_profile import profile


def test_turn_profile(client: TestClient, db: Session) -> None:
    report = profile(client, db)
    target = os.environ.get("ATLAS_PROFILE_OUT")
    if target:
        Path(target).write_text(json.dumps(report, indent=1), encoding="utf-8")
    assert all(item["status"] == 200 for item in report.values())
    # Ceilings that catch an accidental N+1; measured values are in PERFORMANCE_REPORT.md.
    assert all(item["statements"] < 120 for item in report.values())
