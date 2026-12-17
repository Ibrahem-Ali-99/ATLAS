import uuid
from contextvars import ContextVar, Token
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from langgraph.graph import END, START, StateGraph
from langgraph.types import RetryPolicy, interrupt
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.orm import Session
from typing_extensions import TypedDict

from app.core.errors import AppError
from app.domains.agents.events import add_event
from app.domains.agents.models import AgentRun, RunStatus
from app.domains.approvals.models import ActionType, ApprovalStatus
from app.domains.approvals.service import create_approval, execute_decisions, list_for_run
from app.domains.crm import service as crm
from app.domains.knowledge.attribution import attribute_answer
from app.integrations.business_mcp import BusinessTools, TransientToolError
from app.integrations.calendar import calendar_adapter
from app.integrations.language import ChatClient

CLASSIFY_SYSTEM = (
    "Return one JSON object with the keys category, contact_name, company_name, "
    "summary, lead_title, and draft_response. Do not include any other text."
)

NODE_NAMES = (
    "load_inquiry",
    "classify",
    "retrieve_knowledge",
    "lookup_customer",
    "qualify",
    "propose",
    "await_approval",
    "execute",
    "record_outcome",
)


def retry_tool_error(exc: Exception) -> bool:
    return isinstance(exc, TransientToolError)


TOOL_RETRY = RetryPolicy(
    initial_interval=0.05,
    backoff_factor=1.0,
    max_interval=0.05,
    max_attempts=3,
    jitter=False,
    retry_on=retry_tool_error,
)


class AgentState(TypedDict, total=False):
    subject: str
    body: str
    inquiry_company_id: str | None
    inquiry_lead_id: str | None
    category: str
    contact_name: str
    company_name: str
    summary: str
    lead_title: str
    draft_response: str
    knowledge: list[dict[str, Any]]
    contact_id: str | None
    contact_email: str | None
    contact_company_id: str | None
    existing_lead_id: str | None
    recipient_issue: str | None
    qualification: str
    approval_ids: list[str]
    outcome: str


class Classification(BaseModel):
    category: str = Field(min_length=1, max_length=80)
    contact_name: str = Field(min_length=1, max_length=200)
    company_name: str = Field(default="", max_length=200)
    summary: str = Field(min_length=1, max_length=1000)
    lead_title: str = Field(min_length=1, max_length=200)
    draft_response: str = Field(min_length=1, max_length=4000)


@dataclass
class RunContext:
    db: Session
    organization_id: uuid.UUID
    actor_user_id: uuid.UUID
    run_id: uuid.UUID
    chat: ChatClient
    tools: BusinessTools


_current: ContextVar[RunContext] = ContextVar("atlas_agent_run")


def bind_run(context: RunContext) -> Token[RunContext]:
    return _current.set(context)


def release_run(token: Token[RunContext]) -> None:
    _current.reset(token)


def build_graph() -> Any:
    # Node functions return a partial state. LangGraph merges it; mypy cannot.
    graph: Any = StateGraph(AgentState)
    graph.add_node("load_inquiry", load_inquiry)
    graph.add_node("classify", classify)
    graph.add_node("retrieve_knowledge", retrieve_knowledge, retry_policy=TOOL_RETRY)
    graph.add_node("lookup_customer", lookup_customer, retry_policy=TOOL_RETRY)
    graph.add_node("qualify", qualify)
    graph.add_node("propose", propose)
    graph.add_node("await_approval", await_approval)
    graph.add_node("execute", execute)
    graph.add_node("record_outcome", record_outcome)
    previous = START
    for name in NODE_NAMES:
        graph.add_edge(previous, name)
        previous = name
    graph.add_edge(previous, END)
    return graph


def load_inquiry(_state: AgentState) -> dict[str, Any]:
    ctx = _current.get()
    run = _run(ctx)
    inquiry = crm.get_inquiry(ctx.db, ctx.organization_id, run.inquiry_id)
    add_event(ctx.db, run, "load_inquiry", "succeeded", {"inquiry_id": str(inquiry.id)})
    return {
        "subject": inquiry.subject,
        "body": inquiry.body,
        "inquiry_company_id": str(inquiry.company_id) if inquiry.company_id else None,
        "inquiry_lead_id": str(inquiry.lead_id) if inquiry.lead_id else None,
    }


