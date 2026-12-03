"""Exercise connected Assistant turns for the review environment."""

from __future__ import annotations

import json
from pathlib import Path

import httpx

API = "http://127.0.0.1:8020"
EMAIL = "owner.review@atlas-review.example"
PASSWORD = "Review-Owner-Atlas-2"
ORG_SLUG = "atlas-demo"

QUESTIONS = [
    "Good afternoon — can you help me with this workspace?",
    "What industries are our active companies in?",
    "Who owns follow-ups when a lead is marked urgent?",
    "What does the warehouse service overview say about cold-chain handling?",
    "Compare the customer support policy and the consultation policy on response timing.",
    "Are there any overdue tasks I should look at first?",
    "What is the recommended next step for a qualified lead in CRM?",
    "Cite one internal document that mentions onboarding checklist steps.",
]


def main() -> int:
    client = httpx.Client(base_url=API, timeout=90.0, follow_redirects=True)
    login = client.post(
        "/api/v1/auth/login",
        json={"email": EMAIL, "password": PASSWORD},
    )
    login.raise_for_status()
    csrf = login.json()["csrf_token"]
    me = client.get("/api/v1/auth/me", headers={"X-CSRF-Token": csrf})
    me.raise_for_status()
    organization_id = next(
        row["organization_id"]
        for row in me.json()["memberships"]
        if row["organization_slug"] == ORG_SLUG
    )
    headers = {"X-CSRF-Token": csrf, "X-Organization-Id": organization_id}
    conv = client.post(
        f"/api/v1/organizations/{organization_id}/conversations",
        headers=headers,
        json={"title": "Owner review transcript"},
    )
    conv.raise_for_status()
    conversation_id = conv.json()["id"]
    transcript: list[dict[str, str]] = []
    failed = 0
    for question in QUESTIONS:
        turn = client.post(
            f"/api/v1/organizations/{organization_id}/conversations/{conversation_id}/messages",
            headers=headers,
            json={"content": question},
        )
        turn.raise_for_status()
        payload = turn.json()
        answer = payload.get("message", {}).get("content", "")[:2000]
        abstain = "could not confirm" in answer.casefold()
        reasoning_leak = any(
            marker in answer.casefold()
            for marker in ("reasoning:", "let me think step by step", "</think>")
        )
        if reasoning_leak:
            failed += 1
        transcript.append(
            {
                "question": question,
                "answer": answer,
                "grounding": payload.get("grounding", ""),
                "abstained": str(abstain),
                "reasoning_leak": str(reasoning_leak),
                "document_titles": payload.get("citations", []),
            }
        )
    follow_up = client.post(
        f"/api/v1/organizations/{organization_id}/conversations/{conversation_id}/messages",
        headers=headers,
        json={
            "content": (
                "You mentioned cold-chain handling — how quickly must consultations be "
                "acknowledged under our policy?"
            ),
        },
    )
    follow_up.raise_for_status()
    follow_payload = follow_up.json()
    transcript.append(
        {
            "question": "How long do we have to acknowledge consultations under that policy?",
            "answer": follow_payload.get("message", {}).get("content", "")[:2000],
            "grounding": follow_payload.get("grounding", ""),
            "abstained": str(
                "could not confirm"
                in follow_payload.get("message", {}).get("content", "").casefold()
            ),
        }
    )
    out = Path(__file__).resolve().parents[4] / "var" / "review" / "assistant-transcript.json"
    payload = {"model_env": "ATLAS_LLM_PROVIDER", "transcript": transcript}
    out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"transcript={out} policy_abstains={failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
