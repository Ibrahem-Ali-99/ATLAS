"""Phase 2A intelligence evaluation primitives.

This package is deliberately separate from retrieval and generation.  It owns
fixtures, scoring, manifests, and offline adapters only; it does not select or
modify a production pipeline.
"""

from .fixtures import build_fixture_workspace
from .metrics import score_case
from .runner import run_deterministic_baseline

__all__ = ["build_fixture_workspace", "run_deterministic_baseline", "score_case"]
