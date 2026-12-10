"""Controlled oracle experiments A–E for intelligence diagnosis.

Diagnostic only. Does not change production grounding defaults.
Uses the review held-out workspace + Ollama embeddings. Groq is used only for
small oracle generation subsets (A/C) when --with-provider is passed.
"""

from __future__ import annotations

import argparse
import json
import uuid
from typing import Any

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.domains.assistant.grounding import (
    build_evidence_pack,
    ground_response,
)
from app.domains.assistant.rewrite import rewrite_question
from app.domains.assistant.tools import ToolContext, execute_tool
from app.domains.evaluation.fact_match import statement_covers
from app.domains.evaluation.intelligence_heldout import (
    build_intelligence_heldout_workspace,
    cases_for_split,
)
from app.domains.evaluation.intelligence_heldout.corpus import SECONDARY_TENANT
from app.domains.evaluation.phase2a.models import EvalCase
from app.domains.evaluation.rag_metrics import recall_at_k, reciprocal_rank
from app.domains.knowledge.retrieval import PRODUCTION_PIPELINE, search_chunks
from app.integrations.language import get_chat_client, get_embedding_client
from app.scripts.review_client import _REPO_ROOT, load_review_env

OUT_DIR = _REPO_ROOT / "var" / "review" / "eval-intelligence-diagnosis" / "oracle"
WORKSPACE_PATH = _REPO_ROOT / "var" / "review" / "eval-intelligence-heldout" / "workspace.json"
PASS4_JSONL = _REPO_ROOT / "var" / "review" / "eval-intelligence-heldout" / "results-pass4.jsonl"


def _db() -> Session:
    load_review_env()
    url = __import__("os").environ["ATLAS_DATABASE_URL"]
    return Session(create_engine(url, pool_pre_ping=True))


