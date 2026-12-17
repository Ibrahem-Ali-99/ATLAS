"""Bounded, structured conversation focus and typed context references.

The focus is derived from metadata the Assistant already persists (the arguments of
its own tool executions), never from the text of earlier model answers. Every
remembered record is re-read from the database under the caller's organization on
each use, so mutable business facts are always current and a record that was
archived or removed since the last turn is reported as unavailable.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.domains.assistant.models import AssistantExecution, AssistantExecutionStep
from app.domains.crm.models import Company, Contact, Inquiry, Lead, Opportunity
from app.domains.inbox.models import InboxConversation

FOCUS_EXECUTIONS = 1  # only the newest execution defines the current subject
FOCUS_ENTITIES = 3  # remembered entities
SCOPE_KINDS = ("company", "contact", "lead", "opportunity")
_ID_KEYS = {
    "company_id": "company",
    "contact_id": "contact",
    "lead_id": "lead",
    "opportunity_id": "opportunity",
}
_MODELS: dict[str, Any] = {
    "company": (Company, "name"),
    "contact": (Contact, "full_name"),
    "lead": (Lead, "title"),
    "opportunity": (Opportunity, "title"),
}


@dataclass(frozen=True)
class Scope:
    """One business subject expressed as the filters tools accept."""

    kind: str
    id: uuid.UUID
    label: str
    source: str  # explicit | context_ref | conversation
    company_id: uuid.UUID | None = None
    lead_id: uuid.UUID | None = None
    contact_id: uuid.UUID | None = None


@dataclass(frozen=True)
class Gone:
    """A remembered record that no longer exists or was archived."""

    kind: str
    label: str


@dataclass
class Focus:
    subjects: list[Scope] = field(default_factory=list)
    gone: list[Gone] = field(default_factory=list)
    last_tools: list[str] = field(default_factory=list)
    pending: dict[str, str] = field(default_factory=dict)


@dataclass
class ResolvedContext:
    scopes: list[Scope] = field(default_factory=list)
    conflict: str | None = None


def load_scope(
    db: Session, organization_id: uuid.UUID, kind: str, record_id: uuid.UUID, source: str
) -> Scope | None:
    """Re-read one record under the organization; ``None`` when absent or archived."""

    if kind not in _MODELS:
        return None
    model, column = _MODELS[kind]
    row = db.scalar(
        select(model).where(
            model.id == record_id,
            model.organization_id == organization_id,
            model.archived_at.is_(None),
        )
    )
    if row is None:
        return None
    label = str(getattr(row, column))
    if kind == "company":
        return Scope(kind, row.id, label, source, company_id=row.id)
    if kind == "contact":
        return Scope(kind, row.id, label, source, company_id=row.company_id, contact_id=row.id)
    if kind == "lead":
        return Scope(
            kind,
            row.id,
            label,
            source,
            company_id=row.company_id,
            lead_id=row.id,
            contact_id=row.contact_id,
        )
    return Scope(
        kind,
        row.id,
        label,
        source,
        company_id=row.company_id,
        lead_id=row.lead_id,
        contact_id=row.contact_id,
    )


def _label_even_if_archived(
    db: Session, organization_id: uuid.UUID, kind: str, record_id: uuid.UUID
) -> str | None:
    model, column = _MODELS[kind]
    value = db.scalar(
        select(getattr(model, column)).where(
            model.id == record_id, model.organization_id == organization_id
        )
    )
    return None if value is None else str(value)


def load_focus(db: Session, organization_id: uuid.UUID, conversation_id: uuid.UUID) -> Focus:
    """Subjects of the most recent Assistant executions, newest first, re-validated."""

    focus = Focus()
    executions = list(
        db.scalars(
            select(AssistantExecution)
            .where(
                AssistantExecution.organization_id == organization_id,
                AssistantExecution.conversation_id == conversation_id,
            )
            .order_by(AssistantExecution.started_at.desc())
            .limit(FOCUS_EXECUTIONS)
        ).all()
    )
    # Only the newest execution defines the current subject. A newer turn that named no
    # record (a workspace-wide question) is an explicit topic change, so nothing older
    # is inherited.
    if not executions:
        return focus
    execution = executions[0]
    steps = list(
        db.scalars(
            select(AssistantExecutionStep)
            .where(
                AssistantExecutionStep.execution_id == execution.id,
                AssistantExecutionStep.organization_id == organization_id,
            )
            .order_by(AssistantExecutionStep.sequence)
        ).all()
    )
    focus.last_tools = [step.tool_name for step in steps]
    seen: set[uuid.UUID] = set()
    for step in steps:
        if step.tool_name == "clarify" and step.arguments.get("pending_question"):
            focus.pending = {
                key: str(value)
                for key, value in step.arguments.items()
                if key.startswith("pending_")
            }
        for kind, record_id in _step_subjects(step.arguments):
            if record_id in seen or len(seen) >= FOCUS_ENTITIES:
                continue
            seen.add(record_id)
            scope = load_scope(db, organization_id, kind, record_id, "conversation")
            if scope is not None:
                focus.subjects.append(scope)
                continue
            label = _label_even_if_archived(db, organization_id, kind, record_id)
            if label is not None:
                focus.gone.append(Gone(kind, label))
    return focus


def _step_subjects(arguments: dict[str, Any]) -> list[tuple[str, uuid.UUID]]:
    found: list[tuple[str, uuid.UUID]] = []
    pairs = [(_ID_KEYS[key], arguments.get(key)) for key in _ID_KEYS if arguments.get(key)]
    if arguments.get("kind") in _MODELS and arguments.get("query"):
        pairs.append((str(arguments["kind"]), arguments["query"]))
    for kind, raw in pairs:
        try:
            found.append((kind, uuid.UUID(str(raw))))
        except ValueError:
            continue
    return found


def resolve_context_refs(
    db: Session, organization_id: uuid.UUID, refs: list[tuple[str, uuid.UUID]]
) -> ResolvedContext:
    """Validate typed references server-side and expand them to business subjects.

    A reference to a record outside the organization (or archived/unknown) is
    rejected with 404, exactly like a missing record, so ids cannot be probed.
    Two references that point at different records of the same kind, or at records
    that belong to different companies, are reported as a conflict.
    """

    resolved = ResolvedContext()
    for kind, record_id in refs:
        if kind == "inquiry":
            inquiry = db.scalar(
                select(Inquiry).where(
                    Inquiry.id == record_id,
                    Inquiry.organization_id == organization_id,
                    Inquiry.archived_at.is_(None),
                )
            )
            if inquiry is None:
                raise _missing(kind)
            scope = (
                load_scope(db, organization_id, "lead", inquiry.lead_id, "context_ref")
                if inquiry.lead_id
                else None
            ) or (
                load_scope(db, organization_id, "company", inquiry.company_id, "context_ref")
                if inquiry.company_id
                else None
            )
            if scope is None:
                raise AppError(
                    422, "context_unlinked", "That inquiry is not linked to a lead or company"
                )
            resolved.scopes.append(scope)
        elif kind == "inbox_conversation":
            row = db.scalar(
                select(InboxConversation).where(
                    InboxConversation.id == record_id,
                    InboxConversation.organization_id == organization_id,
                    InboxConversation.archived_at.is_(None),
                )
            )
            if row is None:
                raise _missing(kind)
            scope = (
                load_scope(db, organization_id, "lead", row.lead_id, "context_ref")
                if row.lead_id
                else None
            ) or (
                load_scope(db, organization_id, "contact", row.contact_id, "context_ref")
                if row.contact_id
                else None
            )
            if scope is None:
                raise AppError(
                    422,
                    "context_unlinked",
                    "That conversation is not linked to a contact or lead yet",
                )
            resolved.scopes.append(scope)
        else:
            scope = load_scope(db, organization_id, kind, record_id, "context_ref")
            if scope is None:
                raise _missing(kind)
            resolved.scopes.append(scope)
    kinds: dict[str, set[uuid.UUID]] = {}
    for scope in resolved.scopes:
        kinds.setdefault(scope.kind, set()).add(scope.id)
    clash = [kind for kind, ids in kinds.items() if len(ids) > 1]
    companies = {s.company_id for s in resolved.scopes if s.company_id}
    if clash:
        resolved.conflict = (
            f"The references point at more than one {clash[0]}: "
            + ", ".join(s.label for s in resolved.scopes if s.kind == clash[0])
            + ". Which one do you mean?"
        )
    elif len(companies) > 1:
        resolved.conflict = (
            "The references belong to different companies ("
            + ", ".join(sorted({s.label for s in resolved.scopes}))
            + "). Which one should I use?"
        )
    return resolved


def _missing(kind: str) -> AppError:
    name = kind.replace("_", " ")
    return AppError(404, "context_not_found", f"The referenced {name} was not found")
