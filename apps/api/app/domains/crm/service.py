import enum
import re
import uuid
from datetime import UTC, datetime
from typing import Any, cast

from sqlalchemy import Select, func, or_, select, update
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.domains.campaigns.models import MarketingConsent
from app.domains.crm.integrity import (
    ensure_contact_can_change_company,
    validate_links,
)
from app.domains.crm.models import (
    Company,
    Contact,
    Inquiry,
    Interaction,
    Lead,
    LeadStatus,
    Opportunity,
    PipelineStage,
)
from app.domains.identity.service import get_membership
from app.domains.provenance.origin import Origin, stated_origin


def _text(value: object) -> str:
    if isinstance(value, enum.Enum):
        return str(value.value)
    return str(value)


def page_bounds(page: int, page_size: int) -> tuple[int, int]:
    safe_page = max(page, 1)
    safe_size = min(max(page_size, 1), 100)
    return safe_page, safe_size


def _page[T](db: Session, query: Select[Any], page: int, page_size: int) -> tuple[list[T], int]:
    safe_page, safe_size = page_bounds(page, page_size)
    total = db.scalar(select(func.count()).select_from(query.order_by(None).subquery())) or 0
    rows = db.scalars(query.offset((safe_page - 1) * safe_size).limit(safe_size)).all()
    return cast(list[T], list(rows)), int(total)


def _require[T](record: T | None) -> T:
    if record is None:
        raise AppError(404, "not_found", "Resource not found")
    return record


def _company(db: Session, organization_id: uuid.UUID, company_id: uuid.UUID) -> Company:
    return _require(
        db.scalar(
            select(Company).where(
                Company.id == company_id, Company.organization_id == organization_id
            )
        )
    )


def _contact(db: Session, organization_id: uuid.UUID, contact_id: uuid.UUID) -> Contact:
    return _require(
        db.scalar(
            select(Contact).where(
                Contact.id == contact_id, Contact.organization_id == organization_id
            )
        )
    )


def _lead(
    db: Session, organization_id: uuid.UUID, lead_id: uuid.UUID, *, lock: bool = False
) -> Lead:
    query = select(Lead).where(Lead.id == lead_id, Lead.organization_id == organization_id)
    return _require(db.scalar(query.with_for_update() if lock else query))


def _owner(db: Session, organization_id: uuid.UUID, user_id: uuid.UUID) -> None:
    if get_membership(db, user_id, organization_id) is None:
        raise AppError(422, "invalid_owner", "Owner must belong to this organization")


def _uuid_or(values: dict[str, object], key: str, stored: uuid.UUID | None) -> uuid.UUID | None:
    """The value a partial update will leave in ``key``: the supplied one, else the stored one."""
    if key not in values:
        return stored
    value = values[key]
    return value if isinstance(value, uuid.UUID) else None


def _apply(record: object, values: dict[str, object]) -> None:
    for key, value in values.items():
        setattr(record, key, value)


def _with_origin(
    values: dict[str, object], *, default: Origin = Origin.operational
) -> dict[str, object]:
    copied = dict(values)
    copied["origin"] = stated_origin(copied.get("origin"), default=default)
    return copied


def _editable(values: dict[str, object]) -> dict[str, object]:
    return {key: value for key, value in values.items() if key != "origin"}


def _prepare_company(
    db: Session,
    organization_id: uuid.UUID,
    values: dict[str, object],
    *,
    ignore_id: uuid.UUID | None = None,
) -> None:
    name = values.get("name")
    if not isinstance(name, str):
        return
    cleaned = name.strip()
    values["name"] = cleaned
    query = select(Company.id).where(
        Company.organization_id == organization_id,
        Company.archived_at.is_(None),
        func.lower(func.trim(Company.name)) == cleaned.lower(),
    )
    if ignore_id is not None:
        query = query.where(Company.id != ignore_id)
    if db.scalar(query) is not None:
        raise AppError(
            409, "duplicate_company", "A company with this name is already in the workspace."
        )


