"""Run the Phase 2B retrieval-only Ollama embedding baseline.

This runner intentionally evaluates only the development and validation fixture
questions. It uses the real OpenAI-compatible embedding client against a private
Ollama service and performs ranking locally; it never calls a chat provider.
"""

from __future__ import annotations

import json
import math
import time
from datetime import UTC, datetime
from pathlib import Path

from app.core.config import Settings
from app.domains.evaluation.phase2a.fixtures import build_fixture_workspace
from app.domains.evaluation.phase2a.models import Evidence
from app.domains.knowledge.retrieval import decompose_query
from app.integrations.language import OpenAICompatibleEmbeddingClient


def _cosine(left: list[float], right: list[float]) -> float:
    numerator = sum(a * b for a, b in zip(left, right, strict=True))
    left_norm = math.sqrt(sum(value * value for value in left))
    right_norm = math.sqrt(sum(value * value for value in right))
    return numerator / (left_norm * right_norm) if left_norm and right_norm else 0.0


def _rank_ids(
    evidence: list[Evidence],
    evidence_vectors: list[list[float]],
    query_vector: list[float],
) -> list[str]:
    ranked = sorted(
        zip(evidence, evidence_vectors, strict=True),
        key=lambda pair: _cosine(query_vector, pair[1]),
        reverse=True,
    )
    return [item.evidence_id for item, _ in ranked]


def _ndcg_at_5(ranked_ids: list[str], expected_ids: set[str]) -> float:
    dcg = sum(
        1 / math.log2(index + 2)
        for index, evidence_id in enumerate(ranked_ids[:5])
        if evidence_id in expected_ids
    )
    ideal = sum(1 / math.log2(index + 2) for index in range(min(5, len(expected_ids))))
    return dcg / ideal if ideal else 0.0


def main() -> None:
    workspace = build_fixture_workspace()
    evidence = [item for item in workspace.evidence if item.tenant_id == "lumenfield"]
    cases = [
        case
        for case in workspace.cases
        if case.split in {"development", "validation"} and case.evidence_ids
    ]
    settings = Settings(
        environment="test",
        secret_key="phase2b-local-baseline-0123456789012345",
        database_url="postgresql+psycopg://atlas:atlas@atlas-staging-postgres-1:5432/unused",
        embedding_provider="ollama",
        embedding_base_url="http://atlas-staging-ollama-1:11434/v1",
        embedding_model="nomic-embed-text:v1.5",
        embedding_dimensions=768,
    )
    client = OpenAICompatibleEmbeddingClient(settings)
    started = time.perf_counter()
    vectors = client.embed(
        [item.text for item in evidence] + [case.request for case in cases]
    )
    latency_ms = (time.perf_counter() - started) * 1000
    evidence_vectors = vectors[: len(evidence)]
    query_vectors = vectors[len(evidence) :]
    evidence_by_id = {item.evidence_id: item for item in evidence}
    fragments = [
        fragment for case in cases for fragment in decompose_query(case.request)
    ]
    fragment_vectors = client.embed(list(dict.fromkeys(fragments)))
    vector_by_fragment = dict(
        zip(dict.fromkeys(fragments), fragment_vectors, strict=True)
    )
    case_results: list[dict[str, object]] = []
    for case, query_vector in zip(cases, query_vectors, strict=True):
        ranked_ids = _rank_ids(evidence, evidence_vectors, query_vector)[:5]
        fused_scores: dict[str, float] = {}
        for fragment in decompose_query(case.request):
            for rank, evidence_id in enumerate(
                _rank_ids(evidence, evidence_vectors, vector_by_fragment[fragment]),
                start=1,
            ):
                fused_scores[evidence_id] = fused_scores.get(evidence_id, 0.0) + 1 / (
                    60 + rank
                )
        fused_ids = [
            item[0]
            for item in sorted(
                fused_scores.items(), key=lambda item: item[1], reverse=True
            )[:5]
        ]
        expected = set(case.evidence_ids)
        found = expected.intersection(ranked_ids)
        first = next(
            (
                index
                for index, item in enumerate(ranked_ids, start=1)
                if item in expected
            ),
            None,
        )
        fused_found = expected.intersection(fused_ids)
        fused_first = next(
            (
                index
                for index, item in enumerate(fused_ids, start=1)
                if item in expected
            ),
            None,
        )
        case_results.append(
            {
                "case_id": case.case_id,
                "split": case.split,
                "category": case.category,
                "expected_evidence": sorted(expected),
                "retrieved_evidence": ranked_ids,
                "recall_at_5": len(found) / len(expected),
                "mrr": 1 / first if first is not None else 0.0,
                "ndcg_at_5": _ndcg_at_5(ranked_ids, expected),
                "evidence_coverage": len(found) / len(expected),
                "decomposed_retrieved_evidence": fused_ids,
                "decomposed_recall_at_5": len(fused_found) / len(expected),
                "decomposed_mrr": 1 / fused_first if fused_first is not None else 0.0,
                "decomposed_ndcg_at_5": _ndcg_at_5(fused_ids, expected),
                "decomposed_evidence_coverage": len(fused_found) / len(expected),
            }
        )
    aggregates: dict[str, dict[str, float | int]] = {}
    for split in ("development", "validation"):
        rows = [row for row in case_results if row["split"] == split]
        aggregates[split] = {
            "cases": len(rows),
            "recall_at_5": sum(float(row["recall_at_5"]) for row in rows) / len(rows),
            "mrr": sum(float(row["mrr"]) for row in rows) / len(rows),
            "ndcg_at_5": sum(float(row["ndcg_at_5"]) for row in rows) / len(rows),
            "evidence_coverage": sum(float(row["evidence_coverage"]) for row in rows)
            / len(rows),
            "decomposed_recall_at_5": sum(
                float(row["decomposed_recall_at_5"]) for row in rows
            )
            / len(rows),
            "decomposed_mrr": sum(float(row["decomposed_mrr"]) for row in rows)
            / len(rows),
            "decomposed_ndcg_at_5": sum(
                float(row["decomposed_ndcg_at_5"]) for row in rows
            )
            / len(rows),
            "decomposed_evidence_coverage": sum(
                float(row["decomposed_evidence_coverage"]) for row in rows
            )
            / len(rows),
        }
    report = {
        "runner": "phase2b_connected_ollama_embedding",
        "generated_at": datetime.now(UTC).isoformat(),
        "seed": workspace.seed,
        "corpus_version": workspace.corpus_version,
        "provider": {
            "provider": settings.embedding_provider,
            "model": settings.embedding_model,
            "dimensions": settings.embedding_dimensions,
            "endpoint_scope": "private Docker network",
            "chat_calls": 0,
            "paid_provider_calls": 0,
            "public_inference": "disabled",
        },
        "cases": len(case_results),
        "latency_ms": {"batch": latency_ms},
        "aggregates": aggregates,
        "case_results": case_results,
        "evidence_catalog": [
            evidence_by_id[item.evidence_id].title for item in evidence
        ],
    }
    output = Path("evaluation/phase2b/results/ollama-embedding-baseline.json")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "output": str(output),
                "cases": len(case_results),
                "latency_ms": latency_ms,
            }
        )
    )


if __name__ == "__main__":
    main()
