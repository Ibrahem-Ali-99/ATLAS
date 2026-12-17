"""Whether a proposed customer reply names a real, bound recipient.

A reply is only approvable when its address is the current address of an active CRM contact in
the same workspace, identified by id. Nothing here substitutes a different recipient.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.domains.crm.models import Contact, Lead
from app.integrations.email import normalize_recipient
from app.integrations.whatsapp import normalize_phone

MESSAGES = {
    "recipient_missing": (
        "No recipient is on record. Link a contact with an address to the lead, "
        "then request the reply again."
    ),
    "recipient_ambiguous": (
        "Several contacts share this name, so none was chosen. Link the right contact "
        "to the lead, then request the reply again."
    ),
    "recipient_unbound": (
        "The address is not linked to a CRM contact. Link a contact to the lead, "
        "then request the reply again."
    ),
    "record_unavailable": "The recipient contact is archived or no longer exists.",
    "recipient_changed": "The contact's address changed. Request the reply again.",
    "recipient_not_owned": "The recipient is not linked to this lead.",
}


@dataclass(frozen=True)
class RecipientProblem:
    code: str
    message: str


def _problem(code: str) -> RecipientProblem:
    return RecipientProblem(code, MESSAGES[code])


def _identifier(value: object) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value))
    except ValueError:
        return None


def recipient_problem(
    db: Session, organization_id: uuid.UUID, payload: Mapping[str, Any]
) -> RecipientProblem | None:
    """Load the referenced records, scoped to the workspace, and evaluate them."""

    contact = lead = None
    contact_id = _identifier(payload.get("contact_id"))
    if contact_id is not None:
        contact = db.scalar(
            select(Contact).where(
                Contact.id == contact_id, Contact.organization_id == organization_id
            )
        )
    lead_id = _identifier(payload.get("lead_id"))
    if lead_id is not None:
        lead = db.scalar(
            select(Lead).where(Lead.id == lead_id, Lead.organization_id == organization_id)
        )
    return evaluate_recipient(payload, contact, lead)


def evaluate_recipient(
    payload: Mapping[str, Any], contact: Contact | None, lead: Lead | None
) -> RecipientProblem | None:
    """Return why this reply cannot be approved, or ``None`` when its recipient is valid.

    ``contact`` and ``lead`` are the workspace's records named by the payload, if they exist.
    """

    declared = payload.get("recipient_issue")
    if isinstance(declared, str) and declared in MESSAGES:
        return _problem(declared)
    address = payload.get("to")
    if not isinstance(address, str) or not address.strip():
        return _problem("recipient_missing")
    snapshot = payload.get("recipient_snapshot")
    if _identifier(payload.get("contact_id")) is None or not isinstance(snapshot, str):
        return _problem("recipient_unbound")
    if contact is None or contact.archived_at is not None:
        return _problem("record_unavailable")
    whatsapp = payload.get("channel") == "whatsapp"
    current = contact.phone if whatsapp else contact.email
    if not current:
        return _problem("recipient_missing")
    normalize = normalize_phone if whatsapp else normalize_recipient
    try:
        matches = normalize(address) == normalize(snapshot) == normalize(current)
    except AppError:
        return _problem("recipient_missing")
    if not matches:
        return _problem("recipient_changed")
    if _identifier(payload.get("lead_id")) is not None and (
        lead is None or lead.contact_id != contact.id
    ):
        return _problem("recipient_not_owned")
    return None