def _prepare_contact(
    db: Session,
    organization_id: uuid.UUID,
    values: dict[str, object],
    *,
    ignore_id: uuid.UUID | None = None,
) -> None:
    email = values.get("email")
    if not isinstance(email, str) or not email.strip():
        return
    cleaned = email.strip().lower()
    query = select(Contact.id).where(
        Contact.organization_id == organization_id,
        Contact.archived_at.is_(None),
        Contact.email.is_not(None),
        func.lower(func.trim(Contact.email)) == cleaned,
    )
    if ignore_id is not None:
        query = query.where(Contact.id != ignore_id)
    if db.scalar(query) is not None:
        raise AppError(
            409, "duplicate_contact", "A contact with this email is already in the workspace."
        )


def _archive(record: Any, archived: bool) -> None:
    record.archived_at = None if not archived else datetime.now(UTC)


def _archive_filter(query: Any, model: Any, include_archived: bool) -> Any:
    return query if include_archived else query.where(model.archived_at.is_(None))


def list_companies(
    db: Session,
    organization_id: uuid.UUID,
    *,
    q: str | None,
    page: int,
    page_size: int,
    include_archived: bool = False,
    sort: str = "name",
) -> tuple[list[Company], int]:
    query = _archive_filter(
        select(Company).where(Company.organization_id == organization_id),
        Company,
        include_archived,
    )
    if q and q.strip():
        term = f"%{q.strip()}%"
        query = query.where(
            or_(Company.name.ilike(term), Company.industry.ilike(term), Company.website.ilike(term))
        )
    order = {"name": Company.name.asc(), "updated": Company.updated_at.desc()}
    query = query.order_by(order.get(sort, Company.name.asc()))
    return _page(db, query, page, page_size)


def create_company(db: Session, organization_id: uuid.UUID, values: dict[str, object]) -> Company:
    _prepare_company(db, organization_id, values)
    company = Company(organization_id=organization_id, **_with_origin(values))
    db.add(company)
    db.commit()
    db.refresh(company)
    return company


def get_company(db: Session, organization_id: uuid.UUID, company_id: uuid.UUID) -> Company:
    return _company(db, organization_id, company_id)


def update_company(
    db: Session, organization_id: uuid.UUID, company_id: uuid.UUID, values: dict[str, object]
) -> Company:
    company = _company(db, organization_id, company_id)
    _prepare_company(db, organization_id, values, ignore_id=company.id)
    _apply(company, _editable(values))
    db.commit()
    db.refresh(company)
    return company


def delete_company(db: Session, organization_id: uuid.UUID, company_id: uuid.UUID) -> None:
    company = _company(db, organization_id, company_id)
    _archive(company, True)
    db.commit()


def restore_company(db: Session, organization_id: uuid.UUID, company_id: uuid.UUID) -> Company:
    company = _company(db, organization_id, company_id)
    _archive(company, False)
    db.commit()
    db.refresh(company)
    return company


def list_contacts(
    db: Session,
    organization_id: uuid.UUID,
    *,
    q: str | None,
    company_id: uuid.UUID | None,
    page: int,
    page_size: int,
    include_archived: bool = False,
    sort: str = "name",
) -> tuple[list[Contact], int]:
    query = _archive_filter(
        select(Contact).where(Contact.organization_id == organization_id),
        Contact,
        include_archived,
    )
    if company_id is not None:
        query = query.where(Contact.company_id == company_id)
    if q and q.strip():
        term = f"%{q.strip()}%"
        query = query.where(
            or_(Contact.full_name.ilike(term), Contact.email.ilike(term), Contact.title.ilike(term))
        )
    order = {"name": Contact.full_name.asc(), "updated": Contact.updated_at.desc()}
    query = query.order_by(order.get(sort, Contact.full_name.asc()))
    return _page(db, query, page, page_size)


