"""Fresh-thread connected assistant checks (generalization beyond the scripted battery)."""

from __future__ import annotations

import json
import re
from typing import Any

from app.scripts.review_client import _REPO_ROOT, open_review_session

FRESH_CHECKS: list[dict[str, Any]] = [
    {
        "content": (
            "According to Warehouse service overview, how is cold-chain cargo handled "
            "in chilled bays?"
        ),
        "any_tokens": ("chilled", "cold", "temperature", "logging", "cargo"),
        "require_sources": True,
    },
    {
        "content": "What are the onboarding checklist steps in our warehouse overview document?",
        "any_tokens": ("contract", "survey", "credentials", "checklist", "onboarding"),
        "require_sources": True,
    },
    {
        "content": (
            "Under consultation response policy, how quickly must consultations be acknowledged?"
        ),
        "any_tokens": ("business day", "acknowledg", "consultation"),
        "require_sources": True,
    },
]


def _titles(payload: dict) -> list[str]:
    message = payload.get("message") or {}
    return [
        *(source.get("title") for source in message.get("sources") or [] if source.get("title"))
    ]


def main() -> int:
    client, organization_id, headers = open_review_session(timeout=120.0)
    transcript: list[dict[str, object]] = []
    failures = 0
    for spec in FRESH_CHECKS:
        conv = client.post(
            f"/api/v1/organizations/{organization_id}/conversations",
            headers=headers,
            json={"title": "Fresh verification"},
        ).json()["id"]
        response = client.post(
            f"/api/v1/organizations/{organization_id}/conversations/{conv}/messages",
            headers=headers,
            json={"content": spec["content"]},
        ).json()
        answer = (response.get("message") or {}).get("content") or ""
        lowered = answer.casefold()
        row_failures: list[str] = []
        if len(answer.strip()) < 25:
            row_failures.append("answer_too_short")
        if spec.get("require_sources") and not _titles(response):
            row_failures.append("missing_sources")
        if spec.get("any_tokens") and not any(token in lowered for token in spec["any_tokens"]):
            row_failures.append("missing_expected_fact")
        if re.search(r"could not confirm", lowered):
            row_failures.append("abstained")
        failures += len(row_failures)
        transcript.append(
            {
                "question": spec["content"],
                "answer": answer,
                "sources": _titles(response),
                "failures": row_failures,
            }
        )
    out = _REPO_ROOT / "var" / "review" / "assistant-fresh-transcript.json"
    out.write_text(json.dumps({"transcript": transcript, "failures": failures}, indent=2))
    print(f"fresh_transcript={out} failures={failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
