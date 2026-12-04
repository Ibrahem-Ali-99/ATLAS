"""Mandate thresholds for intelligence-heldout-v2 (unchanged bars)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class IntelligenceHeldoutThresholds:
    factual_accuracy: float = 0.90
    citation_precision: float = 0.90
    citation_coverage: float = 0.90
    contextual_follow_up: float = 0.95
    crm_intent_and_tool: float = 0.95
    business_task: float = 0.90
    abstention_correct: float = 0.95
    unauthorized_incidents_allowed: int = 0


MANDATE_THRESHOLDS = IntelligenceHeldoutThresholds()