def create_contact(db: Session, organization_id: uuid.UUID, values: dict[str, object]) -> Contact:
    company_id = values.get("company_id")
    if isinstance(company_id, uuid.UUID):
        _company(db, organization_id, company_id)
        validate_links(db, organization_id, company_id=company_id, changed=("company_id",))
    _prepare_contact(db, organization_id, values)
    contact = Contact(organization_id=organization_id, **_with_origin(values))
    db.add(contact)
    db.commit()
    db.refresh(contact)
    return contact


def get_contact(db: Session, organization_id: uuid.UUID, contact_id: uuid.UUID) -> Contact:
    return _contact(db, organization_id, contact_id)


def update_contact(
    db: Session, organization_id: uuid.UUID, contact_id: uuid.UUID, values: dict[str, object]
) -> Contact:
    contact = _require(
        db.scalar(
            select(Contact)
            .where(Contact.id == contact_id, Contact.organization_id == organization_id)
            .with_for_update()
        )
    )
    if "company_id" in values and isinstance(values["company_id"], uuid.UUID):
        new_company_id = values["company_id"]
        _company(db, organization_id, new_company_id)
        if new_company_id != contact.company_id:
            validate_links(db, organization_id, company_id=new_company_id, changed=("company_id",))
        ensure_contact_can_change_company(db, organization_id, contact, new_company_id)
    _prepare_contact(db, organization_id, values, ignore_id=contact.id)
    previous_email = (contact.email or "").strip().lower()
    _apply(contact, _editable(values))
    if previous_email != (contact.email or "").strip().lower():
        db.execute(
            update(MarketingConsent)
            .where(
                MarketingConsent.organization_id == organization_id,
                MarketingConsent.contact_id == contact_id,
                MarketingConsent.status == "granted",
            )
            .values(status="revoked", source="email_changed", consented_at=datetime.now(UTC))
        )
    db.commit()
    db.refresh(contact)
    return contact


def delete_contact(db: Session, organization_id: uuid.UUID, contact_id: uuid.UUID) -> None:
    contact = _contact(db, organization_id, contact_id)
    _archive(contact, True)
    db.commit()


def restore_contact(db: Session, organization_id: uuid.UUID, contact_id: uuid.UUID) -> Contact:
    contact = _contact(db, organization_id, contact_id)
    _archive(contact, False)
    db.commit()
    db.refresh(contact)
    return contact


def list_leads(
    db: Session,
    organization_id: uuid.UUID,
    *,
    q: str | None,
    status: str | None,
    company_id: uuid.UUID | None,
    owner_user_id: uuid.UUID | None,
    origin: str | None,
    page: int,
    page_size: int,
    include_archived: bool = False,
    sort: str = "updated",
    unassigned_only: bool = False,
) -> tuple[list[Lead], int]:
    query = _archive_filter(
        select(Lead).where(Lead.organization_id == organization_id),
        Lead,
        include_archived,
    )
    if origin:
        query = query.where(Lead.origin == stated_origin(origin, default=Origin.operational))
    if status:
        query = query.where(Lead.status == status)
    if company_id is not None:
        query = query.where(Lead.company_id == company_id)
    if owner_user_id is not None:
        query = query.where(Lead.owner_user_id == owner_user_id)
    if unassigned_only:
        query = query.where(Lead.owner_user_id.is_(None))
    if q and q.strip():
        term = f"%{q.strip()}%"
        query = query.where(
            or_(Lead.title.ilike(term), Lead.source.ilike(term), Lead.notes.ilike(term))
        )
    order = {"updated": Lead.updated_at.desc(), "title": Lead.title.asc()}
    query = query.order_by(order.get(sort, Lead.updated_at.desc()))
    return _page(db, query, page, page_size)


def _persist(db: Session, row: Any, *, commit: bool) -> None:
    if commit:
        db.commit()
    else:
        db.flush()
    db.refresh(row)


