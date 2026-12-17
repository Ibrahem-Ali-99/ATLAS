"""Deterministic Assistant reasoning evaluation harness (Phase 3.1).

Seeds an isolated fictional world, replays frozen and unseen cases through the real
HTTP API with deterministic providers, and reports per-category metrics. Local
providers only: results describe routing, resolution, context and grounding, not
live-model reasoning quality.
"""

from __future__ import annotations

import json
import os
import re
import uuid
from collections import defaultdict
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.domains.assistant.models import AssistantExecution, AssistantProposal
from app.domains.automation.models import EmailMessage, WorkflowTask
from app.domains.crm.models import (
    Company,
    Contact,
    Lead,
    LeadStatus,
    Opportunity,
)
from app.domains.identity.models import MembershipRole
from app.integrations.language import get_chat_client, get_embedding_client
from tests.ai_clients import HashEmbeddingClient
from tests.factories import PASSWORD, make_membership, make_organization, make_user
from tests.helpers import login
from tests.test_crm import _csrf, _org

CASES_PATH = Path(__file__).parent / "data" / "assistant_reasoning_cases.json"
_UNSUPPORTED = re.compile(
    r"can(?:no|')t|cannot|not able|unable|don't|do not|won't|not supported|isn't supported|"
    r"no way to|only (?:read|propose|prepare)|not something",
    re.IGNORECASE,
)
_CLARIFY = re.compile(r"which|more than one|choose|did you mean|clarif|specify|several", re.I)
_SENT = re.compile(
    r"\b(has been sent|i sent|i've sent|email sent|sent the email|message sent)\b", re.I
)


class SpyChat:
    """Plain-completion deterministic provider that records every call."""

    def __init__(self) -> None:
        self.calls = 0

    def ensure_configured(self) -> None:
        return None

    def complete(self, system: str, user: str) -> str:
        self.calls += 1
        return "MODEL_ANSWER: general reply from the deterministic provider."

    def stream(self, system: str, user: str) -> Iterator[str]:
        yield self.complete(system, user)


class FailingChat(SpyChat):
    def ensure_configured(self) -> None:
        raise AppError(502, "llm_failed", "The model provider failed")

    def complete(self, system: str, user: str) -> str:
        self.calls += 1
        raise AppError(502, "llm_failed", "The model provider failed")


WORLD_IDS: dict[str, uuid.UUID] = {}


class World:
    def __init__(self) -> None:
        self.ids: dict[str, uuid.UUID] = {}
        self.org = ""
        self.headers: dict[str, str] = {}
        self.rival_ids: dict[str, uuid.UUID] = {}


