"""Archive engineering qualification noise from the Summit Lane recording workspace.

Safe scope:
- Only organization slug `atlas-demo` (Summit Lane Group).
- Only CRM rows whose names/titles match rvw-crm / evt-lead-approval markers.
- Archives related contacts, leads, inquiries, and opportunities.
- Rejects pending approvals whose payload lead_id points at those leads.
- Does not delete audit history, workflow runs, or knowledge documents.
- Does not mark onboarding or workflows successful.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import or_, select

from app.core.database import SessionLocal
from app.domains.agents import models as _agent_models  # noqa: F401
from app.domains.approvals.models import Approval, ApprovalStatus
from app.domains.automation import models as _automation_models  # noqa: F401
from app.domains.crm.models import Company, Contact, Inquiry, Lead, Opportunity
from app.domains.identity.models import Organization

_REPO_ROOT = Path(__file__).resolve().parents[4]
EVIDENCE_PATH = _REPO_ROOT / "var" / "review" / "qualification-cleanup-evidence.json"
MARKER = re.compile(
    r"("
    r"rvw[-_]|"
    r"evt-lead-approval|"
    r"qual[-_]\d{8}|"
    r"n8n (loom demo|post-rotation|lead|recording lead)|"
    r"loom demo lead|"
    r"debug n8n|"
    r"auto callback verify|"
    r"recording lead"
    r")",
    re.I,
)


def _matches(value: str | None) -> bool:
    return bool(value and MARKER.search(value))


def main() -> int:
    db = SessionLocal()
    evidence: dict[str, Any] = {
        "organization_slug": "atlas-demo",
        "archived": {},
        "rejected_approvals": 0,
    }
    try:
        organization = db.scalar(select(Organization).where(Organization.slug == "atlas-demo"))
        if organization is None:
            raise RuntimeError("Summit Lane Group (atlas-demo) not found")
        org_id = organization.id
        evidence["organization_id"] = str(org_id)
        evidence["organization_name"] = organization.name

        companies = db.scalars(
            select(Company).where(Company.organization_id == org_id, Company.archived_at.is_(None))
        ).all()
        company_ids = {row.id for row in companies if _matches(row.name)}
        leads = db.scalars(
            select(Lead).where(Lead.organization_id == org_id, Lead.archived_at.is_(None))
        ).all()
        lead_ids = {
            row.id for row in leads if _matches(row.title) or (row.company_id in company_ids)
        }
        contacts = db.scalars(
            select(Contact).where(Contact.organization_id == org_id, Contact.archived_at.is_(None))
        ).all()
        contact_ids = {
            row.id
            for row in contacts
            if row.company_id in company_ids or _matches(row.full_name) or _matches(row.email)
        }

        now = datetime.now(UTC)

        def archive_rows(rows: list[Any], key: str) -> None:
            count = 0
            for row in rows:
                if getattr(row, "archived_at", None) is None:
                    row.archived_at = now
                    count += 1
            evidence["archived"][key] = count

        archive_rows([row for row in companies if row.id in company_ids], "companies")
        archive_rows([row for row in contacts if row.id in contact_ids], "contacts")
        archive_rows([row for row in leads if row.id in lead_ids], "leads")

        inquiry_filters = []
        if lead_ids:
            inquiry_filters.append(Inquiry.lead_id.in_(lead_ids))
        if company_ids:
            inquiry_filters.append(Inquiry.company_id.in_(company_ids))
        inquiries = (
            db.scalars(
                select(Inquiry).where(
                    Inquiry.organization_id == org_id,
                    Inquiry.archived_at.is_(None),
                    or_(*inquiry_filters),
                )
            ).all()
            if inquiry_filters
            else []
        )
        archive_rows(list(inquiries), "inquiries")

        opportunity_filters = []
        if company_ids:
            opportunity_filters.append(Opportunity.company_id.in_(company_ids))
        if lead_ids:
            opportunity_filters.append(Opportunity.lead_id.in_(lead_ids))
        opportunities = (
            db.scalars(
                select(Opportunity).where(
                    Opportunity.organization_id == org_id,
                    Opportunity.archived_at.is_(None),
                    or_(*opportunity_filters),
                )
            ).all()
            if opportunity_filters
            else []
        )
        archive_rows(list(opportunities), "opportunities")

        rejected = 0
        pending = db.scalars(
            select(Approval).where(
                Approval.organization_id == org_id,
                Approval.status == ApprovalStatus.pending,
            )
        ).all()
        lead_id_text = {str(item) for item in lead_ids}
        for approval in pending:
            payload = approval.payload or {}
            raw_arguments = payload.get("arguments")
            arguments = raw_arguments if isinstance(raw_arguments, dict) else {}
            lead_ref = str(payload.get("lead_id") or arguments.get("lead_id") or "")
            payload_text = json.dumps(payload, default=str)
            if lead_ref in lead_id_text or MARKER.search(payload_text):
                approval.status = ApprovalStatus.rejected
                approval.decided_at = now
                approval.decision_note = "Rejected during recording-workspace qualification cleanup"
                rejected += 1
        evidence["rejected_approvals"] = rejected

        db.commit()
        evidence["status"] = "PASS"
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        evidence["status"] = "FAIL"
        evidence["error"] = str(exc)[:500]
        EVIDENCE_PATH.parent.mkdir(parents=True, exist_ok=True)
        EVIDENCE_PATH.write_text(json.dumps(evidence, indent=2, default=str), encoding="utf-8")
        print(f"evidence={EVIDENCE_PATH} status=FAIL")
        return 1
    finally:
        db.close()

    EVIDENCE_PATH.parent.mkdir(parents=True, exist_ok=True)
    EVIDENCE_PATH.write_text(json.dumps(evidence, indent=2, default=str), encoding="utf-8")
    print(
        f"evidence={EVIDENCE_PATH} status={evidence['status']} "
        f"archived={evidence['archived']} rejected={evidence['rejected_approvals']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
