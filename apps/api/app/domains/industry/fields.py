from __future__ import annotations

import re
from datetime import date
from typing import Any

from app.core.errors import AppError
from app.domains.industry.catalog import FieldSpec
from app.domains.industry.models import CrmFieldDefinition

_SECRET_SHAPED = re.compile(r"(sk_live_|rk_live_|password\s*=|BEGIN PRIVATE KEY)", re.I)


def validate_field_value(definition: CrmFieldDefinition | FieldSpec, raw: Any) -> Any:
    field_type = definition.field_type
    options = list(definition.options or [])
    if raw is None:
        if getattr(definition, "required", False):
            raise AppError(422, "invalid_field_value", f"{definition.label} is required")
        return None
    if _SECRET_SHAPED.search(str(raw)):
        raise AppError(422, "invalid_field_value", "That value is not accepted")
    if field_type == "text":
        text = str(raw).strip()
        if len(text) > 200:
            raise AppError(422, "invalid_field_value", f"{definition.label} is too long")
        return text
    if field_type == "long_text":
        text = str(raw).strip()
        if len(text) > 4000:
            raise AppError(422, "invalid_field_value", f"{definition.label} is too long")
        return text
    if field_type == "number":
        try:
            number = float(raw)
        except (TypeError, ValueError) as exc:
            raise AppError(
                422, "invalid_field_value", f"{definition.label} must be a number"
            ) from exc
        if number < 0 or number > 1_000_000_000:
            raise AppError(
                422, "invalid_field_value", f"{definition.label} is outside the allowed range"
            )
        return number
    if field_type == "date":
        try:
            return date.fromisoformat(str(raw)[:10]).isoformat()
        except ValueError as exc:
            raise AppError(
                422, "invalid_field_value", f"{definition.label} must be a date"
            ) from exc
    if field_type == "boolean":
        if not isinstance(raw, bool):
            raise AppError(422, "invalid_field_value", f"{definition.label} must be true or false")
        return raw
    if field_type == "select":
        text = str(raw).strip()
        if text not in options:
            raise AppError(
                422, "invalid_field_value", f"{definition.label} is not an allowed option"
            )
        return text
    if field_type == "multi_select":
        if not isinstance(raw, list):
            raise AppError(422, "invalid_field_value", f"{definition.label} must be a list")
        values = [str(item).strip() for item in raw]
        if any(item not in options for item in values):
            raise AppError(
                422, "invalid_field_value", f"{definition.label} contains an invalid option"
            )
        return values
    raise AppError(422, "invalid_field_type", "That field type is not supported")