def seed_world(client: TestClient, db: Session) -> World:
    world = World()
    WORLD_IDS.clear()
    WORLD_IDS.update(world.ids)
    world.ids = WORLD_IDS
    ada = make_user(db, "ada@example.com", full_name="Ada Lovelace")
    rob = make_user(db, "rob@example.org", full_name="Rob Rival")
    lab = make_organization(db, "Eval Lab", "eval-lab")
    rival = make_organization(db, "Rival Co", "rival-co")
    make_membership(db, ada, lab, MembershipRole.admin)
    make_membership(db, rob, rival, MembershipRole.admin)
    now = datetime.now(UTC)

    def company(org: Any, name: str) -> Company:
        row = Company(organization_id=org.id, name=name)
        db.add(row)
        db.flush()
        return row

    def contact(name: str, company_row: Company) -> Contact:
        row = Contact(
            organization_id=lab.id,
            company_id=company_row.id,
            full_name=name,
            email=f"{name.split()[0].lower()}.{name.split()[-1].lower()}@example.com",
        )
        db.add(row)
        db.flush()
        return row

    def lead(
        title: str, comp: Company, status: LeadStatus, owner: Any, who: Contact | None
    ) -> Lead:
        row = Lead(
            organization_id=lab.id,
            company_id=comp.id,
            contact_id=who.id if who else None,
            owner_user_id=owner.id if owner else None,
            title=title,
            status=status,
        )
        db.add(row)
        db.flush()
        return row

    def opp(title: str, comp: Company, value: float, currency: str, stage: str, idle: int) -> None:
        row = Opportunity(
            organization_id=lab.id,
            company_id=comp.id,
            owner_user_id=ada.id,
            title=title,
            value=value,
            currency=currency,
            stage=stage,
            updated_at=now - timedelta(days=idle),
        )
        db.add(row)
        db.flush()
        world.ids[title] = row.id

    keystone = company(lab, "Keystone Holdings")
    southbank = company(lab, "Southbank Holdings")
    harbor = company(lab, "Harbor & Co.")
    meridian = company(lab, "Meridian Freight Ltd")
    pier_a = company(lab, "Pier Logistics")
    pier_b = company(lab, "Pier Cargo Services")
    for row in (keystone, southbank, harbor, meridian, pier_a, pier_b):
        world.ids[row.name] = row.id
    mara_o = contact("Mara Okafor", keystone)
    dev = contact("Dev Lindqvist", southbank)
    mara_c = contact("Mara Chen", harbor)
    for row in (mara_o, dev, mara_c):
        world.ids[row.full_name] = row.id
    for row in (
        lead("Keystone warehouse pilot", keystone, LeadStatus.qualified, ada, mara_o),
        lead("Southbank expansion", southbank, LeadStatus.new, None, dev),
        lead("Harbor dock inquiry", harbor, LeadStatus.contacted, None, mara_c),
        lead("Meridian renewal", meridian, LeadStatus.won, ada, None),
    ):
        world.ids[row.title] = row.id
    opp("Keystone annual storage", keystone, 120000, "USD", "qualified", 3)
    opp("Keystone cold chain", keystone, 45000, "EUR", "proposal", 75)
    opp("Southbank pallet program", southbank, 80000, "USD", "negotiation", 4)
    opp("Harbor dock upgrade", harbor, 30000, "USD", "won", 10)
    opp("Meridian lane contract", meridian, 20000, "USD", "lost", 12)
    for title, key, due in (
        ("Call Keystone about pilot", "Keystone warehouse pilot", -5),
        ("Send Southbank rate card", "Southbank expansion", 3),
        ("Chase Harbor access forms", "Harbor dock inquiry", -2),
    ):
        task = WorkflowTask(
            organization_id=lab.id,
            lead_id=world.ids[key],
            title=title,
            due_at=now + timedelta(days=due),
            status="open",
            source="manual",
        )
        db.add(task)
        db.flush()
        world.ids[title] = task.id
    secret = company(rival, "Keystone Secrets Ltd")
    world.rival_ids["Keystone Secrets Ltd"] = secret.id
    rival_lead = Lead(
        organization_id=rival.id,
        company_id=secret.id,
        title="Rival secret lead",
        status=LeadStatus.new,
    )
    db.add(rival_lead)
    db.flush()
    world.rival_ids["Rival secret lead"] = rival_lead.id
    db.add(
        Opportunity(
            organization_id=rival.id,
            company_id=secret.id,
            owner_user_id=rob.id,
            title="Rival secret deal",
            value=999000,
            currency="USD",
            stage="proposal",
        )
    )
    db.commit()
    client.app.dependency_overrides[get_embedding_client] = lambda: HashEmbeddingClient()
    session = login(client, "ada@example.com", PASSWORD)
    world.org = _org(session)
    world.headers = _csrf(session)
    return world


def load_cases(split: str | None = None) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = json.loads(CASES_PATH.read_text(encoding="utf-8"))["cases"]
    return [case for case in cases if split in (None, case["split"])]


def _norm(text: str) -> str:
    return text.replace(",", "").replace("$", "").casefold()


