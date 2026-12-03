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
    "Hello",
    "How are you?",
    "What time is it?",
    "What is the difference between a lead and an opportunity?",
    "What does our consultation policy say?",
    "Compare our consultation policy with our follow-up standards.",
    "Which customers need attention today?",
    "Name one company in this workspace and its industry.",
    "What warehouse services do we describe in knowledge?",
    "Summarize what I should prioritize this week based on leads and tasks.",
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
        if abstain and "policy" in question.casefold():
            failed += 1
        transcript.append(
            {
                "question": question,
                "answer": answer,
                "grounding": payload.get("grounding", ""),
                "abstained": str(abstain),
            }
        )
    follow_up = client.post(
        f"/api/v1/organizations/{organization_id}/conversations/{conversation_id}/messages",
        headers=headers,
        json={"content": "How long do we have to acknowledge consultations under that policy?"},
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
