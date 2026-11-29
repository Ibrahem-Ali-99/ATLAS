"""Connected ATLAS 2.0 retrieval baseline on independent fictional corpora.

Run explicitly with ``ATLAS20_OLLAMA=yes``. The test uploads through the API,
indexes through the application ingestion worker, and uses the existing private
staging Ollama container only for embeddings. It never touches operational data.
"""

from __future__ import annotations

import json
import os
import subprocess
import time
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy.orm import Session

from app.domains.evaluation.atlas20_retrieval import (
    DEV_DOCUMENTS,
    DEV_QUESTIONS,
    VALIDATION_DOCUMENTS,
    VALIDATION_QUESTIONS,
)
from app.domains.identity.models import MembershipRole
from app.domains.knowledge.retrieval import search_chunks_multi
from app.domains.knowledge.service import claim_ingestion_job, run_ingestion_job
from tests.factories import PASSWORD, make_membership, make_organization, make_user
from tests.helpers import login
from tests.test_crm import _csrf, _org

pytestmark = pytest.mark.skipif(
    os.environ.get("ATLAS20_OLLAMA") != "yes",
    reason="connected ATLAS 2.0 evaluation requires explicit ATLAS20_OLLAMA=yes",
)


@pytest.fixture(autouse=True)
def _local_embedding_settings(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("ATLAS_EMBEDDING_PROVIDER", "ollama")
    monkeypatch.setenv("ATLAS_EMBEDDING_BASE_URL", "http://ollama:11434/v1")
    monkeypatch.setenv("ATLAS_EMBEDDING_MODEL", "nomic-embed-text:v1.5")
    monkeypatch.setenv("ATLAS_EMBEDDING_DIMENSIONS", "768")
    from app.core.config import get_settings

    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


class DockerOllamaEmbeddingClient:
    """Use the existing private staging Ollama network without publishing it."""

    def embed(self, texts: list[str]) -> list[list[float]]:
        payload = json.dumps({"model": "nomic-embed-text:v1.5", "input": texts})
        script = (
            "const fs=require('fs');"
            "const body=JSON.parse(fs.readFileSync(0,'utf8'));"
            "fetch('http://ollama:11434/api/embed',{method:'POST',"
            "headers:{'content-type':'application/json'},body:JSON.stringify(body)})"
            ".then(async r=>{const x=await r.json();"
            "if(!r.ok){throw new Error(JSON.stringify(x));}"
            "process.stdout.write(JSON.stringify(x));})"
            ".catch(e=>{console.error(e.message);process.exit(1);});"
        )
        result = subprocess.run(
            ["docker", "exec", "-i", "atlas-staging-n8n-1", "node", "-e", script],
            input=payload,
            text=True,
            capture_output=True,
            check=True,
        )
        response = json.loads(result.stdout)
        vectors = response.get("embeddings")
        if not isinstance(vectors, list):
            raise AssertionError(f"Ollama returned no embeddings: {response}")
        return vectors


def test_atlas20_connected_retrieval_baseline_and_context_expansion(
    client: Any, db: Session
) -> None:
    embedder = DockerOllamaEmbeddingClient()
    development = _workspace(client, db, DEV_DOCUMENTS, "atlas20-dev", embedder)
    validation = _workspace(client, db, VALIDATION_DOCUMENTS, "atlas20-validation", embedder)
    dev_result = _score(db, development, DEV_QUESTIONS, embedder)
    validation_result = _score(db, validation, VALIDATION_QUESTIONS, embedder)
    print("ATLAS20_DEV_RETRIEVAL", json.dumps(dev_result, sort_keys=True))
    print("ATLAS20_VALIDATION_RETRIEVAL", json.dumps(validation_result, sort_keys=True))
    assert dev_result["answerable_cases"] > 0
    assert validation_result["answerable_cases"] > 0


def _workspace(
    client: Any,
    db: Session,
    documents: list[dict[str, str]],
    label: str,
    embedder: DockerOllamaEmbeddingClient,
) -> uuid.UUID:
    email = f"{label}-{uuid.uuid4().hex[:8]}@example.com"
    user = make_user(db, email)
    organization = make_organization(db, label, f"{label}-{uuid.uuid4().hex[:8]}")
    make_membership(db, user, organization, MembershipRole.admin)
    session = login(client, email, PASSWORD)
    headers = _csrf(session)
    org = _org(session)
    for document in documents:
        uploaded = client.post(
            f"/api/v1/organizations/{org}/documents",
            files={"file": (document["filename"], document["text"].encode(), "text/plain")},
            headers=headers,
        )
        assert uploaded.status_code == 201, uploaded.text
        worker_id = f"atlas20-{uuid.uuid4()}"
        job = claim_ingestion_job(worker_id)
        assert job is not None
        run_ingestion_job(job, worker_id, embedder)
    return organization.id


def _score(
    db: Session,
    organization_id: uuid.UUID,
    questions: list[dict[str, Any]],
    embedder: DockerOllamaEmbeddingClient,
) -> dict[str, float | int]:
    answerable = [case for case in questions if not case["abstain"]]
    abstain = [case for case in questions if case["abstain"]]
    baseline_coverage: list[float] = []
    recall: list[float] = []
    abstain_accuracy: list[float] = []
    latency: list[float] = []
    for case in answerable:
        started = time.perf_counter()
        baseline = search_chunks_multi(
            db, organization_id, case["question"], embedder, pipeline="answerable"
        )
        latency.append((time.perf_counter() - started) * 1000)
        baseline_blob = "\n".join(row.content for row in baseline).lower()
        baseline_coverage.append(_term_fraction(case["terms"], baseline_blob))
        recall.append(
            1.0 if set(case["relevant"]) & {row.document_title for row in baseline} else 0.0
        )
    for case in abstain:
        baseline = search_chunks_multi(
            db, organization_id, case["question"], embedder, pipeline="answerable"
        )
        abstain_accuracy.append(1.0 if not baseline else 0.0)
    return {
        "answerable_cases": len(answerable),
        "required_evidence_coverage": round(_mean(baseline_coverage), 4),
        "document_recall": round(_mean(recall), 4),
        "abstention_accuracy": round(_mean(abstain_accuracy), 4),
        "latency_ms": round(_mean(latency), 2),
    }


def _term_fraction(terms: list[str], text: str) -> float:
    if not terms:
        return 1.0
    return sum(term.lower() in text for term in terms) / len(terms)


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0
