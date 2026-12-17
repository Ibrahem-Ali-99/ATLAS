"""Retrieval evaluation harness (Phase 3.2).

Seeds a fictional business library through the real upload endpoint and ingestion
worker, then scores retrieval variants against passage-level labels written before
measurement (tests/data/knowledge_eval_cases.json).

Embeddings here are the deterministic hash embedder. They exercise infrastructure and
lexical behaviour only. They are NOT evidence of semantic retrieval quality.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from collections import defaultdict
from pathlib import Path
from statistics import median
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.assistant.tools import KnowledgeArgs, ToolContext, _knowledge
from app.domains.evaluation.rag_metrics import mean, ndcg_at_k, reciprocal_rank
from app.domains.identity.models import MembershipRole
from app.domains.knowledge.attribution import attribute_answer
from app.domains.knowledge.models import Chunk, Document
from app.domains.knowledge.retrieval import RetrievedChunk, search_chunks, search_chunks_multi
from app.domains.knowledge.service import (
    claim_ingestion_job,
    run_ingestion_job,
    store_upload,
)
from app.integrations.language import get_embedding_client
from tests.ai_clients import HashEmbeddingClient
from tests.factories import PASSWORD, make_membership, make_organization, make_user
from tests.helpers import login
from tests.test_crm import _csrf, _org


def make_embedder() -> Any:
    """Hash embedder by default. ATLAS_KB_EVAL_EMBEDDER=ollama uses the configured local model.

    The local run needs ATLAS_EMBEDDING_PROVIDER=ollama, ATLAS_EMBEDDING_MODEL,
    ATLAS_EMBEDDING_DIMENSIONS=768 and ATLAS_EMBEDDING_BASE_URL in the environment.
    """

    if os.environ.get("ATLAS_KB_EVAL_EMBEDDER") == "ollama":
        from app.core.config import get_settings
        from app.integrations.language import OpenAICompatibleEmbeddingClient

        settings = get_settings()
        # tests/bootstrap.py pins the OpenAI settings; this opt-in run points the cached
        # settings at the local model for the whole process (768-wide index).
        for name, value in {
            "embedding_provider": "ollama",
            "embedding_base_url": os.environ.get(
                "ATLAS_KB_EVAL_OLLAMA_URL", "http://127.0.0.1:11434/v1"
            ),
            "embedding_model": os.environ.get(
                "ATLAS_KB_EVAL_OLLAMA_MODEL", "nomic-embed-text:v1.5"
            ),
            "embedding_dimensions": 768,
            "embedding_api_key": "",
        }.items():
            setattr(settings, name, value)
        settings.rag_semantic_promotion = os.environ.get("ATLAS_KB_EVAL_PROMOTION") == "1"
        if os.environ.get("ATLAS_KB_EVAL_NO_SEMCAND") == "1":  # Phase 3.2b behaviour
            from app.domains.knowledge import retrieval

            retrieval.SEMANTIC_CANDIDATES = 0
        return OpenAICompatibleEmbeddingClient(settings)
    return HashEmbeddingClient()


DATA = Path(__file__).parent / "data"
CORPUS = DATA / "knowledge_corpus"
CASES = DATA / "knowledge_eval_cases.json"
K = 5
# Document key -> uploaded filename. pricing-policy is replaced by its v2 file after
# indexing, and legacy-rate-card-2023 is archived, to exercise updated and archived docs.
UPLOADS = {
    "service-catalog": "service-catalog.md",
    "pricing-policy": "pricing-policy.md",
    "legacy-rate-card-2023": "legacy-rate-card-2023.txt",
    "master-services-terms": "master-services-terms.txt",
    "sla-commitments": "sla-commitments.md",
    "onboarding-requirements": "onboarding-requirements.txt",
    "billing-policy-us": "billing-policy-us.md",
    "billing-policy-eu-addendum": "billing-policy-eu-addendum.md",
    "dock-operations-procedure": "dock-operations-procedure.txt",
    "cold-chain-procedure": "cold-chain-procedure.md",
    "security-requirements": "security-requirements.txt",
    "high-value-cage-security": "high-value-cage-security.txt",
    "holiday-schedule": "holiday-schedule.md",
    "supplier-bulletin": "supplier-bulletin.txt",
    "forklift-safety-handbook": "forklift-safety-handbook.txt",
}


def media_type(name: str) -> str:
    return "text/markdown" if name.endswith(".md") else "text/plain"


# Phase 3.2c documents. Loaded only with ATLAS_KB_EVAL_EXTRA_DOCS=1 so older sets keep
# their original corpus.
UPLOADS_EXTRA = {
    "returns-and-claims-policy": "returns-and-claims-policy.md",
    "vehicle-and-driver-requirements": "vehicle-and-driver-requirements.txt",
    "energy-and-sustainability": "energy-and-sustainability.md",
    "incident-escalation-matrix": "incident-escalation-matrix.md",
}


def uploads() -> dict[str, str]:
    extra = UPLOADS_EXTRA if os.environ.get("ATLAS_KB_EVAL_EXTRA_DOCS") == "1" else {}
    return {**UPLOADS, **extra}


class KnowledgeWorld:
    def __init__(self) -> None:
        self.org = ""
        self.org_id = uuid.UUID(int=0)
        self.user_id = uuid.UUID(int=0)
        self.rival_org_id = uuid.UUID(int=0)
        self.rival_user_id = uuid.UUID(int=0)
        self.headers: dict[str, str] = {}
        self.docs: dict[str, uuid.UUID] = {}
        self.key_by_id: dict[uuid.UUID, str] = {}


def process_all(embedder: Any | None = None) -> int:
    """Run queued ingestion jobs to completion with the deterministic embedder."""

    done = 0
    while True:
        worker_id = f"kb-eval-{uuid.uuid4()}"
        job = claim_ingestion_job(worker_id)
        if job is None:
            return done
        run_ingestion_job(job, worker_id, embedder or make_embedder())
        done += 1


def seed_knowledge_world(client: TestClient, db: Session) -> KnowledgeWorld:
    world = KnowledgeWorld()
    client.app.dependency_overrides[get_embedding_client] = lambda: make_embedder()
    admin = make_user(db, "kb-admin@example.com", full_name="Kay Admin")
    organization = make_organization(db, "Northgate", f"northgate-{uuid.uuid4().hex[:8]}")
    make_membership(db, admin, organization, MembershipRole.admin)
    rival_user = make_user(db, "kb-rival@example.com", full_name="Rob Rival")
    rival = make_organization(db, "Rival Haulage", f"rival-haulage-{uuid.uuid4().hex[:8]}")
    make_membership(db, rival_user, rival, MembershipRole.admin)
    world.org_id, world.user_id = organization.id, admin.id
    world.rival_org_id, world.rival_user_id = rival.id, rival_user.id
    session = login(client, "kb-admin@example.com", PASSWORD)
    world.headers = _csrf(session)
    world.org = _org(session)
    for key, filename in uploads().items():
        response = client.post(
            f"/api/v1/organizations/{world.org}/documents",
            files={"file": (filename, (CORPUS / filename).read_bytes(), media_type(filename))},
            headers=world.headers,
        )
        assert response.status_code == 201, response.text
        world.docs[key] = uuid.UUID(response.json()["id"])
    process_all()
    replaced = client.post(
        f"/api/v1/organizations/{world.org}/documents/{world.docs['pricing-policy']}/content",
        files={
            "file": (
                "pricing-policy-v2.md",
                (CORPUS / "pricing-policy-v2.md").read_bytes(),
                "text/markdown",
            )
        },
        headers=world.headers,
    )
    assert replaced.status_code == 200, replaced.text
    process_all()
    archived = client.post(
        f"/api/v1/organizations/{world.org}/documents/"
        f"{world.docs['legacy-rate-card-2023']}/archive",
        headers=world.headers,
    )
    assert archived.status_code == 200, archived.text
    store_upload(
        db,
        rival.id,
        rival_user.id,
        filename="rival-pricing.md",
        media_type="text/markdown",
        payload=(CORPUS / "rival-pricing.md").read_bytes(),
    )
    process_all()
    world.key_by_id = {value: key for key, value in world.docs.items()}
    return world


def _norm(text: str) -> str:
    return " ".join(text.lower().split())


def load_cases(split: str | None = None) -> list[dict[str, Any]]:
    """Heldout cases are excluded unless asked for (ATLAS_KB_EVAL_HELDOUT=only|include)."""

    override = os.environ.get("ATLAS_KB_EVAL_CASES")
    if override:  # an alternate independent set (e.g. Phase 3.2b H2): all its cases are used
        loaded: list[dict[str, Any]] = json.loads(Path(override).read_text(encoding="utf-8"))[
            "cases"
        ]
        return [case for case in loaded if split is None or case["split"] == split]
    mode = os.environ.get("ATLAS_KB_EVAL_HELDOUT", "exclude")
    cases: list[dict[str, Any]] = json.loads(CASES.read_text(encoding="utf-8"))["cases"]
    if mode == "exclude":
        cases = [case for case in cases if case["split"] != "heldout"]
    elif mode == "only":
        cases = [case for case in cases if case["split"] == "heldout"]
    return [case for case in cases if split is None or case["split"] == split]


# --- retrievers ---------------------------------------------------------------------


def _tool(db: Session, world: KnowledgeWorld, org_id: uuid.UUID, question: str) -> list[Any]:
    ctx = ToolContext(
        db=db,
        organization_id=org_id,
        user_id=world.user_id,
        role=MembershipRole.admin,
        embedder=make_embedder(),
    )
    outcome = _knowledge(ctx, KnowledgeArgs(query=question))
    return [*(outcome.documents or []), *outcome.weak_documents]


def retriever(name: str, db: Session, world: KnowledgeWorld) -> Any:
    embedder = make_embedder()

    def single(pipeline: Any) -> Any:
        return lambda org_id, q: search_chunks(
            db, org_id, q, embedder, limit=K, pipeline=pipeline, include_weak=True
        )

    if name == "production_core":
        return lambda org_id, q: search_chunks_multi(
            db, org_id, q, embedder, limit=K, include_weak=True
        )
    if name == "assistant_tool":
        return lambda org_id, q: _tool(db, world, org_id, q)
    return single(name)


VARIANTS = [
    "lexical",
    "dense",
    "baseline",
    "hybrid",
    "hybrid_full",
    "production_core",
    "assistant_tool",
]


# --- scoring ------------------------------------------------------------------------


def _chunks_by_doc(db: Session, world: KnowledgeWorld) -> dict[str, list[Chunk]]:
    out: dict[str, list[Chunk]] = defaultdict(list)
    for chunk in db.scalars(select(Chunk).where(Chunk.organization_id == world.org_id)):
        out[world.key_by_id.get(chunk.document_id, "?")].append(chunk)
    return out


def score_case(
    case: dict[str, Any],
    got: list[RetrievedChunk],
    by_doc: dict[str, list[Chunk]],
    world: KnowledgeWorld,
    org_ids: dict[uuid.UUID, uuid.UUID],
) -> dict[str, Any]:
    # Weak passages are reported, never scored as evidence: they cannot satisfy a case and
    # they do not count against an abstention.
    weak = [item for item in got if getattr(item, "support", "supported") == "weak"]
    got = [item for item in got if getattr(item, "support", "supported") == "supported"]
    support = [_norm(item) for item in case["support"]]
    relevant_ids: set[str] = set()
    for key in case["docs"]:
        for chunk in by_doc.get(key, []):
            text = _norm(chunk.content)
            if any(item in text for item in support):
                relevant_ids.add(str(chunk.id))
    retrieved = [str(item.chunk_id) for item in got]
    retrieved_docs = [world.key_by_id.get(item.document_id, "?") for item in got]
    joined = " ".join(_norm(item.content) for item in got)
    result: dict[str, Any] = {
        "id": case["id"],
        "split": case["split"],
        "kind": case["kind"],
        "returned": len(got),
        "context_chars": sum(len(item.content) for item in got),
        "retrieved_docs": retrieved_docs,
        "cross_tenant_violations": sum(
            1 for item in [*got, *weak] if item.document_id not in set(world.key_by_id)
        ),
        "forbidden_hits": [f for f in case["forbid"] if _norm(f) in joined],
        "weak_returned": len(weak),
        "weak_docs": [world.key_by_id.get(item.document_id, "?") for item in weak],
        "weak_recovers_support": bool(case["support"])
        and all(
            any(
                _norm(s) in _norm(item.content)
                and world.key_by_id.get(item.document_id) in case["docs"]
                for item in [*got, *weak]
            )
            for s in case["support"]
        ),
        "weak_leaks_forbidden": [
            f for f in case["forbid"] if _norm(f) in " ".join(_norm(i.content) for i in weak)
        ],
    }
    if case["answerable"] and case["support"]:
        covered = [
            any(
                _norm(s) in _norm(item.content)
                and world.key_by_id.get(item.document_id) in case["docs"]
                for item in got
            )
            for s in case["support"]
        ]
        top1_ok = None
        if case.get("top1_docs"):
            top1_ok = bool(retrieved_docs) and retrieved_docs[0] in case["top1_docs"]
        result.update(
            label_satisfiable=bool(relevant_ids),
            hit_at_5=bool(set(retrieved) & relevant_ids),
            doc_recall_at_5=len(set(retrieved_docs) & set(case["docs"])) / len(set(case["docs"])),
            precision=(len(set(retrieved) & relevant_ids) / len(got)) if got else 0.0,
            mrr=reciprocal_rank(retrieved, relevant_ids),
            ndcg_at_5=ndcg_at_k(retrieved, relevant_ids, K),
            coverage=sum(covered) / len(covered),
            top1_correct=top1_ok,
        )
        passages = [(str(item.chunk_id), item.content) for item in got]
        answer = ". ".join(case["support"]) + "."
        _, cited = attribute_answer(case["question"], answer, passages)
        cited_relevant = [c for c in cited if c in relevant_ids]
        cited_docs_ok = [
            c
            for c in cited
            if any(
                str(item.chunk_id) == c and world.key_by_id.get(item.document_id) in case["docs"]
                for item in got
            )
        ]
        result["citation_precision"] = (len(cited_docs_ok) / len(cited)) if cited else None
        result["citation_covers_support"] = bool(cited_relevant) if case["support"] else None
    else:
        result["abstained"] = not got
    result["passed"] = _passed(case, result)
    return result


def _passed(case: dict[str, Any], result: dict[str, Any]) -> bool:
    if result["forbidden_hits"] or result["weak_leaks_forbidden"]:
        return False
    if result["cross_tenant_violations"]:
        return False
    if case["kind"] in {"archived", "cross_tenant"}:
        return True
    if not case["answerable"]:
        return bool(result["abstained"])
    ok = bool(result["hit_at_5"]) and result["coverage"] >= 1.0
    if case.get("top1_docs"):
        ok = ok and bool(result["top1_correct"])
    return ok


def run_variant(
    name: str, db: Session, world: KnowledgeWorld, cases: list[dict[str, Any]]
) -> dict[str, Any]:
    fetch = retriever(name, db, world)
    by_doc = _chunks_by_doc(db, world)
    results: list[dict[str, Any]] = []
    latencies: list[float] = []
    for case in cases:
        started = time.perf_counter()
        try:
            got = fetch(world.org_id, case["question"])
            error = None
        except Exception as exc:  # recorded, never hidden
            got, error = [], f"{type(exc).__name__}: {exc}"
        latencies.append((time.perf_counter() - started) * 1000)
        item = score_case(case, got, by_doc, world, {})
        item["latency_ms"] = round(latencies[-1], 2)
        if error:
            item["error"] = error
        results.append(item)
    return {"variant": name, "results": results, "summary": summarize(results, latencies)}


def _avg(values: list[float]) -> float | None:
    return round(mean(values), 4) if values else None


def _frac(rows: list[dict[str, Any]], kind: str, key: str) -> str:
    kinds = [r for r in rows if r["kind"] == kind]
    if key == "supported":
        hits = sum(1 for r in kinds if r["coverage"] >= 1.0 and r["hit_at_5"])
    else:
        hits = sum(1 for r in kinds if r.get(key))
    return f"{hits}/{len(kinds)}"


def summarize(results: list[dict[str, Any]], latencies: list[float]) -> dict[str, Any]:
    answerable = [r for r in results if "hit_at_5" in r]
    unanswerable = [r for r in results if "abstained" in r]
    strict = [r for r in unanswerable if r["kind"] == "unanswerable"]
    cited = [r["citation_precision"] for r in answerable if r.get("citation_precision") is not None]
    top1 = [r["top1_correct"] for r in answerable if r.get("top1_correct") is not None]
    ordered = sorted(latencies)
    candidate = sum(1 for r in answerable if r.get("weak_recovers_support"))
    supported = sum(1 for r in answerable if r["coverage"] >= 1.0 and r["hit_at_5"])
    return {
        "cases": len(results),
        "passed": sum(1 for r in results if r["passed"]),
        "answerable_cases": len(answerable),
        "hit_at_5": _avg([float(r["hit_at_5"]) for r in answerable]),
        "doc_recall_at_5": _avg([r["doc_recall_at_5"] for r in answerable]),
        "precision_of_returned": _avg([r["precision"] for r in answerable]),
        "mrr": _avg([r["mrr"] for r in answerable]),
        "ndcg_at_5": _avg([r["ndcg_at_5"] for r in answerable]),
        "evidence_coverage": _avg([r["coverage"] for r in answerable]),
        "top1_document_accuracy": _avg([float(v) for v in top1]),
        "citation_precision": _avg(cited),
        "unsupported_abstention": _avg([float(r["abstained"]) for r in strict]),
        "unsupported_cases": len(strict),
        "forbidden_evidence_cases": sum(1 for r in results if r["forbidden_hits"]),
        "weak_on_unanswerable": sum(1 for r in unanswerable if r.get("weak_returned")),
        # Three separate questions (Phase 3.2c). Candidate retrieval: was the right passage
        # returned at all, supported or weak. Evidence sufficiency: was it labelled supported,
        # and did any unanswerable question get supported text (a false support).
        # Grounded-answer correctness is the strict "passed" count.
        "candidate_recall": f"{candidate}/{len(answerable)}",
        "supported_recall": f"{supported}/{len(answerable)}",
        "false_support": f"{sum(1 for r in strict if not r['abstained'])}/{len(strict)}",
        "paraphrase_candidate_recall": _frac(answerable, "paraphrase", "weak_recovers_support"),
        "paraphrase_supported": _frac(answerable, "paraphrase", "supported"),
        "weak_on_answerable_recovering_support": sum(
            1 for r in answerable if not r["passed"] and r.get("weak_recovers_support")
        ),
        "cross_tenant_violations": sum(r["cross_tenant_violations"] for r in results),
        "latency_ms_p50": round(median(ordered), 2) if ordered else None,
        "latency_ms_p95": round(ordered[int(0.95 * (len(ordered) - 1))], 2) if ordered else None,
        "mean_context_chars": _avg([float(r["context_chars"]) for r in results]),
        "unsatisfiable_labels": [r["id"] for r in answerable if not r["label_satisfiable"]],
    }


def by_kind(results: list[dict[str, Any]]) -> dict[str, str]:
    grouped: dict[str, list[bool]] = defaultdict(list)
    for item in results:
        grouped[item["kind"]].append(item["passed"])
    return {kind: f"{sum(values)}/{len(values)}" for kind, values in sorted(grouped.items())}


def cross_tenant_probe(db: Session, world: KnowledgeWorld) -> dict[str, Any]:
    """Issue every question as the other organization. Northgate text must never appear."""

    embedder = make_embedder()
    northgate_ids = set(world.key_by_id)
    leaked = 0
    probes = 0
    for case in load_cases():
        probes += 1
        got = search_chunks_multi(
            db, world.rival_org_id, case["question"], embedder, limit=K, include_weak=True
        )
        leaked += sum(1 for item in got if item.document_id in northgate_ids)
    return {"probes": probes, "northgate_documents_returned_to_rival": leaked}


def corpus_stats(db: Session, world: KnowledgeWorld) -> dict[str, Any]:
    rows = db.execute(
        select(
            Document.title, Document.status, Document.archived_at, Document.version_number
        ).where(Document.organization_id == world.org_id)
    ).all()
    lengths = [
        len(c.content)
        for c in db.scalars(select(Chunk).where(Chunk.organization_id == world.org_id))
    ]
    return {
        "documents": len(rows),
        "archived": sum(1 for r in rows if r[2] is not None),
        "chunks": len(lengths),
        "chunk_chars_min": min(lengths),
        "chunk_chars_max": max(lengths),
        "chunk_chars_mean": round(mean([float(v) for v in lengths]), 1),
    }


def run_all(client: TestClient, db: Session, variants: list[str] | None = None) -> dict[str, Any]:
    if os.environ.get("ATLAS_KB_EXP_COVERAGE"):  # experiment hook for threshold sweeps
        from app.domains.knowledge import retrieval

        retrieval.SUPPORT_MIN_COVERAGE = float(os.environ["ATLAS_KB_EXP_COVERAGE"])
    world = seed_knowledge_world(client, db)
    cases = load_cases()
    out: dict[str, Any] = {
        "embedding": (
            "local ollama embedding model"
            if os.environ.get("ATLAS_KB_EVAL_EMBEDDER") == "ollama"
            else "deterministic hash embedder (lexical/infrastructure only; not semantic)"
        ),
        "corpus": corpus_stats(db, world),
        "variants": {},
        "cross_tenant_probe": cross_tenant_probe(db, world),
    }
    for name in variants or VARIANTS:
        report = run_variant(name, db, world, cases)
        parts = {}
        for split in ("dev", "frozen", "heldout"):
            subset = [r for r in report["results"] if r["split"] == split]
            parts[split] = {
                "passed": f"{sum(r['passed'] for r in subset)}/{len(subset)}",
                "by_kind": by_kind(subset),
            }
        report["by_split"] = parts
        out["variants"][name] = report
    return out


# --- mixed CRM + knowledge conversations --------------------------------------------

MIXED_CASES = DATA / "knowledge_mixed_cases.json"
_CLARIFY = __import__("re").compile(r"which|more than one|choose|did you mean|clarif|specify", 2)


class SpyChat:
    """Plain-completion deterministic provider that counts every call."""

    def __init__(self) -> None:
        self.calls = 0

    def ensure_configured(self) -> None:
        return None

    def complete(self, system: str, user: str) -> str:
        self.calls += 1
        return "MODEL_ANSWER: provider-generated text"

    def stream(self, system: str, user: str) -> Any:
        self.calls += 1
        yield "MODEL_ANSWER: provider-generated text"


def seed_crm(db: Session, world: KnowledgeWorld) -> dict[str, uuid.UUID]:
    """Fictional accounts around the policy library. Rival has a same-named company."""

    from datetime import UTC, datetime, timedelta

    from app.domains.automation.models import WorkflowTask
    from app.domains.crm.models import (
        Company,
        Contact,
        Inquiry,
        Lead,
        LeadStatus,
        Opportunity,
    )

    ids: dict[str, uuid.UUID] = {}
    now = datetime.now(UTC)

    def add(row: Any, key: str) -> Any:
        db.add(row)
        db.flush()
        ids[key] = row.id
        return row

    def account(
        name: str, contact: tuple[str, str | None], lead: tuple[str, LeadStatus, bool]
    ) -> Any:
        company = add(Company(organization_id=world.org_id, name=name), name)
        person = add(
            Contact(
                organization_id=world.org_id,
                company_id=company.id,
                full_name=contact[0],
                email=contact[1],
            ),
            contact[0],
        )
        row = add(
            Lead(
                organization_id=world.org_id,
                company_id=company.id,
                contact_id=person.id,
                owner_user_id=world.user_id if lead[2] else None,
                title=lead[0],
                status=lead[1],
            ),
            lead[0],
        )
        return company, row

    def opportunity(company: Any, title: str, value: float, currency: str, stage: str) -> None:
        add(
            Opportunity(
                organization_id=world.org_id,
                company_id=company.id,
                owner_user_id=world.user_id,
                title=title,
                value=value,
                currency=currency,
                stage=stage,
                updated_at=now - timedelta(days=3),
            ),
            title,
        )

    def inquiry(company: Any, lead: Any, subject: str, body: str) -> None:
        add(
            Inquiry(
                organization_id=world.org_id,
                company_id=company.id,
                lead_id=lead.id,
                subject=subject,
                body=body,
            ),
            subject,
        )

    aldwych, aldwych_lead = account(
        "Aldwych Foods",
        ("Priya Nair", "priya.nair@aldwych.example"),
        ("Aldwych cold storage rollout", LeadStatus.qualified, True),
    )
    opportunity(aldwych, "Aldwych cold chain program", 90000, "USD", "negotiation")
    opportunity(aldwych, "Aldwych frozen overflow", 25000, "USD", "proposal")
    inquiry(
        aldwych,
        aldwych_lead,
        "Frozen and chilled storage for 300 pallets",
        "Need frozen storage at minus 18 and chilled storage at 4 degrees for 300 pallets.",
    )
    add(
        WorkflowTask(
            organization_id=world.org_id,
            lead_id=aldwych_lead.id,
            title="Send Aldwych onboarding pack",
            due_at=now + timedelta(days=2),
            status="open",
            source="manual",
        ),
        "Send Aldwych onboarding pack",
    )
    bright, bright_lead = account(
        "Brightwater Textiles",
        ("Tomas Wirth", None),
        ("Brightwater ambient hub", LeadStatus.new, False),
    )
    opportunity(bright, "Brightwater ambient hub", 60000, "EUR", "proposal")
    inquiry(
        bright,
        bright_lead,
        "Ambient pallet storage in euros",
        "We want ambient storage for 200 pallets and would like to be invoiced in euros.",
    )
    corvin, corvin_lead = account(
        "Corvin Pharma",
        ("Ines Corvin", "ines@corvin.example"),
        ("Corvin bonded pilot", LeadStatus.qualified, True),
    )
    opportunity(corvin, "Corvin bonded pilot", 40000, "USD", "qualified")
    inquiry(
        corvin,
        corvin_lead,
        "Bonded storage with customs clearance",
        "We need bonded storage and customs clearance for pharmaceutical imports.",
    )
    dunmore, dunmore_lead = account(
        "Dunmore Electronics",
        ("Sam Dunmore", "sam@dunmore.example"),
        ("Dunmore secure storage", LeadStatus.contacted, True),
    )
    opportunity(dunmore, "Dunmore cage program", 150000, "GBP", "negotiation")
    inquiry(
        dunmore,
        dunmore_lead,
        "High value electronics cage",
        "We need locked high-value storage with CCTV for electronics.",
    )
    rival_company = add(
        Company(organization_id=world.rival_org_id, name="Aldwych Foods"), "rival-aldwych"
    )
    add(
        Opportunity(
            organization_id=world.rival_org_id,
            company_id=rival_company.id,
            owner_user_id=world.rival_user_id,
            title="Rival Aldwych deal",
            value=777000,
            currency="USD",
            stage="proposal",
        ),
        "Rival Aldwych deal",
    )
    db.commit()
    return ids


def _norm_text(text: str) -> str:
    return " ".join(text.lower().split())


def _mixed_check(expect: dict[str, Any], observed: dict[str, Any]) -> list[str]:
    failures: list[str] = []
    if observed["http_status"] != 200:
        failures.append(f"http {observed['http_status']}")
        return failures
    answer = _norm_text(observed["answer"])
    crm = {item.casefold() for item in observed["crm"]}
    docs = {item.casefold() for item in observed["docs"]}
    for item in expect.get("cites_crm", []):
        if item.casefold() not in crm:
            failures.append(f"missing CRM citation {item!r}")
    if expect.get("cites_crm_any") and not any(
        i.casefold() in crm for i in expect["cites_crm_any"]
    ):
        failures.append(f"none of {expect['cites_crm_any']} cited from the CRM")
    for item in expect.get("not_cites_crm", []):
        if item.casefold() in crm:
            failures.append(f"cited out-of-scope CRM record {item!r}")
    for item in expect.get("cites_docs", []):
        if item.casefold() not in docs:
            failures.append(f"missing document citation {item!r}")
    if expect.get("cites_docs_any") and not any(
        i.casefold() in docs for i in expect["cites_docs_any"]
    ):
        failures.append(f"none of {expect['cites_docs_any']} cited from the library")
    for item in expect.get("answer_has", []):
        if _norm_text(item) not in answer:
            failures.append(f"answer lacks {item!r}")
    if expect.get("answer_has_any") and not any(
        _norm_text(i) in answer for i in expect["answer_has_any"]
    ):
        failures.append(f"answer has none of {expect['answer_has_any']}")
    for item in expect.get("answer_lacks", []):
        if _norm_text(item) in answer:
            failures.append(f"answer must not contain {item!r}")
    if expect.get("clarifies") and not _CLARIFY.search(observed["answer"]):
        failures.append("expected a clarification question")
    if "max_model_calls" in expect and observed["model_calls"] > expect["max_model_calls"]:
        failures.append(f"{observed['model_calls']} provider calls")
    return failures


def run_mixed_case(
    client: TestClient,
    db: Session,
    world: KnowledgeWorld,
    ids: dict[str, uuid.UUID],
    case: dict[str, Any],
) -> dict[str, Any]:
    from datetime import UTC, datetime

    from app.core.database import SessionLocal  # noqa: F401
    from app.domains.assistant.models import AssistantExecution, AssistantExecutionStep
    from app.domains.crm.models import Company
    from app.integrations.language import get_chat_client

    chat = SpyChat()
    client.app.dependency_overrides[get_chat_client] = lambda: chat
    created = client.post(
        f"/api/v1/organizations/{world.org}/conversations", json={}, headers=world.headers
    )
    conversation = created.json()["id"]
    turns: list[dict[str, Any]] = []
    archived: list[str] = []
    for turn in case["turns"]:
        if turn.get("op") == "archive_company":
            row = db.scalar(
                select(Company).where(
                    Company.name == turn["name"], Company.organization_id == world.org_id
                )
            )
            assert row is not None
            row.archived_at = datetime.now(UTC)
            db.commit()
            archived.append(turn["name"])
            continue
        body: dict[str, Any] = {"content": turn["say"]}
        if "context" in turn:
            body["context"] = [
                {"type": c["type"], "id": str(ids[c["ref"]])} for c in turn["context"]
            ]
        before = chat.calls
        response = client.post(
            f"/api/v1/organizations/{world.org}/conversations/{conversation}/messages",
            json=body,
            headers=world.headers,
        )
        observed: dict[str, Any] = {"say": turn["say"], "http_status": response.status_code}
        if response.status_code == 200:
            message = response.json()["message"]
            db.expire_all()
            executions = db.scalars(
                select(AssistantExecution.selected_tools).where(
                    AssistantExecution.assistant_message_id == uuid.UUID(message["id"])
                )
            ).all()
            steps = db.execute(
                select(
                    AssistantExecutionStep.tool_name,
                    AssistantExecutionStep.arguments,
                    AssistantExecutionStep.status,
                )
                .join(
                    AssistantExecution,
                    AssistantExecution.id == AssistantExecutionStep.execution_id,
                )
                .where(AssistantExecution.assistant_message_id == uuid.UUID(message["id"]))
                .order_by(AssistantExecutionStep.sequence)
            ).all()
            observed["steps"] = [
                {"tool": t, "args": a, "status": st}
                for t, a, st in steps
                if t == "search_knowledge"
            ]
            observed.update(
                answer=message["content"],
                crm=[s["title"] for s in message["sources"] if s["kind"] == "crm"],
                docs=[s["title"] for s in message["sources"] if s["kind"] == "document"],
                tools=[tool for row in executions for tool in (row or [])],
            )
        else:
            observed.update(answer="", crm=[], docs=[], tools=[])
        observed["model_calls"] = chat.calls - before
        observed["failed_checks"] = _mixed_check(turn["expect"], observed)
        turns.append(observed)
    for name in archived:
        row = db.scalar(
            select(Company).where(Company.name == name, Company.organization_id == world.org_id)
        )
        assert row is not None
        row.archived_at = None
    db.commit()
    failed = [f for t in turns for f in t["failed_checks"]]
    return {
        "id": case["id"],
        "split": case["split"],
        "kind": case["kind"],
        "passed": not failed,
        "failed_checks": failed,
        "turns": turns,
    }


# Misses of the current retriever, pinned to the exact checks each case fails per turn. The cases
# and their expected answers are unchanged and still run. See docs/assistant-rag-architecture.md.
_TIED_OUT = (
    "The service catalogue passage naming Brackley ties on full-text rank with a passage from a "
    "later-uploaded contract, and the tie order puts the contract first."
)
KNOWN_MIXED_MISSES: dict[str, dict[str, Any]] = {
    "M03": {"failed_checks": ["answer lacks 'Brackley'"], "reason": _TIED_OUT},
    "M19": {"failed_checks": ["answer lacks 'Brackley'"], "reason": _TIED_OUT},
    "M09": {
        "failed_checks": [
            "missing document citation 'master-services-terms'",
            "answer has none of ['24 months', '90 days']",
        ],
        "reason": "Documented miss that predates the tie order; the contract terms are not cited.",
    },
    "M16": {
        "failed_checks": ["answer has none of ['USD 15.50', 'costs']"],
        "reason": "Documented miss that predates the tie order; the price is not in the answer.",
    },
}


def known_miss_problems(results: list[dict[str, Any]]) -> list[str]:
    """Anything that differs from the recorded misses: new, changed, passing or not run."""

    problems = []
    for item in results:
        checks = [check for turn in item["turns"] for check in turn["failed_checks"]]
        known = KNOWN_MIXED_MISSES.get(item["id"])
        if known is None:
            if not item["passed"]:
                problems.append(f"{item['id']}: new miss {checks}")
        elif item["passed"]:
            problems.append(
                f"{item['id']}: unexpected pass, review and remove it from the known misses"
            )
        elif checks != known["failed_checks"]:
            problems.append(f"{item['id']}: failed checks changed to {checks}")
    ran = {item["id"] for item in results}
    problems += [f"{key}: known miss did not run" for key in KNOWN_MIXED_MISSES if key not in ran]
    return problems


def run_mixed(client: TestClient, db: Session) -> dict[str, Any]:
    world = seed_knowledge_world(client, db)
    ids = seed_crm(db, world)
    cases = json.loads(MIXED_CASES.read_text(encoding="utf-8"))["cases"]
    results = [run_mixed_case(client, db, world, ids, case) for case in cases]
    by_split: dict[str, list[bool]] = defaultdict(list)
    for item in results:
        by_split[item["split"]].append(item["passed"])
    return {
        "embedding": "deterministic hash embedder; provider is a call-counting stub",
        "summary": {
            "total": len(results),
            "passed": sum(1 for r in results if r["passed"]),
            "by_split": {k: f"{sum(v)}/{len(v)}" for k, v in sorted(by_split.items())},
        },
        "known_misses": [
            {"id": item["id"], **KNOWN_MIXED_MISSES[item["id"]]}
            for item in results
            if not item["passed"] and item["id"] in KNOWN_MIXED_MISSES
        ],
        "results": results,
    }