def classify(state: AgentState) -> dict[str, Any]:
    ctx = _current.get()
    run = _run(ctx)
    ctx.chat.ensure_configured()
    limit = getattr(ctx.chat, "limit_output", None)
    if callable(limit):
        limit(1200)
    prompt = f"Subject: {state['subject']}\n\n{state['body']}"
    parsed: Classification | None = None
    last_exc: AppError | None = None
    for suffix in ("", "\n\nReturn one JSON object only with the requested keys."):
        try:
            raw = ctx.chat.complete(CLASSIFY_SYSTEM, prompt + suffix)
            parsed = _parse_classification(raw)
            break
        except AppError as exc:
            last_exc = exc
    if parsed is None:
        parsed = _classification_fallback(state, last_exc)
    add_event(
        ctx.db,
        run,
        "classify",
        "succeeded",
        {"category": parsed.category, "contact_name": parsed.contact_name},
    )
    return parsed.model_dump()


def retrieve_knowledge(state: AgentState) -> dict[str, Any]:
    ctx = _current.get()
    run = _run(ctx)
    hits = ctx.tools.search_company_knowledge(f"{state['subject']}\n{state['body']}")
    add_event(
        ctx.db,
        run,
        "retrieve_knowledge",
        "succeeded",
        {
            "hits": [_hit_summary(hit) for hit in hits],
            "evidence": [_hit_summary(hit) for hit in _supporting_hits(state, hits)],
        },
    )
    return {"knowledge": hits}


def lookup_customer(state: AgentState) -> dict[str, Any]:
    """Resolve the customer by record id first; a name is only used when it is unambiguous."""

    ctx = _current.get()
    run = _run(ctx)
    existing: str | None = None
    contact_id: str | None = None
    contact_email: str | None = None
    company_id: str | None = None
    issue: str | None = None
    linked_contact: str | None = None

    inquiry_lead = state.get("inquiry_lead_id")
    if inquiry_lead:
        lead = ctx.tools.get_lead(inquiry_lead)
        if isinstance(lead.get("id"), str):
            existing = lead["id"]
            linked_contact = lead.get("contact_id")

    if linked_contact:
        contact = crm.get_contact(ctx.db, ctx.organization_id, uuid.UUID(linked_contact))
        if contact.archived_at is not None:
            issue = "record_unavailable"
        else:
            contact_id = str(contact.id)
            contact_email = contact.email
            company_id = str(contact.company_id) if contact.company_id else None
    else:
        found = ctx.tools.find_contact(state["contact_name"]) or {}
        if found.get("ambiguous"):
            issue = "recipient_ambiguous"
        elif isinstance(found.get("id"), str):
            contact_id = found["id"]
            contact_email = found.get("email")
            company_id = found.get("company_id")
            if existing is None and isinstance(found.get("lead_id"), str):
                lead = ctx.tools.get_lead(found["lead_id"])
                existing = lead.get("id")
    if issue is None and not contact_email:
        issue = "recipient_missing"

    add_event(
        ctx.db,
        run,
        "lookup_customer",
        "succeeded",
        {"contact_id": contact_id, "lead_id": existing, "recipient_issue": issue},
    )
    return {
        "contact_id": contact_id,
        "contact_email": contact_email,
        "contact_company_id": company_id,
        "existing_lead_id": existing,
        "recipient_issue": issue,
    }


def qualify(state: AgentState) -> dict[str, Any]:
    ctx = _current.get()
    run = _run(ctx)
    matched = bool(state.get("contact_id") or state.get("knowledge"))
    qualification = "qualified" if matched else "unqualified"
    run.qualification = qualification
    ctx.db.commit()
    add_event(ctx.db, run, "qualify", "succeeded", {"qualification": qualification})
    return {"qualification": qualification}


