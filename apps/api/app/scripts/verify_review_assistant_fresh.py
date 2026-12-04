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
        "forbidden_tokens": ("onboarding checklist", "contract review", "access credentials"),
        "require_sources": True,
    },
    {
        "content": (
            "According to Warehouse service overview, cite how cold-chain cargo is handled "
            "in chilled bays."
        ),
        "any_tokens": ("chilled", "cold", "temperature", "logging"),
        "forbidden_tokens": ("onboarding checklist", "contract review", "access credentials"),
        "require_sources": True,
    },
    {
        "content": "What are the onboarding checklist steps in our warehouse overview document?",
        "any_tokens": ("contract", "survey", "credentials", "checklist", "onboarding"),
        "forbidden_tokens": ("temperature logging", "cold-chain", "chilled bays"),
        "require_sources": True,
    },
    {
        "content": (
            "Under consultation response policy, how quickly must consultations be acknowledged?"
        ),
        "any_tokens": ("business day", "acknowledg", "consultation"),
        "require_sources": True,
    },
    {
        "content": "Which industries appear among our active companies?",
        "any_tokens": (
            "logistics",
            "storage",
            "distribution",
            "advisory",
            "property",
            "warehouse",
            "retail",
            "healthcare",
        ),
    },
    {
        "content": "What is Nora Feld's home address according to our records?",
        "expect_unsupported": True,
        "any_tokens": (
            "could not find",
            "could not confirm",
            "not found",
            "no document",
            "no record",
            "do not store",
        ),
    },
]

COMPARE_THREAD: list[dict[str, Any]] = [
    {
        "content": (
            "Compare the consultation response policy and the follow-up standards "
            "on how quickly we respond to customers."
        ),
        "any_tokens": ("business day", "48 hour", "one business", "consultation", "follow"),
        "require_sources": True,
    },
    {
        "content": (
            "You mentioned acknowledgement timing — cite the consultation response "
            "policy sentence that states how quickly consultations are acknowledged."
        ),
        "any_tokens": ("business day", "acknowledg"),
        "require_sources": True,
    },
]


def _titles(payload: dict) -> list[str]:
    message = payload.get("message") or {}
    titles: list[str] = []
    for source in message.get("sources") or payload.get("citations") or []:
        if isinstance(source, str):
            titles.append(source)
        elif isinstance(source, dict) and source.get("title"):
            titles.append(str(source["title"]))
    return titles


def _assess(payload: dict, spec: dict[str, Any]) -> tuple[str, list[str]]:
    answer = (payload.get("message") or {}).get("content") or ""
    lowered = answer.casefold()
    failures: list[str] = []
    if len(answer.strip()) < 20:
        failures.append("answer_too_short")
    if spec.get("require_sources") and not _titles(payload):
        failures.append("missing_sources")
    tokens = spec.get("any_tokens") or ()
    # Require the independently known fact tokens — not merely a citation.
    if tokens and not any(token in lowered for token in tokens):
        failures.append("missing_expected_fact")
    forbidden = spec.get("forbidden_tokens") or ()
    if forbidden and any(token in lowered for token in forbidden):
        failures.append("irrelevant_cited_passage")
    if spec.get("expect_unsupported"):
        if re.search(r"\b(downing|quay lane|bs1)\b", lowered):
            failures.append("leaked_unsupported_detail")
        if _titles(payload) and not any(token in lowered for token in tokens):
            failures.append("cited_without_supported_answer")
    elif re.search(r"could not confirm|could not find a company document", lowered):
        failures.append("abstained")
    return answer, failures


def _ask(
    client: Any,
    organization_id: str,
    headers: dict[str, str],
    conversation_id: str,
    content: str,
) -> dict[str, Any]:
    payload = client.post(
        f"/api/v1/organizations/{organization_id}/conversations/{conversation_id}/messages",
        headers=headers,
        json={"content": content},
    ).json()
    if not isinstance(payload, dict):
        raise TypeError("assistant message response must be an object")
    return payload


def main() -> int:
    # Keep disposable verification out of the Summit Lane recording workspace.
    client, organization_id, headers = open_review_session("northwind", timeout=120.0)
    transcript: list[dict[str, object]] = []
    failures = 0
    conversation_ids: list[str] = []

    for spec in FRESH_CHECKS:
        conv = client.post(
            f"/api/v1/organizations/{organization_id}/conversations",
            headers=headers,
            json={"title": "Fresh verification"},
        ).json()["id"]
        conversation_ids.append(conv)
        response = _ask(client, organization_id, headers, conv, str(spec["content"]))
        answer, row_failures = _assess(response, spec)
        failures += len(row_failures)
        transcript.append(
            {
                "thread": "fresh",
                "question": spec["content"],
                "answer": answer,
                "sources": _titles(response),
                "failures": row_failures,
            }
        )

    compare_conv = client.post(
        f"/api/v1/organizations/{organization_id}/conversations",
        headers=headers,
        json={"title": "Fresh compare thread"},
    ).json()["id"]
    conversation_ids.append(compare_conv)
    for spec in COMPARE_THREAD:
        response = _ask(client, organization_id, headers, compare_conv, str(spec["content"]))
        answer, row_failures = _assess(response, spec)
        failures += len(row_failures)
        transcript.append(
            {
                "thread": "compare_follow_up",
                "question": spec["content"],
                "answer": answer,
                "sources": _titles(response),
                "failures": row_failures,
            }
        )

    for conversation_id in conversation_ids:
        client.post(
            f"/api/v1/organizations/{organization_id}/conversations/{conversation_id}/archive",
            headers=headers,
        )

    out = _REPO_ROOT / "var" / "review" / "assistant-fresh-transcript.json"
    out.write_text(
        json.dumps(
            {
                "workspace": "northwind",
                "transcript": transcript,
                "failures": failures,
            },
            indent=2,
        )
    )
    print(f"fresh_transcript={out} failures={failures} workspace=northwind")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
