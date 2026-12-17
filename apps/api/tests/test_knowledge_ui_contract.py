from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.domains.identity.models import MembershipRole
from app.domains.knowledge.models import Chunk, Document, DocumentStatus
from tests.factories import PASSWORD, make_membership, make_organization, make_user
from tests.helpers import login
from tests.test_crm import _org


def _member(db: Session, client: TestClient, suffix: str) -> tuple[str, str]:
    user = make_user(db, f"ui-{suffix}@example.com", PASSWORD)
    organization = make_organization(db, f"UI {suffix}", f"ui-{suffix}")
    make_membership(db, user, organization, MembershipRole.admin)
    session = login(client, f"ui-{suffix}@example.com", PASSWORD)
    return _org(session), str(user.id)


def test_upload_limits_state_formats_and_size(client: TestClient, db: Session) -> None:
    organization_id, _ = _member(db, client, "limits")

    response = client.get(f"/api/v1/organizations/{organization_id}/documents/limits")

    assert response.status_code == 200
    body = response.json()
    assert body["max_bytes"] > 0
    assert ".pdf" in body["extensions"] and ".docx" in body["extensions"]


def test_upload_limits_require_membership(client: TestClient, db: Session) -> None:
    _member(db, client, "limits-owner")
    other = make_organization(db, "UI other", "ui-other")

    response = client.get(f"/api/v1/organizations/{other.id}/documents/limits")

    assert response.status_code in {403, 404}


def test_chunk_list_reports_the_embedding_model(client: TestClient, db: Session) -> None:
    organization_id, user_id = _member(db, client, "chunks")
    document = Document(
        organization_id=organization_id,
        uploaded_by=user_id,
        title="Policy",
        filename="policy.txt",
        media_type="text/plain",
        byte_size=12,
        storage_path="",
        status=DocumentStatus.ready,
    )
    db.add(document)
    db.flush()
    db.add(
        Chunk(
            organization_id=organization_id,
            document_id=document.id,
            chunk_index=0,
            page_number=None,
            content="Refunds are issued within 14 days.",
            embedding_model="test-embedder",
            section_path="Refunds",
        )
    )
    db.commit()

    response = client.get(f"/api/v1/organizations/{organization_id}/documents/{document.id}/chunks")

    assert response.status_code == 200
    item = response.json()["items"][0]
    assert item["embedding_model"] == "test-embedder"
    assert item["section_path"] == "Refunds"