def propose(state: AgentState) -> dict[str, Any]:
    ctx = _current.get()
    run = _run(ctx)
    existing = list_for_run(ctx.db, ctx.organization_id, ctx.run_id)
    if len(existing) >= 3:
        return {"approval_ids": [str(item.id) for item in existing]}
    present = {item.action_type for item in existing}
    position = max((item.position for item in existing), default=-1) + 1
    lead_status = "qualified" if state.get("qualification") == "qualified" else "unqualified"
    lead_action, lead_payload = _lead_proposal(state, lead_status)
    proposals: list[tuple[ActionType, dict[str, Any]]] = [
        (lead_action, lead_payload),
        (
            ActionType.prepare_customer_response,
            {
                "attach_to": "run_lead",
                "lead_id": state.get("existing_lead_id"),
                "contact_id": state.get("contact_id"),
                "recipient_snapshot": state.get("contact_email"),
                "to": state.get("contact_email"),
                **(
                    {"recipient_issue": state.get("recipient_issue")}
                    if state.get("recipient_issue")
                    else {}
                ),
                "subject": state["lead_title"][:200],
                "body": state["draft_response"],
            },
        ),
    ]
    slot = _next_open_appointment(ctx.db, ctx.organization_id)
    if slot is not None:
        starts_at, ends_at = slot
        proposals.append(
            (
                ActionType.request_appointment,
                {
                    "attach_to": "run_lead",
                    "lead_id": state.get("existing_lead_id"),
                    "body": (
                        f"Appointment requested: {state['summary']}\n"
                        f"Proposed time: {starts_at.isoformat()} to {ends_at.isoformat()}"
                    )[:4000],
                    "starts_at": starts_at.isoformat(),
                    "ends_at": ends_at.isoformat(),
                },
            )
        )
    created = list(existing)
    for action, payload in proposals:
        if action in present:
            continue
        created.append(
            create_approval(
                ctx.db,
                organization_id=ctx.organization_id,
                run_id=ctx.run_id,
                requested_by=ctx.actor_user_id,
                action_type=action,
                payload=payload,
                position=position,
            )
        )
        position += 1
    run.status = RunStatus.awaiting_approval
    ctx.db.commit()
    add_event(
        ctx.db,
        run,
        "propose",
        "succeeded",
        {"actions": [item.action_type.value for item in created]},
    )
    return {"approval_ids": [str(item.id) for item in created]}


def await_approval(state: AgentState) -> dict[str, Any]:
    """Stop until a person decides. The model has no approval tool."""

    ctx = _current.get()
    run = _run(ctx)
    if _pending(ctx):
        run.status = RunStatus.awaiting_approval
        ctx.db.commit()
        add_event(
            ctx.db,
            run,
            "await_approval",
            "paused",
            {"approval_ids": state.get("approval_ids", [])},
        )
        interrupt({"approval_ids": state.get("approval_ids", [])})
    if _pending(ctx):
        interrupt({"approval_ids": state.get("approval_ids", [])})
    add_event(ctx.db, run, "await_approval", "succeeded", {})
    return {}


def execute(_state: AgentState) -> dict[str, Any]:
    ctx = _current.get()
    run = _run(ctx)
    executed, rejected, failed = execute_decisions(ctx.db, ctx.organization_id, ctx.run_id)
    outcome = f"{executed} executed, {rejected} rejected, {failed} failed"
    add_event(
        ctx.db,
        run,
        "execute",
        "failed" if failed else "succeeded",
        {"executed": executed, "rejected": rejected, "failed": failed},
    )
    if failed:
        rows = list_for_run(ctx.db, ctx.organization_id, ctx.run_id)
        failed_rows = [row for row in rows if row.status == ApprovalStatus.failed]
        only_appointment = (
            failed == 1
            and len(failed_rows) == 1
            and failed_rows[0].action_type == ActionType.request_appointment
            and executed >= 1
        )
        if not only_appointment:
            raise AppError(409, "agent_action_failed", "An approved action could not be completed")
        outcome = f"{outcome}; appointment requires a new proposed time"
    return {"outcome": outcome}


def record_outcome(state: AgentState) -> dict[str, Any]:
    ctx = _current.get()
    run = _run(ctx)
    run.status = RunStatus.completed
    run.finished_at = datetime.now(UTC)
    run.error_code = None
    run.error_message = None
    ctx.db.commit()
    add_event(ctx.db, run, "record_outcome", "succeeded", {"outcome": state.get("outcome", "")})
    return {"outcome": state.get("outcome", "")}


def _run(ctx: RunContext) -> AgentRun:
    run = ctx.db.get(AgentRun, ctx.run_id)
    if run is None or run.organization_id != ctx.organization_id:
        raise AppError(404, "not_found", "Resource not found")
    return run