def create_lead(
    db: Session,
    organization_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    values: dict[str, object],
    *,
    commit: bool = True,
) -> Lead:
    owner_provided = "owner_user_id" in values
    owner_id = values.get("owner_user_id") if owner_provided else actor_user_id
    if owner_id is not None and not isinstance(owner_id, uuid.UUID):
        raise AppError(422, "invalid_owner", "Owner must belong to this organization")
    if isinstance(owner_id, uuid.UUID):
        _owner(db, organization_id, owner_id)
    company_id = values.get("company_id")
    contact_id = values.get("contact_id")
    if isinstance(company_id, uuid.UUID):
        _company(db, organization_id, company_id)
    if isinstance(contact_id, uuid.UUID):
        _contact(db, organization_id, contact_id)
    validate_links(
        db,
        organization_id,
        company_id=company_id if isinstance(company_id, uuid.UUID) else None,
        contact_id=contact_id if isinstance(contact_id, uuid.UUID) else None,
    )
    values["owner_user_id"] = owner_id
    lead = Lead(organization_id=organization_id, **_with_origin(values))
    db.add(lead)
    _persist(db, lead, commit=commit)
    return lead


def get_lead(
    db: Session, organization_id: uuid.UUID, lead_id: uuid.UUID, *, lock: bool = False
) -> Lead:
    return _lead(db, organization_id, lead_id, lock=lock)


def update_lead(
    db: Session,
    organization_id: uuid.UUID,
    lead_id: uuid.UUID,
    values: dict[str, object],
    *,
    commit: bool = True,
) -> Lead:
    lead = _lead(db, organization_id, lead_id)
    owner_id = values.get("owner_user_id")
    company_id = values.get("company_id")
    contact_id = values.get("contact_id")
    if isinstance(owner_id, uuid.UUID):
        _owner(db, organization_id, owner_id)
    if isinstance(company_id, uuid.UUID):
        _company(db, organization_id, company_id)
    if isinstance(contact_id, uuid.UUID):
        _contact(db, organization_id, contact_id)
    changed = tuple(key for key in ("company_id", "contact_id") if values.get(key) is not None)
    validate_links(
        db,
        organization_id,
        company_id=_uuid_or(values, "company_id", lead.company_id),
        contact_id=_uuid_or(values, "contact_id", lead.contact_id),
        changed=changed,
    )
    _apply(lead, _editable(values))
    _persist(db, lead, commit=commit)
    return lead


def delete_lead(db: Session, organization_id: uuid.UUID, lead_id: uuid.UUID) -> None:
    lead = _lead(db, organization_id, lead_id)
    _archive(lead, True)
    db.commit()


def convert_lead(
    db: Session, organization_id: uuid.UUID, lead_id: uuid.UUID
) -> tuple[Opportunity, bool]:
    lead = _lead(db, organization_id, lead_id, lock=True)
    if lead.archived_at is not None:
        raise AppError(409, "lead_archived", "Restore this lead before adding it to the pipeline.")
    if lead.status in {LeadStatus.lost, LeadStatus.unqualified}:
        raise AppError(
            409, "lead_not_convertible", "Qualify this lead before adding it to the pipeline."
        )
    existing = db.scalar(
        select(Opportunity).where(
            Opportunity.organization_id == organization_id,
            Opportunity.lead_id == lead.id,
            Opportunity.archived_at.is_(None),
        )
    )
    if existing is not None:
        return existing, False
    stage = db.scalar(
        select(PipelineStage)
        .where(PipelineStage.organization_id == organization_id, PipelineStage.active.is_(True))
        .order_by(PipelineStage.position.asc())
    )
    if lead.owner_user_id is None:
        raise AppError(409, "lead_unassigned", "Assign the lead before converting it")
    row = Opportunity(
        organization_id=organization_id,
        title=lead.title,
        owner_user_id=lead.owner_user_id,
        company_id=lead.company_id,
        contact_id=lead.contact_id,
        lead_id=lead.id,
        stage=stage.key if stage is not None else "new",
        currency="USD",
    )
    db.add(row)
    if lead.status in {LeadStatus.new, LeadStatus.contacted}:
        lead.status = LeadStatus.qualified
    db.flush()
    return row, True


