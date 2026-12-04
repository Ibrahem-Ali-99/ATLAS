"""Fresh frozen intelligence qualification corpus (v2).

Independent fictional records from intelligence-heldout-v1. Do not tune against
this set iteratively; run qualification once after architectural corrections.
"""

from __future__ import annotations

from .corpus import (
    CORPUS_VERSION,
    build_intelligence_heldout_v2_workspace,
    cases_for_split,
    fixture_manifest_sha256,
)
from .thresholds import MANDATE_THRESHOLDS

__all__ = [
    "CORPUS_VERSION",
    "MANDATE_THRESHOLDS",
    "build_intelligence_heldout_v2_workspace",
    "cases_for_split",
    "fixture_manifest_sha256",
]