def _workspace_meta() -> dict[str, Any]:
    payload = json.loads(WORKSPACE_PATH.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("Expected an evaluation workspace object")
    return payload


def _case_pool(*, include_failed: bool) -> list[EvalCase]:
    cases = list(cases_for_split("development"))
    if include_failed and PASS4_JSONL.is_file():
        failed_ids: set[str] = set()
        held = {case.case_id: case for case in cases_for_split("heldout")}
        for line in PASS4_JSONL.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            scores = row.get("scores") or {}
            if row.get("status") != "ok":
                failed_ids.add(str(row["case_id"]))
                continue
            if (
                scores.get("factual_accuracy") is not None
                and float(scores["factual_accuracy"]) < 1.0
            ):
                failed_ids.add(str(row["case_id"]))
            if (
                scores.get("tool_selection_accuracy") is not None
                and float(scores["tool_selection_accuracy"]) < 1.0
            ):
                failed_ids.add(str(row["case_id"]))
        # Cap failed regression slice to keep experiments focused.
        for case_id in sorted(failed_ids)[:40]:
            if case_id in held:
                cases.append(held[case_id])
    return cases


def _org_for(case: EvalCase, meta: dict[str, Any]) -> tuple[uuid.UUID, dict[str, str]]:
    if case.tenant_id == SECONDARY_TENANT:
        return uuid.UUID(meta["secondary"]["organization_id"]), meta["secondary"]["documents"]
    return uuid.UUID(meta["primary"]["organization_id"]), meta["primary"]["documents"]


def _title_to_evidence(doc_title: str, doc_map: dict[str, str]) -> str | None:
    # Provisioned titles are evidence ids.
    if doc_title in doc_map:
        return doc_title
    inverse = {value: key for key, value in doc_map.items()}
    if doc_title in inverse:
        return inverse[doc_title]
    for evidence_id in doc_map:
        if evidence_id in doc_title or doc_title in evidence_id:
            return evidence_id
    return None


def experiment_e(db: Session, cases: list[EvalCase], meta: dict[str, Any]) -> dict[str, Any]:
    embedder = get_embedding_client()
    pipelines = ("lexical", "dense", "hybrid", "answerable")
    per_pipeline: dict[str, list[dict[str, Any]]] = {name: [] for name in pipelines}
    knowledge_cases = [
        case
        for case in cases
        if case.evidence_ids
        and case.answerable
        and case.category
        in {
            "single_document_knowledge",
            "multi_document_reasoning",
            "conversational_followups",
            "missing_conflicting_information",
        }
    ]
    for case in knowledge_cases:
        org_id, doc_map = _org_for(case, meta)
        query = case.request.removeprefix("[dev mirror] ").strip()
        if case.conversation:
            # Standalone rewrite for fair retrieval compare on follow-ups.
            history = list(case.conversation)
            query = rewrite_question(query, history, []) or query
        relevant = set(case.evidence_ids)
        for pipeline in pipelines:
            hits = search_chunks(
                db,
                org_id,
                query,
                embedder,
                limit=5,
                pipeline=pipeline,  # type: ignore[arg-type]
            )
            ranked: list[str] = []
            passages: list[dict[str, Any]] = []
            for hit in hits:
                evidence_id = _title_to_evidence(hit.document_title, doc_map)
                if evidence_id and evidence_id not in ranked:
                    ranked.append(evidence_id)
                passages.append(
                    {
                        "title": hit.document_title,
                        "evidence_id": evidence_id,
                        "score": hit.score,
                        "excerpt": hit.content[:180],
                        "relevant": evidence_id in relevant if evidence_id else False,
                    }
                )
            recall1 = recall_at_k(ranked, relevant, 1)
            recall3 = recall_at_k(ranked, relevant, 3)
            recall5 = recall_at_k(ranked, relevant, 5)
            mrr = reciprocal_rank(ranked, relevant)
            # Passage relevance: any retrieved chunk text covering an expected fact.
            fact_hits = 0
            for fact in case.expected_facts:
                if any(statement_covers(fact, hit.content) for hit in hits):
                    fact_hits += 1
            passage_relevance = (
                fact_hits / len(case.expected_facts) if case.expected_facts else None
            )
            per_pipeline[pipeline].append(
                {
                    "case_id": case.case_id,
                    "query": query,
                    "ranked": ranked,
                    "relevant": sorted(relevant),
                    "recall@1": recall1,
                    "recall@3": recall3,
                    "recall@5": recall5,
                    "mrr": mrr,
                    "passage_fact_coverage": passage_relevance,
                    "passages": passages,
                }
            )

    def _mean(rows: list[dict[str, Any]], key: str) -> float | None:
        values = [float(row[key]) for row in rows if row.get(key) is not None]
        return sum(values) / len(values) if values else None

    summary = {
        "case_count": len(knowledge_cases),
        "production_pipeline": PRODUCTION_PIPELINE,
        "pipelines": {
            name: {
                "n": len(rows),
                "recall@1": _mean(rows, "recall@1"),
                "recall@3": _mean(rows, "recall@3"),
                "recall@5": _mean(rows, "recall@5"),
                "mrr": _mean(rows, "mrr"),
                "passage_fact_coverage": _mean(rows, "passage_fact_coverage"),
            }
            for name, rows in per_pipeline.items()
        },
        "rows": per_pipeline,
    }
    return summary


def experiment_b(db: Session, cases: list[EvalCase], meta: dict[str, Any]) -> dict[str, Any]:
    embedder = get_embedding_client()
    # Use a stable user id from memberships via first document org member is not needed;
    # tools only require organization_id + role for reads.
    from app.domains.identity.models import Membership, MembershipRole

    rows_out: list[dict[str, Any]] = []
    tool_cases = [case for case in cases if case.expected_tools]
    for case in tool_cases:
        org_id, _ = _org_for(case, meta)
        membership = db.scalar(
            select(Membership).where(Membership.organization_id == org_id).limit(1)
        )
        if membership is None:
            rows_out.append({"case_id": case.case_id, "error": "no_membership"})
            continue
        role = membership.role
        if not isinstance(role, MembershipRole):
            role = MembershipRole(str(role))
        ctx = ToolContext(
            db=db,
            organization_id=org_id,
            user_id=membership.user_id,
            role=role,
            embedder=embedder,
        )
        tool_results: list[dict[str, Any]] = []
        all_ok = True
        for tool_name in case.expected_tools:
            args: dict[str, Any] = {}
            if case.expected_entities:
                args["query"] = case.expected_entities[0]
            if tool_name == "search_knowledge":
                args = {"query": case.request.removeprefix("[dev mirror] ").strip()}
            if tool_name in {"propose_appointment", "propose_task", "draft_customer_message"}:
                # Skip mutation proposals in oracle B record check.
                tool_results.append({"tool": tool_name, "skipped": "mutation_tool"})
                continue
            outcome = execute_tool(ctx, tool_name, args)
            entity_hits = [
                entity
                for entity in case.expected_entities
                if any(
                    entity.casefold() in json.dumps(outcome.records).casefold()
                    or entity.casefold() in json.dumps(outcome.payload).casefold()
                    for _ in [0]
                )
            ]
            succeeded = outcome.status in {"ok", "succeeded"}
            ok = succeeded and (
                not case.expected_entities or bool(entity_hits) or tool_name == "search_knowledge"
            )
            if tool_name == "search_knowledge":
                docs = [doc.document_title for doc in outcome.documents]
                ok = succeeded and (
                    not case.evidence_ids
                    or any(
                        eid in title or title in eid for eid in case.evidence_ids for title in docs
                    )
                )
            if tool_name == "get_lead":
                blob = json.dumps(outcome.payload) + json.dumps(outcome.records)
                ok = succeeded and (
                    not case.expected_entities
                    or any(
                        entity.casefold() in blob.casefold() for entity in case.expected_entities
                    )
                )
            all_ok = all_ok and ok
            tool_results.append(
                {
                    "tool": tool_name,
                    "status": outcome.status,
                    "ok": ok,
                    "record_count": len(outcome.records),
                    "document_count": len(outcome.documents),
                    "entity_hits": entity_hits,
                    "error": outcome.error_message,
                }
            )
        rows_out.append(
            {
                "case_id": case.case_id,
                "expected_tools": list(case.expected_tools),
                "all_ok": all_ok,
                "tools": tool_results,
            }
        )
    return {
        "case_count": len(rows_out),
        "success_n": sum(1 for row in rows_out if row.get("all_ok")),
        "rows": rows_out,
    }


def experiment_d(cases: list[EvalCase]) -> dict[str, Any]:
    """Compare pre/post grounding using corpus evidence as the pack."""

    evidence = {item.evidence_id: item for item in build_intelligence_heldout_workspace().evidence}
    from app.domains.knowledge.retrieval import RetrievedChunk

    stats = {
        "correct_reject": 0,
        "false_reject": 0,
        "preserved_correct": 0,
        "removed_necessary": 0,
        "fallback_pollution": 0,
        "cases": 0,
    }
    rows: list[dict[str, Any]] = []
    # Use pass4 answers when available for realistic grounding compare.
    pass4: dict[str, dict[str, Any]] = {}
    if PASS4_JSONL.is_file():
        for line in PASS4_JSONL.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                pass4[str(row["case_id"])] = row

    for case in cases:
        if not case.evidence_ids and case.answerable:
            continue
        row = pass4.get(case.case_id)
        if row is None or row.get("status") != "ok":
            continue
        pre = str(row.get("answer") or "")
        chunks = []
        for index, evidence_id in enumerate(case.evidence_ids):
            item = evidence.get(evidence_id)
            if item is None:
                continue
            chunks.append(
                RetrievedChunk(
                    chunk_id=uuid.uuid4(),
                    document_id=uuid.uuid4(),
                    document_title=evidence_id,
                    chunk_index=index,
                    page_number=None,
                    content=item.text,
                    score=1.0,
                    confidence=1.0,
                )
            )
        if not chunks and case.answerable:
            continue
        org_id = uuid.uuid5(uuid.NAMESPACE_URL, f"oracle-grounding:{case.case_id}")
        pack = build_evidence_pack(org_id, chunks)
        grounded = ground_response(case.request, pre, pack)
        post = grounded.final_response
        stats["cases"] += 1
        pre_facts = sum(statement_covers(fact, pre) for fact in case.expected_facts)
        post_facts = sum(statement_covers(fact, post) for fact in case.expected_facts)
        pre_ok = pre_facts == len(case.expected_facts) and bool(case.expected_facts)
        post_ok = post_facts == len(case.expected_facts) and bool(case.expected_facts)
        unsupported_pre = any(statement_covers(fact, pre) for fact in case.forbidden_facts)
        if case.answerable:
            if pre_ok and post_ok:
                stats["preserved_correct"] += 1
            elif pre_ok and not post_ok:
                stats["false_reject"] += 1
                stats["removed_necessary"] += 1
            elif (not pre_ok) and post_facts < pre_facts:
                stats["removed_necessary"] += 1
        else:
            if unsupported_pre and grounded.status in {"abstention", "partial"}:
                stats["correct_reject"] += 1
            elif unsupported_pre and grounded.status == "complete":
                stats["fallback_pollution"] += 1
        if "language model is busy" in post.casefold() or "evidence only" in post.casefold():
            stats["fallback_pollution"] += 1
        rows.append(
            {
                "case_id": case.case_id,
                "answerable": case.answerable,
                "status": grounded.status,
                "pre_facts": pre_facts,
                "post_facts": post_facts,
                "expected_n": len(case.expected_facts),
                "pre_len": len(pre),
                "post_len": len(post),
            }
        )
    return {**stats, "rows": rows}


def experiment_a_c(
    cases: list[EvalCase],
    *,
    limit: int,
) -> dict[str, Any]:
    """Oracle evidence (A) and oracle rewrite (C) via chat complete — small subset."""

    client = get_chat_client()
    evidence = {item.evidence_id: item for item in build_intelligence_heldout_workspace().evidence}
    knowledge = [
        case for case in cases if case.answerable and case.expected_facts and case.evidence_ids
    ][:limit]
    rows_a: list[dict[str, Any]] = []
    rows_c: list[dict[str, Any]] = []
    for case in knowledge:
        passages = []
        for evidence_id in case.evidence_ids:
            item = evidence.get(evidence_id)
            if item:
                passages.append(f"[{evidence_id}] {item.text[:900]}")
        system = (
            "Answer only from the provided evidence. Include every requested fact. "
            "Cite evidence ids in square brackets."
        )
        user = (
            f"Question: {case.request.removeprefix('[dev mirror] ').strip()}\n\nEvidence:\n"
            + "\n\n".join(passages)
        )
        try:
            answer = client.complete(system, user)
        except Exception as exc:  # noqa: BLE001 - diagnostic capture
            rows_a.append({"case_id": case.case_id, "error": str(exc)[:200]})
            continue
        covered = sum(statement_covers(fact, answer) for fact in case.expected_facts)
        rows_a.append(
            {
                "case_id": case.case_id,
                "covered": covered,
                "expected_n": len(case.expected_facts),
                "complete": covered == len(case.expected_facts),
                "answer": answer[:500],
            }
        )
    followups = [case for case in knowledge if case.conversation][: max(3, limit // 2)]
    for case in followups:
        rewritten = rewrite_question(
            case.request.removeprefix("[dev mirror] ").strip(),
            list(case.conversation),
            [],
        )
        passages = []
        for evidence_id in case.evidence_ids:
            item = evidence.get(evidence_id)
            if item:
                passages.append(f"[{evidence_id}] {item.text[:900]}")
        system = "Answer only from the provided evidence. Include every requested fact."
        user = f"Question: {rewritten}\n\nEvidence:\n" + "\n\n".join(passages)
        try:
            answer = client.complete(system, user)
        except Exception as exc:  # noqa: BLE001
            rows_c.append(
                {"case_id": case.case_id, "error": str(exc)[:200], "rewritten": rewritten}
            )
            continue
        covered = sum(statement_covers(fact, answer) for fact in case.expected_facts)
        rows_c.append(
            {
                "case_id": case.case_id,
                "rewritten": rewritten,
                "covered": covered,
                "expected_n": len(case.expected_facts),
                "complete": covered == len(case.expected_facts),
                "answer": answer[:500],
            }
        )
    return {
        "A_oracle_evidence": {
            "n": len(rows_a),
            "complete_n": sum(1 for row in rows_a if row.get("complete")),
            "rows": rows_a,
        },
        "C_oracle_rewrite": {
            "n": len(rows_c),
            "complete_n": sum(1 for row in rows_c if row.get("complete")),
            "rows": rows_c,
        },
    }


def _write_markdown(results: dict[str, Any]) -> str:
    e = results.get("E_retrieval") or {}
    b = results.get("B_oracle_tools") or {}
    d = results.get("D_grounding") or {}
    ac = results.get("A_C_provider") or {}
    lines = [
        "# Oracle experiment results",
        "",
        "## Experiment E — Retrieval comparison (true retriever)",
        "",
        f"Cases: {e.get('case_count')}",
        "",
        "| Pipeline | recall@1 | recall@3 | recall@5 | MRR | passage fact coverage |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for name, block in (e.get("pipelines") or {}).items():

        def fmt(value: Any) -> str:
            return f"{value:.3f}" if isinstance(value, float) else "—"

        lines.append(
            f"| {name} | {fmt(block.get('recall@1'))} | {fmt(block.get('recall@3'))} | "
            f"{fmt(block.get('recall@5'))} | {fmt(block.get('mrr'))} | "
            f"{fmt(block.get('passage_fact_coverage'))} |"
        )
    lines.extend(
        [
            "",
            "## Experiment B — Oracle tool selection",
            "",
            f"Success: {b.get('success_n')} / {b.get('case_count')}",
            "",
            "## Experiment D — Grounding comparison",
            "",
            f"Cases: {d.get('cases')}",
            f"- correct_reject: {d.get('correct_reject')}",
            f"- false_reject: {d.get('false_reject')}",
            f"- preserved_correct: {d.get('preserved_correct')}",
            f"- removed_necessary: {d.get('removed_necessary')}",
            f"- fallback_pollution: {d.get('fallback_pollution')}",
            "",
            "## Experiments A/C — Provider oracle (optional)",
            "",
        ]
    )
    if ac:
        a = ac.get("A_oracle_evidence") or {}
        c = ac.get("C_oracle_rewrite") or {}
        lines.append(f"- A complete: {a.get('complete_n')} / {a.get('n')}")
        lines.append(f"- C complete: {c.get('complete_n')} / {c.get('n')}")
    else:
        lines.append("- Skipped (run with --with-provider for small Groq subset).")
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--with-provider", action="store_true")
    parser.add_argument("--provider-limit", type=int, default=6)
    parser.add_argument("--no-failed", action="store_true")
    args = parser.parse_args()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    meta = _workspace_meta()
    cases = _case_pool(include_failed=not args.no_failed)
    db = _db()
    results: dict[str, Any] = {"case_pool_n": len(cases)}
    try:
        print("running E retrieval...")
        results["E_retrieval"] = experiment_e(db, cases, meta)
        print("running B tools...")
        results["B_oracle_tools"] = experiment_b(db, cases, meta)
        print("running D grounding...")
        results["D_grounding"] = experiment_d(cases)
        if args.with_provider:
            print("running A/C provider subset...")
            results["A_C_provider"] = experiment_a_c(cases, limit=args.provider_limit)
    finally:
        db.close()
    (OUT_DIR / "oracle-results.json").write_text(
        json.dumps(results, indent=2, ensure_ascii=True, default=str),
        encoding="utf-8",
    )
    (OUT_DIR / "ORACLE-RESULTS.md").write_text(_write_markdown(results), encoding="utf-8")
    # Retrieval-only benchmark extract
    e = results["E_retrieval"]
    (OUT_DIR / "retrieval-benchmark.json").write_text(
        json.dumps(
            {
                "case_count": e["case_count"],
                "pipelines": e["pipelines"],
                "note": "True retriever metrics on held-out workspace with Ollama embeddings.",
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print("wrote", OUT_DIR)
    for name, block in e["pipelines"].items():
        print(
            name,
            "r@5",
            block.get("recall@5"),
            "mrr",
            block.get("mrr"),
            "passage",
            block.get("passage_fact_coverage"),
        )
    print(
        "B",
        results["B_oracle_tools"].get("success_n"),
        "/",
        results["B_oracle_tools"].get("case_count"),
    )
    print(
        "D",
        {
            k: results["D_grounding"].get(k)
            for k in (
                "cases",
                "false_reject",
                "preserved_correct",
                "removed_necessary",
                "correct_reject",
            )
        },
    )


if __name__ == "__main__":
    main()