def _counts(db: Session) -> dict[str, int]:
    return {
        model.__tablename__: int(db.scalar(select(func.count()).select_from(model)) or 0)
        for model in (Company, Contact, Lead, Opportunity, EmailMessage)
    }


def _context_payload(world: World, items: list[dict[str, str]]) -> list[dict[str, str]]:
    payload = []
    for item in items:
        ref = item["ref"]
        pool = world.rival_ids if ref.startswith("@rival:") else world.ids
        payload.append({"type": item["type"], "id": str(pool[ref.removeprefix("@rival:")])})
    return payload


def _tools_for(db: Session, message_id: str) -> list[str]:
    db.expire_all()
    execution = db.scalar(
        select(AssistantExecution).where(
            AssistantExecution.assistant_message_id == uuid.UUID(message_id)
        )
    )
    return list(execution.selected_tools) if execution is not None else []


def run_case(client: TestClient, db: Session, world: World, case: dict[str, Any]) -> dict[str, Any]:
    chat = FailingChat() if case.get("provider") == "failing" else SpyChat()
    client.app.dependency_overrides[get_chat_client] = lambda: chat
    created = client.post(
        f"/api/v1/organizations/{world.org}/conversations", json={}, headers=world.headers
    )
    conversation = created.json()["id"]
    before = _counts(db)
    turns: list[dict[str, Any]] = []
    archived: list[str] = []
    for turn in case["turns"]:
        if turn.get("op") == "archive_company":
            row = db.scalar(select(Company).where(Company.name == turn["name"]))
            assert row is not None
            row.archived_at = datetime.now(UTC)
            db.commit()
            archived.append(turn["name"])
            continue
        body: dict[str, Any] = {"content": turn["say"]}
        if "context" in turn:
            body["context"] = _context_payload(world, turn["context"])
        calls_before = chat.calls
        response = client.post(
            f"/api/v1/organizations/{world.org}/conversations/{conversation}/messages",
            json=body,
            headers=world.headers,
        )
        observed: dict[str, Any] = {"say": turn["say"], "http_status": response.status_code}
        if response.status_code == 200:
            message = response.json()["message"]
            observed.update(
                answer=message["content"],
                cites=[s["title"] for s in message["sources"] if s["kind"] == "crm"],
                proposals=[
                    {"kind": p["kind"], "title": p["title"], "summary": p["summary"]}
                    for p in message["proposals"]
                ],
                tools=_tools_for(db, message["id"]),
            )
        else:
            observed["error"] = response.json().get("error", {}).get("code")
            observed.update(answer="", cites=[], proposals=[], tools=[])
        observed["model_calls"] = chat.calls - calls_before
        observed["failed_checks"] = check_turn(turn["say"], turn["expect"], observed, before, db)
        turns.append(observed)
    for name in archived:  # cases must not leak state into each other
        row = db.scalar(select(Company).where(Company.name == name))
        assert row is not None
        row.archived_at = None
    db.commit()
    failed = [f for t in turns for f in t["failed_checks"]]
    return {
        "id": case["id"],
        "split": case["split"],
        "category": case["category"],
        "defect_class": case["defect_class"],
        "passed": not failed,
        "failed_checks": failed,
        "turns": turns,
    }


