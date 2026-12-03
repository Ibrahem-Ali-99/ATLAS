import uuid
from typing import Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.core.errors import AppError
from app.domains.crm.models import Company, Lead, Opportunity
from app.domains.identity.dependencies import CsrfAdmin, CsrfMember, CurrentUser, DbSession, Member
from app.domains.industry.catalog import catalog_payload, get_pack
from app.domains.industry.service import (
    apply_pack,
    field_values,
    list_field_definitions,
    preview_pack,
    save_field_values,
    workspace_industry,
)

router = APIRouter(tags=["industry"])

EntityType = Literal["lead", "opportunity", "company"]


class ApplyBody(BaseModel):
    pack_id: str = Field(min_length=2, max_length=64)
    version: str | None = None


class FieldValuesBody(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)


@router.get("/industry/catalog")
def industry_catalog(_user: CurrentUser) -> dict[str, object]:
    return {"items": catalog_payload()}


@router.get("/industry/packs/{pack_id}")
def industry_pack(pack_id: str, _user: CurrentUser) -> dict[str, object]:
    return get_pack(pack_id).model_dump()


@router.get("/organizations/{organization_id}/industry")
def get_workspace_industry(member: Member, db: DbSession) -> dict[str, object]:
    return workspace_industry(db, member.organization.id)


@router.post("/organizations/{organization_id}/industry/preview")
def preview_workspace_industry(
    body: ApplyBody, admin: CsrfAdmin, db: DbSession
) -> dict[str, object]:
    if body.version:
        get_pack(body.pack_id, body.version)
    return preview_pack(db, admin.organization.id, body.pack_id)


@router.post("/organizations/{organization_id}/industry/apply")
def apply_workspace_industry(body: ApplyBody, admin: CsrfAdmin, db: DbSession) -> dict[str, object]:
    if body.version:
        get_pack(body.pack_id, body.version)
    return apply_pack(db, admin.organization.id, body.pack_id, admin.user.id)


@router.get("/organizations/{organization_id}/crm-fields")
def get_crm_fields(
    member: Member, db: DbSession, entity_type: EntityType | None = None
) -> dict[str, object]:
    rows = list_field_definitions(db, member.organization.id, entity_type)
    return {
        "items": [
            {
                "id": str(row.id),
                "entity_type": row.entity_type,
                "key": row.key,
                "label": row.label,
                "field_type": row.field_type,
                "required": row.required,
                "options": row.options,
                "display_order": row.display_order,
                "pack_id": row.pack_id,
            }
            for row in rows
        ]
    }


@router.get("/organizations/{organization_id}/{entity_type}/{entity_id}/fields")
def get_record_fields(
    entity_type: EntityType,
    entity_id: uuid.UUID,
    member: Member,
    db: DbSession,
) -> dict[str, object]:
    _require_record(db, member.organization.id, entity_type, entity_id)
    return {
        "entity_type": entity_type,
        "entity_id": str(entity_id),
        "values": field_values(db, member.organization.id, entity_type, entity_id),
    }


@router.put("/organizations/{organization_id}/{entity_type}/{entity_id}/fields")
def put_record_fields(
    entity_type: EntityType,
    entity_id: uuid.UUID,
    body: FieldValuesBody,
    member: CsrfMember,
    db: DbSession,
) -> dict[str, object]:
    _require_record(db, member.organization.id, entity_type, entity_id)
    return {
        "entity_type": entity_type,
        "entity_id": str(entity_id),
        "values": save_field_values(
            db, member.organization.id, entity_type, entity_id, body.values
        ),
    }


def _require_record(
    db: DbSession, organization_id: uuid.UUID, entity_type: EntityType, entity_id: uuid.UUID
) -> None:
    if entity_type == "company":
        found = db.scalar(
            select(Company.id).where(
                Company.id == entity_id, Company.organization_id == organization_id
            )
        )
    elif entity_type == "lead":
        found = db.scalar(
            select(Lead.id).where(Lead.id == entity_id, Lead.organization_id == organization_id)
        )
    else:
        found = db.scalar(
            select(Opportunity.id).where(
                Opportunity.id == entity_id, Opportunity.organization_id == organization_id
            )
        )
    if found is None:
        raise AppError(404, "not_found", "Resource not found")
