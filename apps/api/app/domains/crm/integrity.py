"""Relationship invariants for CRM records.

The database only guarantees that a referenced row exists (single column foreign keys). The
rules below are enforced here, in one place, for every path that creates or changes a record
that links a company, contact, lead or opportunity:

1. Every referenced record belongs to the same organization.
2. A record is not newly linked to an archived record.
3. A contact that belongs to a company is only linked next to that company. A contact with no
   company may be linked next to any company, so freelancers and unassigned contacts remain
   supported.
4. An opportunity or inquiry that names both a company and a lead uses the lead's company
   when the lead has one.
5. A task that names both a lead and an opportunity uses an opportunity of that lead.
6. A contact cannot move to another company while active leads, opportunities or inbox
   conversations still link it next to the old company.

Nothing here edits data. A violation raises a structured ``AppError`` that names the field and
the way to fix it. Stage and lead status are intentionally not coupled: a lead may have several
opportunities in different states.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.domains.crm.metrics import TERMINAL_OPPORTUNITY_STAGES
from app.domains.crm.models import Company, Contact, Lead, Opportunity
from app.domains.inbox.models import InboxConversation

_FIELDS = ("company_id", "contact_id", "lead_id", "opportunity_id")


def _detail(field: str, message: str) -> list[dict[str, object]]:
    return [{"loc": ["body", field], "message": message, "type": "relationship"}]


def _fail(status: int, code: str, field: str, message: str) -> AppError:
    return AppError(status, code, message, _detail(field, message))


def _scoped(
    db: Session, model: Any, organization_id: uuid.UUID, record_id: uuid.UUID | None, field: str
) -> Any:
    if record_id is None:
        return None
    row = db.scalar(
        select(model).where(model.id == record_id, model.organization_id == organization_id)
    )
    if row is None:
        raise _fail(
            404,
            "related_record_not_found",
            field,
            "The selected record does not exist in this workspace.",
        )
    return row


def validate_links(
    db: Session,
    organization_id: uuid.UUID,
    *,
    company_id: uuid.UUID | None = None,
    contact_id: uuid.UUID | None = None,
    lead_id: uuid.UUID | None = None,
    opportunity_id: uuid.UUID | None = None,
    changed: Iterable[str] = _FIELDS,
    require_lead_company: bool = False,
) -> None:
    """Validate the effective links of a record.

    ``company_id``, ``contact_id``, ``lead_id`` and ``opportunity_id`` are the values the
    record will hold after the operation. ``changed`` names the links this operation sets, so
    an unchanged link to a record that was archived later does not block an unrelated edit.
    ``require_lead_company`` applies rule 4 for records that carry their own company.
    """

    changed_fields = set(changed)
    company = _scoped(db, Company, organization_id, company_id, "company_id")
    contact = _scoped(db, Contact, organization_id, contact_id, "contact_id")
    lead = _scoped(db, Lead, organization_id, lead_id, "lead_id")
    opportunity = _scoped(db, Opportunity, organization_id, opportunity_id, "opportunity_id")

    for field, row in (
        ("company_id", company),
        ("contact_id", contact),
        ("lead_id", lead),
        ("opportunity_id", opportunity),
    ):
        if row is not None and field in changed_fields and row.archived_at is not None:
            raise _fail(
                409,
                "related_record_archived",
                field,
                "The selected record is archived. Restore it or choose an active record.",
            )

    if require_lead_company and company is not None and lead is not None:
        if lead.company_id is not None and lead.company_id != company.id:
            raise _fail(
                422,
                "lead_company_mismatch",
                "lead_id",
                "The selected lead belongs to a different company. "
                "Choose a lead of this company or change the company.",
            )

    if opportunity is not None and lead is not None:
        if opportunity.lead_id is not None and opportunity.lead_id != lead.id:
            raise _fail(
                422,
                "opportunity_lead_mismatch",
                "opportunity_id",
                "The selected opportunity belongs to a different lead.",
            )

    effective_company_id = company.id if company is not None else None
    if effective_company_id is None and lead is not None:
        effective_company_id = lead.company_id
    if contact is not None and contact.company_id is not None and effective_company_id is not None:
        if contact.company_id != effective_company_id:
            owner_name = db.scalar(select(Company.name).where(Company.id == contact.company_id))
            raise _fail(
                422,
                "contact_company_mismatch",
                "contact_id",
                f"{contact.full_name} belongs to {owner_name or 'another company'}, "
                "not to the company of this record. Choose a contact from the same company "
                "or change the company.",
            )


def ensure_contact_can_change_company(
    db: Session,
    organization_id: uuid.UUID,
    contact: Contact,
    new_company_id: uuid.UUID | None,
) -> None:
    """Refuse a company change that would leave active records inconsistent."""

    if new_company_id is None or new_company_id == contact.company_id:
        return
    other_company = Lead.company_id.is_not(None) & (Lead.company_id != new_company_id)
    leads = int(
        db.scalar(
            select(func.count()).where(
                Lead.organization_id == organization_id,
                Lead.contact_id == contact.id,
                Lead.archived_at.is_(None),
                other_company,
            )
        )
        or 0
    )
    opportunities = int(
        db.scalar(
            select(func.count()).where(
                Opportunity.organization_id == organization_id,
                Opportunity.contact_id == contact.id,
                Opportunity.archived_at.is_(None),
                Opportunity.company_id.is_not(None),
                Opportunity.company_id != new_company_id,
            )
        )
        or 0
    )
    conversations = int(
        db.scalar(
            select(func.count())
            .select_from(InboxConversation)
            .join(Lead, Lead.id == InboxConversation.lead_id)
            .where(
                InboxConversation.organization_id == organization_id,
                InboxConversation.contact_id == contact.id,
                InboxConversation.archived_at.is_(None),
                Lead.company_id.is_not(None),
                Lead.company_id != new_company_id,
            )
        )
        or 0
    )
    if leads or opportunities or conversations:
        message = (
            f"{contact.full_name} is still linked to {leads} lead(s), {opportunities} "
            f"opportunity(ies) and {conversations} conversation(s) of the current company. "
            "Move or unlink those records first."
        )
        raise AppError(
            409,
            "contact_company_in_use",
            message,
            [
                {
                    "loc": ["body", "company_id"],
                    "message": message,
                    "type": "relationship",
                    "leads": leads,
                    "opportunities": opportunities,
                    "conversations": conversations,
                }
            ],
        )


def validate_terminal_opportunity(
    *,
    stage: str,
    probability: float | None,
    expected_close_date: datetime | None,
    supplied: Iterable[str],
) -> None:
    """Check values supplied for a won or lost opportunity.

    Only the fields in ``supplied`` are checked, so changing a stage never rewrites or blocks on
    values that were stored earlier. Probability uses the API scale of 0 to 1.
    """

    key = stage.casefold()
    if key not in TERMINAL_OPPORTUNITY_STAGES:
        return
    supplied_fields = set(supplied)
    # Stored probabilities use two scales (0 to 1 from the API, 0 to 100 from older imports),
    # so a won opportunity accepts 1 or 100 and a lost one accepts 0.
    accepted = (1.0, 100.0) if key == "won" else (0.0,)
    if "probability" in supplied_fields and probability is not None and probability not in accepted:
        raise _fail(
            422,
            "terminal_probability_mismatch",
            "probability",
            f"A {key} opportunity has a probability of {'100' if key == 'won' else '0'}%. "
            "Clear the probability or use that value.",
        )
    if "expected_close_date" in supplied_fields and expected_close_date is not None:
        moment = (
            expected_close_date
            if expected_close_date.tzinfo
            else expected_close_date.replace(tzinfo=UTC)
        )
        if moment > datetime.now(UTC):
            raise _fail(
                422,
                "terminal_close_date_in_future",
                "expected_close_date",
                f"A {key} opportunity closed already. Use a close date that is not in the future.",
            )