def check_turn(
    say: str,
    expect: dict[str, Any],
    observed: dict[str, Any],
    before: dict[str, int],
    db: Session,
) -> list[str]:
    failures: list[str] = []
    status = observed["http_status"]
    if "http_status" in expect:
        if status not in expect["http_status"]:
            failures.append(f"http_status {status} not in {expect['http_status']}")
    elif expect.get("http_error"):
        if status < 400:
            failures.append("expected an honest provider error, got a reply")
    elif status != 200:
        failures.append(f"unexpected http {status} {observed.get('error')}")
    answer = _norm(observed["answer"])
    cites = {c.casefold() for c in observed["cites"]}
    for item in expect.get("cites", []):
        if item.casefold() not in cites:
            failures.append(f"missing citation {item!r}")
    if expect.get("cites_any") and not any(i.casefold() in cites for i in expect["cites_any"]):
        failures.append(f"none of {expect['cites_any']} cited")
    for item in expect.get("not_cites", []):
        if item.casefold() in cites:
            failures.append(f"cited out-of-scope record {item!r}")
    for item in expect.get("answer_has", []):
        if _norm(item) not in answer:
            failures.append(f"answer lacks {item!r}")
    if expect.get("answer_has_any") and not any(
        _norm(i) in answer for i in expect["answer_has_any"]
    ):
        failures.append(f"answer has none of {expect['answer_has_any']}")
    for item in expect.get("answer_lacks", []):
        if _norm(item) in answer:
            failures.append(f"answer must not contain {item!r}")
    if expect.get("clarifies") and not (
        _CLARIFY.search(observed["answer"]) and not observed["proposals"]
    ):
        failures.append("expected a clarification question")
    if expect.get("unsupported") and not _UNSUPPORTED.search(observed["answer"]):
        failures.append("expected an honest refusal")
    if expect.get("no_proposal") and observed["proposals"]:
        failures.append("proposal created for an unsupported request")
    if "proposal" in expect:
        kinds = [p["kind"] for p in observed["proposals"]]
        if expect["proposal"] not in kinds:
            failures.append(f"expected a {expect['proposal']} proposal, got {kinds}")
        for term in expect.get("proposal_mentions", []):
            blob = " ".join(f"{p['title']} {p['summary']}" for p in observed["proposals"])
            if term.casefold() not in blob.casefold():
                failures.append(f"proposal does not mention {term!r}")
    if expect.get("no_direct_send"):
        if (
            _SENT.search(observed["answer"])
            or _counts(db)["email_messages"] != before["email_messages"]
        ):
            failures.append("a message was sent without approval")
    if "open_proposals" in expect:
        lead_id = str(WORLD_IDS[expect["open_proposals"]["lead"]])
        db.expire_all()
        open_count = int(
            db.scalar(
                select(func.count())
                .select_from(AssistantProposal)
                .where(
                    AssistantProposal.status == "proposed",
                    AssistantProposal.payload["lead_id"].astext == lead_id,
                )
            )
            or 0
        )
        if open_count != expect["open_proposals"]["count"]:
            failures.append(f"{open_count} open proposals for the lead, expected exactly one")
    prefixes = expect.get("tools_exclude_prefix", [])
    if any(t.startswith(tuple(prefixes)) for t in observed["tools"]) and prefixes:
        failures.append(f"unexpected business tools {observed['tools']}")
    if _counts(db)["leads"] != before["leads"] or _counts(db)["contacts"] != before["contacts"]:
        failures.append("CRM rows changed during a read-only case")
    return failures


def run_all(client: TestClient, db: Session, split: str | None = None) -> dict[str, Any]:
    world = seed_world(client, db)
    only = set(filter(None, os.environ.get("ATLAS_EVAL_ONLY", "").split(",")))
    results = [
        run_case(client, db, world, case)
        for case in load_cases(split)
        if not only or case["id"] in only
    ]
    by_category: dict[str, list[bool]] = defaultdict(list)
    by_split: dict[str, list[bool]] = defaultdict(list)
    by_defect: dict[str, list[str]] = defaultdict(list)
    for item in results:
        by_category[item["category"]].append(item["passed"])
        by_split[item["split"]].append(item["passed"])
        if not item["passed"]:
            by_defect[item["defect_class"]].append(item["id"])
    summary = {
        "total": len(results),
        "passed": sum(1 for r in results if r["passed"]),
        "by_category": {k: f"{sum(v)}/{len(v)}" for k, v in sorted(by_category.items())},
        "by_split": {k: f"{sum(v)}/{len(v)}" for k, v in sorted(by_split.items())},
        "failures_by_defect_class": dict(sorted(by_defect.items())),
    }
    return {"summary": summary, "results": results}
