"""Display-only context for approvals, resolved in batches from authorised records.

Nothing here changes what is approved or executed. The payload and its hash stay the
source of truth. Every lookup is scoped to the approval's organisation, runs once per
batch rather than once per approval, and reports a record that has changed, been
archived or disappeared instead of hiding it.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.domains.agents.models import AgentRun
from app.domains.approvals.models import ActionType, Approval, ApprovalStatus
from app.domains.approvals.recipients import evaluate_recipient
from app.domains.approvals.schemas import (
    ApprovalContext,
    ApprovalOrigin,
    Blocker,
    Consequence,
    ContextRecord,
    Drift,
    ExecutionInfo,
    FieldChange,
    ProposalField,
)
from app.domains.assistant.models import AssistantProposal
from app.domains.automation.models import (
    AutomationStudioRun,
    AutomationStudioWorkflow,
    CalendarBooking,
    EmailMessage,
    ExecutionAttempt,
    ExecutionIntent,
    WorkflowTask,
)
from app.domains.crm.models import Company, Contact, Inquiry, Lead, Opportunity
from app.domains.identity.models import Membership, User
from app.domains.inbox.models import InboxConversation

OPERATION_LABEL = {
    "create_lead": "Create lead",
    "update_lead": "Update lead",
    "create_task": "Create follow-up task",
    "assign_owner": "Assign lead owner",
    "prepare_customer_response": "Send customer response",
    "request_appointment": "Book appointment",
}

STATE_LABEL = {
    "pending": "Pending review",
    "approved": "Approved, not yet executed",
    "rejected": "Rejected",
    "expired": "Expired",
    "executing": "Executing",
    "executed": "Executed",
    "failed": "Failed",
    "needs_attention": "Needs attention",
}

ORIGIN_LABEL = {
    "studio": "Automation Studio",
    "assistant": "Assistant proposal",
    "inbox": "Inbox reply",
    "calendar": "Calendar request",
    "agent": "Agent run or workflow",
}

# Messages for the error codes the execution code stores. Unknown codes are shown as stored.
ERROR_REASON = {
    "approval_invalid": "The stored action no longer matched what was approved, so nothing ran.",
    "execution_uncertain": (
        "ATLAS cannot prove whether the action took effect, so it was not repeated."
    ),
    "delivery_failed": "The delivery service did not accept the message.",
    "outcome_uncertain": "The delivery outcome could not be determined, so it was not repeated.",
    "delivery_mode_changed": "Delivery mode changed after approval. Request approval again.",
    "recipient_changed": "The recipient changed after approval. Request approval again.",
    "recipient_not_owned": "The recipient is not linked to this lead.",
    "record_unavailable": "A record this action depends on is archived or no longer available.",
}


@dataclass
class _Lookup:
    users: dict[uuid.UUID, str] = field(default_factory=dict)
    leads: dict[uuid.UUID, Lead] = field(default_factory=dict)
    contacts: dict[uuid.UUID, Contact] = field(default_factory=dict)
    companies: dict[uuid.UUID, Company] = field(default_factory=dict)
    opportunities: dict[uuid.UUID, Opportunity] = field(default_factory=dict)
    lead_opportunity: dict[uuid.UUID, uuid.UUID] = field(default_factory=dict)
    conversations: dict[uuid.UUID, InboxConversation] = field(default_factory=dict)
    inquiries: dict[uuid.UUID, Inquiry] = field(default_factory=dict)
    runs: dict[uuid.UUID, AgentRun] = field(default_factory=dict)
    studio_runs: dict[uuid.UUID, AutomationStudioRun] = field(default_factory=dict)
    studio_names: dict[uuid.UUID, str] = field(default_factory=dict)
    proposals: dict[uuid.UUID, AssistantProposal] = field(default_factory=dict)
    intents: dict[uuid.UUID, ExecutionIntent] = field(default_factory=dict)
    attempts: dict[uuid.UUID, int] = field(default_factory=dict)
    emails: dict[uuid.UUID, EmailMessage] = field(default_factory=dict)
    bookings: dict[uuid.UUID, CalendarBooking] = field(default_factory=dict)
    tasks: dict[uuid.UUID, WorkflowTask] = field(default_factory=dict)


def effective_status(approval: Approval, now: datetime | None = None) -> str:
    """The stored state, except that a pending request past its deadline reads as expired."""

    if approval.status != ApprovalStatus.pending:
        return approval.status.value
    deadline = approval.expires_at
    if deadline.tzinfo is None:
        deadline = deadline.replace(tzinfo=UTC)
    return "expired" if deadline <= (now or datetime.now(UTC)) else "pending"


def operation_key(approval: Approval) -> str:
    """The operation shown to people. Studio approvals carry it inside their payload."""

    payload = approval.payload if isinstance(approval.payload, dict) else {}
    operation = payload.get("operation")
    if approval.automation_run_id is not None and isinstance(operation, str):
        return operation
    return approval.action_type.value


def origin_kind(approval: Approval, has_proposal: bool) -> str:
    payload = approval.payload if isinstance(approval.payload, dict) else {}
    if approval.automation_run_id is not None:
        return "studio"
    if has_proposal:
        return "assistant"
    if approval.action_type == ActionType.prepare_customer_response and payload.get(
        "conversation_id"
    ):
        return "inbox"
    if approval.action_type == ActionType.request_appointment and not payload.get("attach_to"):
        return "calendar"
    return "agent"


def _uuid(value: object) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value)) if value else None
    except ValueError:
        return None


def _args(payload: Mapping[str, Any]) -> Mapping[str, Any]:
    nested = payload.get("arguments")
    return nested if isinstance(nested, dict) else {}


def _ids(approvals: Sequence[Approval]) -> dict[str, set[uuid.UUID]]:
    wanted: dict[str, set[uuid.UUID]] = {
        key: set()
        for key in ("lead", "contact", "company", "conversation", "user", "opportunity", "task")
    }
    for approval in approvals:
        payload = approval.payload if isinstance(approval.payload, dict) else {}
        merged = {**payload, **_args(payload)}
        for key, bucket in (
            ("lead_id", "lead"),
            ("contact_id", "contact"),
            ("company_id", "company"),
            ("conversation_id", "conversation"),
            ("opportunity_id", "opportunity"),
            ("assignee_user_id", "user"),
            ("owner_user_id", "user"),
        ):
            found = _uuid(merged.get(key))
            if found is not None:
                wanted[bucket].add(found)
        wanted["user"].add(approval.requested_by)
        if approval.decided_by is not None:
            wanted["user"].add(approval.decided_by)
        result = approval.execution_result if isinstance(approval.execution_result, dict) else {}
        for key, bucket in (("lead_id", "lead"), ("task_id", "task")):
            found = _uuid(result.get(key))
            if found is not None:
                wanted[bucket].add(found)
    return wanted


def _load(db: Session, organization_id: uuid.UUID, approvals: Sequence[Approval]) -> _Lookup:
    """Resolve every referenced record with one query per table."""

    lookup = _Lookup()
    wanted = _ids(approvals)
    approval_ids = [approval.id for approval in approvals]
    run_ids = {a.run_id for a in approvals if a.run_id is not None}
    studio_ids = {a.automation_run_id for a in approvals if a.automation_run_id is not None}

    if run_ids:
        lookup.runs = {
            row.id: row
            for row in db.scalars(
                select(AgentRun).where(
                    AgentRun.organization_id == organization_id, AgentRun.id.in_(run_ids)
                )
            )
        }
        inquiry_ids = {run.inquiry_id for run in lookup.runs.values() if run.inquiry_id}
        if inquiry_ids:
            lookup.inquiries = {
                row.id: row
                for row in db.scalars(
                    select(Inquiry).where(
                        Inquiry.organization_id == organization_id, Inquiry.id.in_(inquiry_ids)
                    )
                )
            }
            wanted["lead"].update(i.lead_id for i in lookup.inquiries.values() if i.lead_id)
    if studio_ids:
        lookup.studio_runs = {
            row.id: row
            for row in db.scalars(
                select(AutomationStudioRun).where(
                    AutomationStudioRun.organization_id == organization_id,
                    AutomationStudioRun.id.in_(studio_ids),
                )
            )
        }
        workflow_ids = {run.workflow_id for run in lookup.studio_runs.values()}
        if workflow_ids:
            lookup.studio_names = {
                row.id: row.name
                for row in db.scalars(
                    select(AutomationStudioWorkflow).where(
                        AutomationStudioWorkflow.organization_id == organization_id,
                        AutomationStudioWorkflow.id.in_(workflow_ids),
                    )
                )
            }
    lookup.proposals = {
        row.approval_id: row
        for row in db.scalars(
            select(AssistantProposal).where(
                AssistantProposal.organization_id == organization_id,
                AssistantProposal.approval_id.in_(approval_ids),
            )
        )
        if row.approval_id is not None
    }
    lookup.intents = {
        row.approval_id: row
        for row in db.scalars(
            select(ExecutionIntent).where(
                ExecutionIntent.organization_id == organization_id,
                ExecutionIntent.approval_id.in_(approval_ids),
            )
        )
    }
    if lookup.intents:
        intent_ids = [row.id for row in lookup.intents.values()]
        for attempted, count in db.execute(
            select(ExecutionAttempt.intent_id, func.count())
            .where(ExecutionAttempt.intent_id.in_(intent_ids))
            .group_by(ExecutionAttempt.intent_id)
        ).all():
            lookup.attempts[uuid.UUID(str(attempted))] = int(count)
        lookup.emails = {
            row.intent_id: row
            for row in db.scalars(
                select(EmailMessage).where(
                    EmailMessage.organization_id == organization_id,
                    EmailMessage.intent_id.in_(intent_ids),
                )
            )
        }
        lookup.bookings = {
            row.intent_id: row
            for row in db.scalars(
                select(CalendarBooking).where(
                    CalendarBooking.organization_id == organization_id,
                    CalendarBooking.intent_id.in_(intent_ids),
                )
            )
        }
    if wanted["lead"]:
        lookup.leads = {
            row.id: row
            for row in db.scalars(
                select(Lead).where(
                    Lead.organization_id == organization_id, Lead.id.in_(wanted["lead"])
                )
            )
        }
        for lead in lookup.leads.values():
            if lead.contact_id:
                wanted["contact"].add(lead.contact_id)
            if lead.company_id:
                wanted["company"].add(lead.company_id)
        for row in db.scalars(
            select(Opportunity)
            .where(
                Opportunity.organization_id == organization_id,
                Opportunity.lead_id.in_(wanted["lead"]),
                Opportunity.archived_at.is_(None),
            )
            .order_by(Opportunity.created_at.asc())
        ):
            if row.lead_id is not None and row.lead_id not in lookup.lead_opportunity:
                lookup.lead_opportunity[row.lead_id] = row.id
                lookup.opportunities[row.id] = row
    if wanted["opportunity"] - set(lookup.opportunities):
        for row in db.scalars(
            select(Opportunity).where(
                Opportunity.organization_id == organization_id,
                Opportunity.id.in_(wanted["opportunity"]),
            )
        ):
            lookup.opportunities[row.id] = row
    conversation_ids = set(wanted["conversation"])
    if conversation_ids:
        lookup.conversations = {
            row.id: row
            for row in db.scalars(
                select(InboxConversation).where(
                    InboxConversation.organization_id == organization_id,
                    InboxConversation.id.in_(conversation_ids),
                )
            )
        }
        for conversation in lookup.conversations.values():
            if conversation.contact_id:
                wanted["contact"].add(conversation.contact_id)
    if wanted["contact"]:
        lookup.contacts = {
            row.id: row
            for row in db.scalars(
                select(Contact).where(
                    Contact.organization_id == organization_id, Contact.id.in_(wanted["contact"])
                )
            )
        }
        wanted["company"].update(c.company_id for c in lookup.contacts.values() if c.company_id)
    if wanted["company"]:
        lookup.companies = {
            row.id: row
            for row in db.scalars(
                select(Company).where(
                    Company.organization_id == organization_id, Company.id.in_(wanted["company"])
                )
            )
        }
    if wanted["task"]:
        lookup.tasks = {
            row.id: row
            for row in db.scalars(
                select(WorkflowTask).where(
                    WorkflowTask.organization_id == organization_id,
                    WorkflowTask.id.in_(wanted["task"]),
                )
            )
        }
    if wanted["user"]:
        lookup.users = {
            row.id: row.full_name
            for row in db.scalars(
                select(User)
                .join(Membership, Membership.user_id == User.id)
                .where(Membership.organization_id == organization_id, User.id.in_(wanted["user"]))
            )
        }
    return lookup


def _state(record: object | None) -> str:
    if record is None:
        return "unavailable"
    return "archived" if getattr(record, "archived_at", None) is not None else "available"


def _status_text(value: object) -> str | None:
    if value is None:
        return None
    return str(getattr(value, "value", value)).replace("_", " ")


def _iso(value: object) -> str | None:
    if isinstance(value, datetime):
        return value.isoformat()
    return value if isinstance(value, str) and value else None


def _text(value: object) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


class _Builder:
    def __init__(
        self,
        approval: Approval,
        lookup: _Lookup,
        *,
        is_admin: bool,
        now: datetime,
    ) -> None:
        self.a = approval
        self.k = lookup
        self.is_admin = is_admin
        self.now = now
        self.payload: Mapping[str, Any] = (
            approval.payload if isinstance(approval.payload, dict) else {}
        )
        self.args: Mapping[str, Any] = _args(self.payload)
        self.merged: Mapping[str, Any] = {**self.payload, **self.args}
        self.records: list[ContextRecord] = []
        self.blockers: list[Blocker] = []
        self.drift: list[Drift] = []
        self.fields: list[ProposalField] = []
        self.changes: list[FieldChange] = []
        self._seen: set[tuple[str, uuid.UUID]] = set()

    # --- records -------------------------------------------------------------------------

    def _add(
        self,
        role: str,
        type_: str,
        id_: uuid.UUID,
        label: str,
        *,
        detail: str | None = None,
        state: str = "available",
        status: str | None = None,
    ) -> None:
        if (role, id_) in self._seen:
            return
        self._seen.add((role, id_))
        self.records.append(
            ContextRecord(
                role=role,
                type=type_,
                id=id_,
                label=label,
                detail=detail,
                state=state,  # type: ignore[arg-type]
                status=status,
            )
        )

    def _missing(self, role: str, type_: str, id_: uuid.UUID, noun: str) -> None:
        self._add(role, type_, id_, f"{noun} no longer available", state="unavailable")

    def lead_record(self, lead_id: uuid.UUID | None) -> Lead | None:
        if lead_id is None:
            return None
        lead = self.k.leads.get(lead_id)
        if lead is None:
            self._missing("lead", "lead", lead_id, "Lead")
            return None
        self._add(
            "lead",
            "lead",
            lead.id,
            lead.title,
            state=_state(lead),
            status=_status_text(lead.status),
            detail="Archived" if lead.archived_at else None,
        )
        return lead

    def company_record(self, company_id: uuid.UUID | None) -> None:
        if company_id is None:
            return
        company = self.k.companies.get(company_id)
        if company is None:
            self._missing("company", "company", company_id, "Company")
        else:
            self._add("company", "company", company.id, company.name, state=_state(company))

    def contact_record(self, contact_id: uuid.UUID | None) -> Contact | None:
        if contact_id is None:
            return None
        contact = self.k.contacts.get(contact_id)
        if contact is None:
            self._missing("contact", "contact", contact_id, "Contact")
            return None
        self._add(
            "contact",
            "contact",
            contact.id,
            contact.full_name,
            state=_state(contact),
            detail=contact.title,
        )
        return contact

    # --- sections ------------------------------------------------------------------------

    def build(self) -> ApprovalContext:
        approval = self.a
        key = operation_key(approval)
        proposal = self.k.proposals.get(approval.id)
        origin_k = origin_kind(approval, proposal is not None)

        lead_id = _uuid(self.merged.get("lead_id"))
        lead = self.lead_record(lead_id)
        contact_id = _uuid(self.merged.get("contact_id")) or (lead.contact_id if lead else None)
        company_id = _uuid(self.merged.get("company_id")) or (lead.company_id if lead else None)
        contact = self.contact_record(contact_id)
        if company_id is None and contact is not None:
            company_id = contact.company_id
        self.company_record(company_id)
        if lead_id is not None and lead_id in self.k.lead_opportunity:
            opp = self.k.opportunities[self.k.lead_opportunity[lead_id]]
            self._add(
                "opportunity",
                "opportunity",
                opp.id,
                opp.title,
                state=_state(opp),
                status=opp.stage,
            )
        explicit_opp = _uuid(self.merged.get("opportunity_id"))
        if explicit_opp is not None:
            found = self.k.opportunities.get(explicit_opp)
            if found is None:
                self._missing("opportunity", "opportunity", explicit_opp, "Opportunity")
            else:
                self._add(
                    "opportunity",
                    "opportunity",
                    found.id,
                    found.title,
                    state=_state(found),
                    status=found.stage,
                )
        conversation_id = _uuid(self.payload.get("conversation_id"))
        if conversation_id is not None:
            conversation = self.k.conversations.get(conversation_id)
            if conversation is None:
                self._missing("conversation", "inbox_conversation", conversation_id, "Conversation")
            else:
                self._add(
                    "conversation",
                    "inbox_conversation",
                    conversation.id,
                    conversation.subject,
                    state=_state(conversation),
                    status=_status_text(conversation.status),
                    detail=conversation.channel,
                )
        run = self.k.runs.get(approval.run_id) if approval.run_id else None
        if run is not None:
            inquiry = self.k.inquiries.get(run.inquiry_id) if run.inquiry_id else None
            if inquiry is not None:
                self._add("inquiry", "inquiry", inquiry.id, inquiry.subject, state=_state(inquiry))
            if origin_k in {"agent", "calendar"}:
                self._add(
                    "agent_run",
                    "agent_run",
                    run.id,
                    "Agent run",
                    status=_status_text(run.status),
                    detail=f"Started {run.started_at.date().isoformat()}",
                )
        if proposal is not None:
            self._add(
                "assistant_proposal",
                "assistant_conversation",
                proposal.conversation_id,
                proposal.title,
                detail=f"Assistant proposal, {proposal.kind.replace('_', ' ')}",
                status=proposal.status,
            )
        if approval.automation_run_id is not None:
            studio = self.k.studio_runs.get(approval.automation_run_id)
            if studio is not None:
                self._add(
                    "studio_run",
                    "studio_run",
                    studio.id,
                    self.k.studio_names.get(studio.workflow_id, "Automation Studio run"),
                    status=_status_text(studio.state),
                )

        self._proposal(key, lead, contact)
        self._preconditions(key, lead, contact, company_id)
        execution = self._execution(key)

        status = effective_status(approval, self.now)
        pending = status == "pending"
        approved = status == "approved"
        studio_origin = approval.automation_run_id is not None
        can_execute = (
            self.is_admin
            and approved
            and not studio_origin
            and not self._expired_clock()
            and not self.blockers
        )
        requested_by = self.k.users.get(approval.requested_by)
        return ApprovalContext(
            operation=OPERATION_LABEL.get(key, key.replace("_", " ").capitalize()),
            operation_key=key,
            effective_status=status,
            state_label=STATE_LABEL.get(status, status.replace("_", " ")),
            expired=status == "expired",
            consequence=self._consequence(key),
            origin=ApprovalOrigin(
                kind=origin_k,  # type: ignore[arg-type]
                label=ORIGIN_LABEL[origin_k],
                detail=self._origin_detail(origin_k, proposal),
            ),
            requested_by_name=requested_by,
            decided_by_name=(
                self.k.users.get(approval.decided_by) if approval.decided_by else None
            ),
            records=self.records,
            fields=self.fields,
            changes=self.changes,
            drift=self.drift,
            blockers=self.blockers,
            execution=execution,
            can_decide=self.is_admin and pending,
            can_execute=can_execute,
            justification=_text(
                self.payload.get("body") if key != "prepare_customer_response" else None
            )
            or _text(self.merged.get("notes"))
            or _text(self.merged.get("reason"))
            or (proposal.summary if proposal is not None else None),
            snapshot_note=(
                "Values marked current are read now. ATLAS does not store the record as it "
                "was when this was proposed."
            ),
        )

    def _expired_clock(self) -> bool:
        deadline = self.a.expires_at
        if deadline.tzinfo is None:
            deadline = deadline.replace(tzinfo=UTC)
        return deadline <= self.now

    def _origin_detail(self, kind: str, proposal: AssistantProposal | None) -> str | None:
        if kind == "assistant" and proposal is not None:
            return proposal.title
        if kind == "studio" and self.a.automation_run_id is not None:
            run = self.k.studio_runs.get(self.a.automation_run_id)
            return self.k.studio_names.get(run.workflow_id) if run else None
        return None

    def _consequence(self, key: str) -> Consequence:
        if key == "prepare_customer_response":
            mode = _text(self.payload.get("delivery_mode")) or get_settings().email_mode
            channel = _text(self.payload.get("channel")) or "email"
            live = mode == "live" or channel == "whatsapp"
            return Consequence(
                kind="external_message",
                irreversible=True,
                summary=(
                    "Sends this message to the customer. A sent message cannot be recalled."
                    if live
                    else "Delivers this message to the local sandbox mailbox. "
                    "No customer receives it, and it still cannot be recalled."
                ),
            )
        if key == "request_appointment":
            external = bool(self.payload.get("provider_calendar_id"))
            return Consequence(
                kind="external_booking",
                irreversible=external,
                summary=(
                    "Creates an event in the connected calendar."
                    if external
                    else "Records an appointment reservation in the ATLAS calendar."
                ),
            )
        if key == "create_task":
            return Consequence(
                kind="internal_write",
                irreversible=False,
                summary="Creates a task in this workspace. It can be completed or edited later.",
            )
        return Consequence(
            kind="internal_write",
            irreversible=False,
            summary="Changes a record in this workspace. The change is applied once, in a "
            "single transaction.",
        )

    def _field(self, key: str, label: str, value: object, kind: str = "text") -> None:
        text = _iso(value) if kind == "datetime" else _text(value)
        if text is not None:
            self.fields.append(ProposalField(key=key, label=label, value=text, kind=kind))  # type: ignore[arg-type]

    def _proposal(self, key: str, lead: Lead | None, contact: Contact | None) -> None:
        merged = self.merged
        if key == "create_lead":
            self._field("title", "Lead title", merged.get("title"))
            self._field("status", "Status", _status_text(merged.get("status")), "status")
            self._field("notes", "Notes", merged.get("notes"), "longtext")
        elif key == "update_lead":
            proposed_status = _status_text(merged.get("status") or merged.get("value"))
            field_name = _text(merged.get("field")) or "status"
            if field_name == "status" and proposed_status is not None:
                self.changes.append(
                    FieldChange(
                        field="status",
                        label="Status",
                        proposed=proposed_status,
                        current=_status_text(lead.status) if lead else None,
                        changed=(
                            None if lead is None else _status_text(lead.status) != proposed_status
                        ),
                    )
                )
            notes = _text(merged.get("notes"))
            if notes is not None:
                self.changes.append(
                    FieldChange(
                        field="notes",
                        label="Notes",
                        proposed=notes,
                        current=_text(lead.notes) if lead else None,
                        changed=None if lead is None else _text(lead.notes) != notes,
                    )
                )
        elif key == "assign_owner":
            owner = _uuid(merged.get("owner_user_id"))
            self.changes.append(
                FieldChange(
                    field="owner",
                    label="Owner",
                    proposed=self.k.users.get(owner, "Unknown member") if owner else "Unassigned",
                    current=(
                        self.k.users.get(lead.owner_user_id)
                        if lead and lead.owner_user_id
                        else None
                    ),
                    changed=None if lead is None else lead.owner_user_id != owner,
                )
            )
        elif key == "create_task":
            self._field("title", "Task title", merged.get("title"))
            self._field("description", "Description", merged.get("description"), "longtext")
            assignee = _uuid(merged.get("assignee_user_id"))
            if assignee is not None:
                self._field("assignee", "Assigned to", self.k.users.get(assignee, "Unknown member"))
            self._field("priority", "Priority", merged.get("priority"))
            self._field("due_at", "Due", merged.get("due_at"), "datetime")
        elif key == "prepare_customer_response":
            self._field("recipient", "Recipient", merged.get("to") or merged.get("recipient"))
            self._field("channel", "Channel", merged.get("channel") or "email")
            self._field("subject", "Subject", merged.get("subject"))
            self._field("body", "Message", merged.get("body"), "longtext")
            self._field("template", "Template", merged.get("template_name"))
            self._field("delivery_mode", "Delivery mode", merged.get("delivery_mode"))
            self._field(
                "last_inbound_at",
                "Latest customer message when proposed",
                merged.get("last_inbound_at"),
                "datetime",
            )
        elif key == "request_appointment":
            self._field("starts_at", "Starts", merged.get("starts_at"), "datetime")
            self._field("ends_at", "Ends", merged.get("ends_at"), "datetime")
            self._field("body", "Details", merged.get("body"), "longtext")
            self._field(
                "destination",
                "Calendar",
                "Connected external calendar"
                if merged.get("provider_calendar_id")
                else "ATLAS calendar",
            )

    def _preconditions(
        self, key: str, lead: Lead | None, contact: Contact | None, company_id: uuid.UUID | None
    ) -> None:
        if self.a.status not in {ApprovalStatus.pending, ApprovalStatus.approved}:
            return
        lead_id = _uuid(self.merged.get("lead_id"))
        needs_lead = key in {
            "update_lead",
            "assign_owner",
            "prepare_customer_response",
            "request_appointment",
        } and not (key == "request_appointment" and self.payload.get("attach_to"))
        if needs_lead and lead_id is not None and (lead is None or lead.archived_at is not None):
            self.blockers.append(
                Blocker(
                    code="record_unavailable",
                    message="The lead this action targets is archived or no longer available.",
                )
            )
        if key == "create_lead":
            company = self.k.companies.get(company_id) if company_id else None
            if company_id and (company is None or company.archived_at is not None):
                self.blockers.append(
                    Blocker(
                        code="record_unavailable",
                        message="The company this lead would belong to is archived or missing.",
                    )
                )
            cid = _uuid(self.merged.get("contact_id"))
            if cid and (contact is None or contact.archived_at is not None):
                self.blockers.append(
                    Blocker(
                        code="record_unavailable",
                        message="The contact this lead would link to is archived or missing.",
                    )
                )
        if key == "prepare_customer_response":
            channel = _text(self.payload.get("channel")) or "email"
            snapshot = _text(self.payload.get("recipient_snapshot"))
            current = None
            if contact is not None:
                current = contact.email if channel == "email" else contact.phone
            if snapshot is not None:
                changed = current is None or current.strip().lower() != snapshot.lower()
                self.drift.append(
                    Drift(
                        field="recipient",
                        label="Recipient address",
                        at_proposal=snapshot,
                        current=current,
                        changed=changed,
                    )
                )
            # The same rule that guards approval, evaluated on the batch-loaded records.
            contact_id = _uuid(self.payload.get("contact_id"))
            lead_id = _uuid(self.payload.get("lead_id"))
            problem = evaluate_recipient(
                self.payload,
                self.k.contacts.get(contact_id) if contact_id else None,
                self.k.leads.get(lead_id) if lead_id else None,
            )
            if problem is not None:
                self.blockers.append(Blocker(code=problem.code, message=problem.message))
            mode = _text(self.payload.get("delivery_mode"))
            if mode is not None and mode != get_settings().email_mode:
                self.blockers.append(
                    Blocker(
                        code="delivery_mode_changed",
                        message="Delivery mode changed after this was proposed.",
                    )
                )

    def _execution(self, key: str) -> ExecutionInfo:
        approval = self.a
        intent = self.k.intents.get(approval.id)
        error_code = approval.execution_error
        reason = ERROR_REASON.get(error_code or "", error_code)
        result_records: list[ContextRecord] = []
        result = approval.execution_result if isinstance(approval.execution_result, dict) else {}
        lead_id = _uuid(result.get("lead_id"))
        if lead_id is not None and key in {"create_lead", "update_lead", "assign_owner"}:
            produced = self.k.leads.get(lead_id)
            result_records.append(
                ContextRecord(
                    role="result",
                    type="lead",
                    id=lead_id,
                    label=produced.title if produced else "Lead no longer available",
                    detail="Created lead" if key == "create_lead" else "Updated lead",
                    state=_state(produced),  # type: ignore[arg-type]
                    status=_status_text(produced.status) if produced else None,
                )
            )
        task_id = _uuid(result.get("task_id"))
        if task_id is not None:
            task = self.k.tasks.get(task_id)
            result_records.append(
                ContextRecord(
                    role="result",
                    type="task",
                    id=task_id,
                    label=task.title if task else "Task no longer available",
                    detail="Created task",
                    state="available" if task else "unavailable",
                    status=task.status if task else None,
                )
            )
        email = self.k.emails.get(intent.id) if intent else None
        if email is not None:
            result_records.append(
                ContextRecord(
                    role="result",
                    type="email",
                    id=email.id,
                    label=f"{email.mode.capitalize()} email to {email.recipient}",
                    detail=f"Status {_status_text(email.status)}",
                    state="available",
                    status=_status_text(email.status),
                )
            )
        booking = self.k.bookings.get(intent.id) if intent else None
        if booking is not None:
            result_records.append(
                ContextRecord(
                    role="result",
                    type="booking",
                    id=booking.id,
                    label=f"Appointment {booking.starts_at.isoformat()}",
                    detail=f"Provider {booking.provider}",
                    state="available",
                    status=_status_text(booking.status),
                )
            )
        status = approval.status
        if status == ApprovalStatus.failed:
            guidance = (
                "This action failed and will not run again. Fix the cause, then request a new "
                "approval."
            )
        elif status == ApprovalStatus.needs_attention:
            guidance = (
                "ATLAS cannot tell whether this took effect and will not repeat it. Check the "
                "destination before proposing it again."
            )
        else:
            guidance = None
        attempts = (
            self.k.attempts.get(intent.id, intent.attempt_count) if intent is not None else None
        )
        return ExecutionInfo(
            kind="external"
            if key in {"prepare_customer_response", "request_appointment"}
            else "internal",
            attempts=attempts,
            intent_status=intent.status.value if intent else None,
            error_code=error_code,
            error_reason=reason,
            executed_at=approval.executed_at,
            result_records=result_records,
            recovery_available=False,
            guidance=guidance,
        )


def build_contexts(
    db: Session,
    organization_id: uuid.UUID,
    approvals: Sequence[Approval],
    *,
    is_admin: bool,
) -> dict[uuid.UUID, ApprovalContext]:
    """Context for each approval, using a constant number of queries."""

    if not approvals:
        return {}
    lookup = _load(db, organization_id, approvals)
    now = datetime.now(UTC)
    return {
        approval.id: _Builder(approval, lookup, is_admin=is_admin, now=now).build()
        for approval in approvals
    }