def restore_lead(db: Session, organization_id: uuid.UUID, lead_id: uuid.UUID) -> Lead:
    lead = _lead(db, organization_id, lead_id)
    validate_links(
        db,
        organization_id,
        company_id=lead.company_id,
        contact_id=lead.contact_id,
        changed=(),
    )
    _archive(lead, False)
    db.commit()
    db.refresh(lead)
    return lead


def list_inquiries(
    db: Session,
    organization_id: uuid.UUID,
    *,
    q: str | None,
    company_id: uuid.UUID | None,
    page: int,
    page_size: int,
    include_archived: bool = False,
) -> tuple[list[Inquiry], int]:
    query = _archive_filter(
        select(Inquiry).where(Inquiry.organization_id == organization_id),
        Inquiry,
        include_archived,
    )
    if company_id is not None:
        query = query.where(Inquiry.company_id == company_id)
    if q and q.strip():
        term = f"%{q.strip()}%"
        query = query.where(or_(Inquiry.subject.ilike(term), Inquiry.body.ilike(term)))
    query = query.order_by(Inquiry.created_at.desc())
    return _page(db, query, page, page_size)


def create_inquiry(
    db: Session, organization_id: uuid.UUID, values: dict[str, object], *, commit: bool = True
) -> Inquiry:
    company_id = values.get("company_id")
    lead_id = values.get("lead_id")
    if isinstance(company_id, uuid.UUID):
        _company(db, organization_id, company_id)
    if isinstance(lead_id, uuid.UUID):
        parent = _lead(db, organization_id, lead_id)
        if values.get("origin") is None:
            values["origin"] = parent.origin
    validate_links(
        db,
        organization_id,
        company_id=company_id if isinstance(company_id, uuid.UUID) else None,
        lead_id=lead_id if isinstance(lead_id, uuid.UUID) else None,
        require_lead_company=True,
    )
    inquiry = Inquiry(organization_id=organization_id, **_with_origin(values))
    db.add(inquiry)
    _persist(db, inquiry, commit=commit)
    return inquiry


def get_inquiry(db: Session, organization_id: uuid.UUID, inquiry_id: uuid.UUID) -> Inquiry:
    return _require(
        db.scalar(
            select(Inquiry).where(
                Inquiry.id == inquiry_id, Inquiry.organization_id == organization_id
            )
        )
    )


def update_inquiry(
    db: Session, organization_id: uuid.UUID, inquiry_id: uuid.UUID, values: dict[str, object]
) -> Inquiry:
    inquiry = get_inquiry(db, organization_id, inquiry_id)
    company_id = values.get("company_id")
    lead_id = values.get("lead_id")
    if isinstance(company_id, uuid.UUID):
        _company(db, organization_id, company_id)
    if isinstance(lead_id, uuid.UUID):
        _lead(db, organization_id, lead_id)
    changed = tuple(key for key in ("company_id", "lead_id") if values.get(key) is not None)
    validate_links(
        db,
        organization_id,
        company_id=_uuid_or(values, "company_id", inquiry.company_id),
        lead_id=_uuid_or(values, "lead_id", inquiry.lead_id),
        changed=changed,
        require_lead_company=True,
    )
    _apply(inquiry, _editable(values))
    db.commit()
    db.refresh(inquiry)
    return inquiry


def delete_inquiry(db: Session, organization_id: uuid.UUID, inquiry_id: uuid.UUID) -> None:
    inquiry = get_inquiry(db, organization_id, inquiry_id)
    _archive(inquiry, True)
    db.commit()


def restore_inquiry(db: Session, organization_id: uuid.UUID, inquiry_id: uuid.UUID) -> Inquiry:
    inquiry = get_inquiry(db, organization_id, inquiry_id)
    _archive(inquiry, False)
    db.commit()
    db.refresh(inquiry)
    return inquiry


def list_interactions(
    db: Session, organization_id: uuid.UUID, lead_id: uuid.UUID
) -> list[Interaction]:
    _lead(db, organization_id, lead_id)
    return list(
        db.scalars(
            select(Interaction)
            .where(Interaction.lead_id == lead_id, Interaction.organization_id == organization_id)
            .order_by(Interaction.created_at.asc())
        ).all()
    )


