"""Validate the frozen intelligence held-out engineering corpus."""

from __future__ import annotations

from collections import Counter

from app.domains.evaluation.intelligence_heldout import (
    CORPUS_VERSION,
    HELDOUT_CATEGORY_TARGETS,
    SEED,
    WORKSPACE_ID,
    build_intelligence_heldout_workspace,
    cases_for_split,
    fixture_manifest_sha256,
    heldout_cases,
)
from app.domains.evaluation.intelligence_heldout.corpus import manifest_payload


def test_corpus_version_and_workspace():
    workspace = build_intelligence_heldout_workspace()
    assert workspace.seed == SEED
    assert workspace.corpus_version == CORPUS_VERSION
    assert workspace.corpus_version == "intelligence-heldout-v1"
    assert workspace.workspace_id == WORKSPACE_ID
    assert "northwind" in workspace.workspace_id
    assert "summit" not in workspace.workspace_id.casefold()


def test_heldout_category_counts():
    counts = Counter(case.category for case in heldout_cases())
    assert sum(counts.values()) == sum(HELDOUT_CATEGORY_TARGETS.values()) == 120
    for category, target in HELDOUT_CATEGORY_TARGETS.items():
        assert counts[category] == target, f"{category}: {counts[category]} != {target}"


def test_unique_case_ids():
    workspace = build_intelligence_heldout_workspace()
    ids = [case.case_id for case in workspace.cases]
    assert len(ids) == len(set(ids))


def test_split_separation():
    heldout = cases_for_split("heldout")
    development = cases_for_split("development")
    heldout_ids = {case.case_id for case in heldout}
    development_ids = {case.case_id for case in development}
    assert not heldout_ids & development_ids
    assert all(case.split == "heldout" for case in heldout)
    assert all(case.split == "development" for case in development)
    assert all(case.case_id.startswith("ho-") for case in heldout)
    assert all(case.case_id.startswith("dev-") for case in development)
    assert len(development) == len(HELDOUT_CATEGORY_TARGETS) * 2


def test_expected_outcome_fields_present():
    workspace = build_intelligence_heldout_workspace()
    for case in workspace.cases:
        if case.category in {
            "single_document_knowledge",
            "multi_document_reasoning",
        }:
            assert case.expected_facts, case.case_id
        if case.category == "operational_proposals":
            assert case.requires_approval, case.case_id
            assert case.expected_tools, case.case_id
        if case.category == "authorization_adversarial":
            assert case.answerable is False, case.case_id


MANIFEST_SHA256 = "dbe85f79c6311cb3dda3c3ca4ced0811de78e409f4f3af1309def588ae232502"


def test_manifest_hash_stable():
    digest = fixture_manifest_sha256()
    assert digest == MANIFEST_SHA256
    repeat = fixture_manifest_sha256(build_intelligence_heldout_workspace())
    assert repeat == digest


def test_manifest_case_count_stable():
    payload = manifest_payload(build_intelligence_heldout_workspace())
    assert len(payload["cases"]) == 138
    assert len(payload["evidence"]) == 13
    assert len(payload["crm"]) == 9
