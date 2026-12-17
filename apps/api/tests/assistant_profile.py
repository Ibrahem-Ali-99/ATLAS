"""Statement and latency profile of Assistant turns (measurement only, no assertions)."""

import re
import time
from collections import Counter
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.orm import Session

from tests.knowledge_eval import SpyChat, seed_crm, seed_knowledge_world

QUESTIONS = {
    "crm_summary": "Summarize Aldwych Foods.",
    "crm_follow_up": "What about their open opportunities?",
    "workspace_list": "Which active leads have no assigned owner?",
    "prioritization": "Which opportunities should we prioritize?",
    "knowledge_only": "Which onboarding requirements apply to new customers?",
    "mixed": "Which onboarding requirements apply to Aldwych Foods?",
    "mixed_request_match": "Does Corvin Pharma's request match our documented service offering?",
    "legacy_customers": "Who are our customers?",
}
_TABLE = re.compile(r"\bFROM\s+([a-z_]+)", re.IGNORECASE)


def profile(client: TestClient, db: Session) -> dict[str, Any]:
    from app.integrations.language import get_chat_client

    world = seed_knowledge_world(client, db)
    seed_crm(db, world)
    client.app.dependency_overrides[get_chat_client] = lambda: SpyChat()
    created = client.post(
        f"/api/v1/organizations/{world.org}/conversations", json={}, headers=world.headers
    )
    url = f"/api/v1/organizations/{world.org}/conversations/{created.json()['id']}/messages"
    engine = db.get_bind()
    report: dict[str, Any] = {}
    for name, question in QUESTIONS.items():
        seen: list[str] = []

        def record(_c: Any, _cur: Any, statement: str, *_a: Any, _seen: list[str] = seen) -> None:
            _seen.append(statement)

        event.listen(engine, "before_cursor_execute", record)
        started = time.perf_counter()
        try:
            response = client.post(url, json={"content": question}, headers=world.headers)
        finally:
            event.remove(engine, "before_cursor_execute", record)
        elapsed = (time.perf_counter() - started) * 1000
        tables = Counter(
            match.group(1)
            for statement in seen
            for match in [_TABLE.search(statement)]
            if match is not None
        )
        repeated = Counter(" ".join(statement.split())[:160] for statement in seen)
        report[name] = {
            "status": response.status_code,
            "statements": len(seen),
            "latency_ms": round(elapsed, 1),
            "by_table": dict(tables.most_common(8)),
            "repeated": [
                {"count": count, "sql": sql} for sql, count in repeated.most_common(4) if count > 1
            ],
        }
    return report