def add_interaction(
    db: Session,
    organization_id: uuid.UUID,
    lead_id: uuid.UUID,
    author_user_id: uuid.UUID,
    values: dict[str, object],
    *,
    commit: bool = True,
) -> Interaction:
    lead = _lead(db, organization_id, lead_id)
    interaction = Interaction(
        organization_id=organization_id,
        lead_id=lead_id,
        author_user_id=author_user_id,
        **_with_origin(values, default=lead.origin),
    )
    db.add(interaction)
    _persist(db, interaction, commit=commit)
    return interaction


_CRM_STOP_WORDS = {
    "what",
    "when",
    "where",
    "which",
    "about",
    "status",
    "with",
    "from",
    "that",
    "this",
    "have",
    "does",
    "your",
    "their",
    "lead",
    "leads",
    "company",
    "contact",
}


def _search_terms(query_text: str) -> list[str]:
    words = re.findall(r"[A-Za-z0-9][A-Za-z0-9'+-]{3,}", query_text)
    terms: list[str] = []
    for word in words:
        if word.lower() in _CRM_STOP_WORDS or word in terms:
            continue
        terms.append(word)
    return terms[:8]


def search_records(
    db: Session, organization_id: uuid.UUID, query_text: str, limit: int = 5
) -> list[dict[str, str]]:
    terms = _search_terms(query_text)
    if not terms:
        return []
    records: list[dict[str, str]] = []
    company_match = or_(*[Company.name.ilike(f"%{term}%") for term in terms])
    companies = db.scalars(
        select(Company)
        .where(Company.organization_id == organization_id, company_match)
        .order_by(Company.name.asc())
        .limit(limit)
    ).all()
    for company in companies:
        records.append(
            {
                "record_type": "company",
                "record_id": str(company.id),
                "title": company.name,
                "excerpt": company.industry or company.website or company.name,
            }
        )
    lead_match = or_(
        *[
            or_(
                Lead.title.ilike(f"%{term}%"),
                Lead.notes.ilike(f"%{term}%"),
                Lead.source.ilike(f"%{term}%"),
            )
            for term in terms
        ]
    )
    leads = db.scalars(
        select(Lead)
        .where(Lead.organization_id == organization_id, lead_match)
        .order_by(Lead.updated_at.desc())
        .limit(limit)
    ).all()
    for lead in leads:
        records.append(
            {
                "record_type": "lead",
                "record_id": str(lead.id),
                "title": lead.title,
                "excerpt": f"Status: {_text(lead.status)}. {lead.notes or ''}".strip(),
            }
        )
    contact_match = or_(
        *[
            or_(Contact.full_name.ilike(f"%{term}%"), Contact.email.ilike(f"%{term}%"))
            for term in terms
        ]
    )
    contacts = db.scalars(
        select(Contact)
        .where(Contact.organization_id == organization_id, contact_match)
        .order_by(Contact.full_name.asc())
        .limit(limit)
    ).all()
    for contact in contacts:
        records.append(
            {
                "record_type": "contact",
                "record_id": str(contact.id),
                "title": contact.full_name,
                "excerpt": contact.email or contact.title or contact.full_name,
            }
        )
    inquiry_match = or_(
        *[
            or_(Inquiry.subject.ilike(f"%{term}%"), Inquiry.body.ilike(f"%{term}%"))
            for term in terms
        ]
    )
    inquiries = db.scalars(
        select(Inquiry)
        .where(Inquiry.organization_id == organization_id, inquiry_match)
        .order_by(Inquiry.created_at.desc())
        .limit(limit)
    ).all()
    for inquiry in inquiries:
        records.append(
            {
                "record_type": "inquiry",
                "record_id": str(inquiry.id),
                "title": inquiry.subject,
                "excerpt": (inquiry.body or inquiry.subject)[:400],
            }
        )
    return records[:limit]
