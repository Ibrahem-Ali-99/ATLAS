"""Exercise connected Assistant turns for the review environment."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from app.scripts.review_client import (
    _REPO_ROOT,
    load_review_env,
    open_review_session,
    review_api_base,
)

QUESTIONS: list[dict[str, Any]] = [
    {
        "content": "Good afternoon — can you help me with this workspace?",
        "min_len": 40,
        "must_not_abstain": True,
    },
    {
        "content": "What industries are our active companies in?",
        "min_len": 30,
        "any_tokens": (
            "logistics",
            "storage",
            "distribution",
            "advisory",
            "property",
            "general",
            "warehouse",
        ),
    },
    {
        "content": "Who owns follow-ups when a lead is marked urgent?",
        "min_len": 25,
        "any_tokens": ("account owner", "owner", "follow", "escalat", "task", "urgent"),
    },
    {
        "content": "What does the warehouse service overview say about cold-chain handling?",
        "min_len": 40,
        "any_tokens": ("chilled", "cold", "bonded", "ambient", "storage", "handling"),
        "require_citations": True,
    },
    {
        "content": (
            "Compare the consultation response policy and the follow-up standards "
            "on how quickly we respond to customers."
        ),
        "min_len": 50,
        "any_tokens": ("business day", "48 hour", "one business", "consultation"),
    },
    {
        "content": "Are there any overdue tasks I should look at first?",
        "min_len": 25,
        "any_tokens": ("task", "overdue", "due", "follow"),
    },
    {
        "content": "What is the recommended next step for a qualified lead in CRM?",
        "min_len": 20,
        "any_tokens": ("follow", "qualif", "lead", "opportun", "contact", "task", "match", "crm"),
    },
    {
        "content": "Cite one internal document that mentions onboarding checklist steps.",
        "min_len": 30,
        "require_citations": True,
        "any_tokens": ("onboard", "checklist", "10", "15", "business day", "contract"),
    },
]

FOLLOW_UP = {
    "content": (
        "You mentioned cold-chain handling — what must we have signed before a "
        "cold-chain transfer under the consultation response policy?"
    ),
    "min_len": 25,
    "any_tokens": ("signed", "handling sheet", "handling", "cold-chain"),
    "require_citations": True,
}

REASONING_MARKERS = (
    "reasoning:",
    "let me think step by step",
    "</think>",
)


def _source_titles(payload: dict) -> list[str]:
    message = payload.get("message") or {}
    titles: list[str] = []
    for source in message.get("sources") or payload.get("citations") or []:
        if isinstance(source, str):
            titles.append(source)
        elif isinstance(source, dict) and source.get("title"):
            titles.append(str(source["title"]))
    return titles


def _assess_turn(payload: dict, rules: dict[str, Any]) -> list[str]:
    answer = (payload.get("message") or {}).get("content") or ""
    lowered = answer.casefold()
    failures: list[str] = []
    if len(answer.strip()) < rules.get("min_len", 20):
        failures.append("answer_too_short")
    if rules.get("must_not_abstain") and "could not confirm" in lowered:
        failures.append("unexpected_abstain")
    for marker in REASONING_MARKERS:
        if marker in lowered:
            failures.append("reasoning_leak")
            break
    tokens = rules.get("any_tokens") or ()
    if tokens and not any(token in lowered for token in tokens):
        failures.append("missing_expected_fact")
    if rules.get("require_citations"):
        if not _source_titles(payload):
            failures.append("missing_citation")
    grounding = (payload.get("grounding") or "").casefold()
    if grounding and re.search(r"(tool|retriev|document)", grounding):
        if rules.get("require_citations") and not _source_titles(payload):
            failures.append("grounding_without_citation")
    return failures


def _load_review_environment() -> Path:
    explicit = os.environ.get("ATLAS_REVIEW_ENV_FILE")
    if explicit:
        path = Path(explicit)
    else:
        path = next(
            (
                candidate
                for candidate in (
                    _REPO_ROOT / "var" / "experience-recovery" / "review.env",
                    _REPO_ROOT / "var" / "review" / "review.env",
                )
                if candidate.is_file()
            ),
            _REPO_ROOT / "var" / "review" / "review.env",
        )
    load_review_env(path)
    os.environ["ATLAS_REVIEW_ENV_FILE"] = str(path)
    return path


def main() -> int:
    _load_review_environment()
    print(f"review_api={review_api_base()}")
    client, organization_id, headers = open_review_session("atlas-demo", timeout=120.0)
    conv = client.post(
        f"/api/v1/organizations/{organization_id}/conversations",
        headers=headers,
        json={"title": "Summit Lane knowledge and follow-ups"},
    )
    conv.raise_for_status()
    conversation_id = conv.json()["id"]
    transcript: list[dict[str, object]] = []
    total_failures = 0
    for spec in QUESTIONS:
        turn = client.post(
            f"/api/v1/organizations/{organization_id}/conversations/{conversation_id}/messages",
            headers=headers,
            json={"content": spec["content"]},
        )
        turn.raise_for_status()
        payload = turn.json()
        failures = _assess_turn(payload, spec)
        total_failures += len(failures)
        answer = (payload.get("message") or {}).get("content", "")[:2000]
        transcript.append(
            {
                "question": spec["content"],
                "answer": answer,
                "grounding": payload.get("grounding", ""),
                "sources": _source_titles(payload),
                "failures": failures,
            }
        )
    follow_up = client.post(
        f"/api/v1/organizations/{organization_id}/conversations/{conversation_id}/messages",
        headers=headers,
        json={"content": FOLLOW_UP["content"]},
    )
    follow_up.raise_for_status()
    follow_payload = follow_up.json()
    follow_failures = _assess_turn(follow_payload, FOLLOW_UP)
    total_failures += len(follow_failures)
    transcript.append(
        {
            "question": FOLLOW_UP["content"],
            "answer": (follow_payload.get("message") or {}).get("content", "")[:2000],
            "grounding": follow_payload.get("grounding", ""),
            "citations": follow_payload.get("citations", []),
            "failures": follow_failures,
        }
    )
    out = _REPO_ROOT / "var" / "review" / "assistant-transcript.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    payload_out = {
        "model_env": "ATLAS_LLM_PROVIDER",
        "transcript": transcript,
        "failure_count": total_failures,
    }
    out.write_text(json.dumps(payload_out, indent=2), encoding="utf-8")
    print(f"transcript={out} failures={total_failures}")
    return 1 if total_failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
