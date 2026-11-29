"""Tenant-scoped, deterministic entity resolution for multi-tool plans."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.crm.models import Company, Contact, Lead, Opportunity


@dataclass(frozen=True)
class EntityMatch:
    kind: str
    id: uuid.UUID | None
    label: str
    confidence: str
    candidates: tuple[dict[str, str], ...] = ()

    @property
    def ambiguous(self) -> bool:
        return bool(self.candidates) and self.id is None


def normalize(value: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", value.casefold()).split())


def resolve_entity(db: Session, organization_id: uuid.UUID, kind: str, query: str) -> EntityMatch:
    models: dict[str, tuple[Any, str]] = {
        "company": (Company, "name"),
        "contact": (Contact, "full_name"),
        "lead": (Lead, "title"),
        "opportunity": (Opportunity, "title"),
    }
    if kind not in models:
        return EntityMatch(kind=kind, id=None, label=query, confidence="unsupported")
    model, field = models[kind]
    rows = list(
        db.scalars(
            select(model).where(
                model.organization_id == organization_id,
                model.archived_at.is_(None),
            )
        ).all()
    )
    text = query.strip()
    try:
        parsed = uuid.UUID(text)
    except (ValueError, AttributeError):
        parsed = None
    if parsed is not None:
        row = next((item for item in rows if item.id == parsed), None)
        if row is not None:
            return EntityMatch(kind, row.id, str(getattr(row, field)), "id")
    folded = normalize(text)
    exact = [row for row in rows if normalize(str(getattr(row, field))) == folded]
    if len(exact) == 1:
        return EntityMatch(kind, exact[0].id, str(getattr(exact[0], field)), "exact")
    candidates = [
        {"id": str(row.id), "label": str(getattr(row, field))}
        for row in rows
        if folded and folded in normalize(str(getattr(row, field)))
    ]
    if len(candidates) == 1:
        return EntityMatch(kind, uuid.UUID(candidates[0]["id"]), candidates[0]["label"], "contains")
    return EntityMatch(
        kind, None, text, "ambiguous" if candidates else "not_found", tuple(candidates[:8])
    )