def _pending(ctx: RunContext) -> bool:
    return any(
        item.status == ApprovalStatus.pending
        for item in list_for_run(ctx.db, ctx.organization_id, ctx.run_id)
    )


def _classification_fallback(state: AgentState, prior: AppError | None) -> Classification:
    if prior is not None and prior.code != "llm_failed":
        raise prior
    subject = state.get("subject", "Customer inquiry")
    body = state.get("body", "")
    contact = "Customer"
    for line in body.splitlines():
        stripped = line.strip()
        if stripped.lower().startswith("from:"):
            contact = stripped.removeprefix("From:").strip() or contact
            break
    company = ""
    if state.get("inquiry_company_id"):
        company = subject.split(":")[-1].strip() if ":" in subject else ""
    summary = body.strip()[:500] or subject
    lead_title = subject[:200] if len(subject) <= 200 else f"{subject[:197]}..."
    draft = (
        "Thank you for your message. A member of our team will review your request "
        "and follow up with the next steps."
    )
    return Classification(
        category="inquiry",
        contact_name=contact[:200],
        company_name=company[:200],
        summary=summary,
        lead_title=lead_title,
        draft_response=draft,
    )


def _parse_classification(raw: str) -> Classification:
    text = raw.strip()
    if text.startswith("```"):
        text = text.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        text = text[start : end + 1]
    try:
        return Classification.model_validate_json(text)
    except ValidationError as exc:
        raise AppError(
            502, "llm_failed", "The language model returned an unexpected response"
        ) from exc


def _lead_proposal(state: AgentState, lead_status: str) -> tuple[ActionType, dict[str, Any]]:
    if state.get("existing_lead_id"):
        return ActionType.update_lead, {
            "lead_id": state["existing_lead_id"],
            "status": lead_status,
            "notes": state["summary"],
        }
    company_id = state.get("contact_company_id") or state.get("inquiry_company_id")
    return ActionType.create_lead, {
        "title": state["lead_title"],
        "status": lead_status,
        "company_id": company_id,
        "contact_id": state.get("contact_id"),
        "source": "agent",
        "notes": state["summary"],
    }


def _next_open_appointment(
    db: Session, organization_id: uuid.UUID, *, duration_minutes: int = 30
) -> tuple[datetime, datetime] | None:
    """First open workspace slot in business hours; visible in the approval payload."""

    calendar = calendar_adapter()
    cursor = (datetime.now(UTC) + timedelta(days=1)).replace(
        hour=9, minute=0, second=0, microsecond=0
    )
    deadline = cursor + timedelta(days=14)
    while cursor < deadline:
        if cursor.hour >= 18:
            next_day = cursor + timedelta(days=1)
            cursor = next_day.replace(hour=9, minute=0, second=0, microsecond=0)
            continue
        ends_at = cursor + timedelta(minutes=duration_minutes)
        if calendar.available(db, organization_id, cursor, ends_at):
            return cursor, ends_at
        cursor += timedelta(minutes=30)
    return None


def _supporting_hits(state: AgentState, hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep retrieved rows that contain a fact in the classification.

    The full tool result stays on the event. This list is not a new model judgment.
    """

    claims = " ".join(
        text
        for key in ("summary", "lead_title", "draft_response")
        if isinstance((text := state.get(key)), str) and text.strip()
    )
    question = f"{state.get('subject', '')}\n{state.get('body', '')}"
    passages = [
        (
            str(hit.get("chunk_id") or hit.get("document_title") or index),
            str(hit.get("content") or ""),
        )
        for index, hit in enumerate(hits)
    ]
    _stored, cited = attribute_answer(question, claims, passages)
    cited_ids = set(cited)
    return [
        hit
        for index, hit in enumerate(hits)
        if str(hit.get("chunk_id") or hit.get("document_title") or index) in cited_ids
    ]


def _hit_summary(hit: dict[str, Any]) -> dict[str, Any]:
    content = hit.get("content")
    return {
        "document_id": hit.get("document_id"),
        "chunk_id": hit.get("chunk_id"),
        "document_title": hit.get("document_title"),
        "score": hit.get("score"),
        "excerpt": content[:180] if isinstance(content, str) else "",
    }


def graph_node_names() -> set[str]:
    return set(build_graph().nodes)
