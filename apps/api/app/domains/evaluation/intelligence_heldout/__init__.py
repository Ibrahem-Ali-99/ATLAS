"""Engineering held-out intelligence evaluation corpus.

Frozen fictional workspaces (Northwind / Cedar Ridge) separate from Summit Lane
and from Phase 2A Lumenfield fixtures. Used for qualification measurement, not
for tuning production routing strings.
"""

from .corpus import (
    CORPUS_VERSION,
    HELDOUT_CATEGORY_TARGETS,
    SEED,
    WORKSPACE_ID,
    build_intelligence_heldout_workspace,
    cases_for_split,
    fixture_manifest_sha256,
    heldout_cases,
)
from .thresholds import MANDATE_THRESHOLDS, IntelligenceHeldoutThresholds

__all__ = [
    "CORPUS_VERSION",
    "HELDOUT_CATEGORY_TARGETS",
    "MANDATE_THRESHOLDS",
    "SEED",
    "WORKSPACE_ID",
    "IntelligenceHeldoutThresholds",
    "build_intelligence_heldout_workspace",
    "cases_for_split",
    "fixture_manifest_sha256",
    "heldout_cases",
]
