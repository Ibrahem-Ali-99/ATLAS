"""Prepare isolated fictional ATLAS 2.0 workspaces for connected evaluation."""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.security import hash_password
from app.domains.evaluation.atlas20_retrieval import (
    DEV_DOCUMENTS,
    VALIDATION_DOCUMENTS,
)
from app.domains.identity.models import Membership, MembershipRole, Organization, User
from app.domains.knowledge.service import claim_ingestion_job, run_ingestion_job, store_upload
from app.domains.provenance.origin import Origin
from app.scripts.evaluate_atlas20 import DockerOllamaEmbeddingClient


def main() -> None:
    if os.environ.get("ATLAS20_OLLAMA") != "yes":
        raise SystemExit("blocked: set ATLAS20_OLLAMA=yes for fictional benchmark preparation")
    if get_settings().public_inference_enabled:
        raise SystemExit("blocked: public inference must remain disabled")
    embedder = DockerOllamaEmbeddingClient()
    with SessionLocal() as db:
        for label, documents in (
            ("dev", DEV_DOCUMENTS),
            ("validation", VALIDATION_DOCUMENTS),
        ):
            suffix = uuid.uuid4().hex[:10]
            user = User(
                email=f"atlas20-{label}-{suffix}@example.com",
                full_name="ATLAS 2.0 Fictional Evaluator",
                password_hash=hash_password("atlas20-disposable-password"),
                email_verified_at=datetime.now(UTC),
            )
            organization = Organization(
                name=f"ATLAS 2.0 {label.title()} Evaluation",
                slug=f"atlas20-{label}-{suffix}",
            )
            db.add_all([user, organization])
            db.flush()
            db.add(
                Membership(
                    user_id=user.id,
                    organization_id=organization.id,
                    role=MembershipRole.admin,
                )
            )
            db.commit()
            for document in documents:
                store_upload(
                    db,
                    organization.id,
                    user.id,
                    filename=document["filename"],
                    media_type="text/plain",
                    payload=document["text"].encode(),
                    origin=Origin.evaluation,
                )
            while True:
                worker_id = f"atlas20-seed-{uuid.uuid4()}"
                job = claim_ingestion_job(worker_id)
                if job is None:
                    break
                run_ingestion_job(job, worker_id, embedder)
            print(f"ATLAS20_WORKSPACE|{label}|{organization.slug}|{organization.id}")


if __name__ == "__main__":
    main()
