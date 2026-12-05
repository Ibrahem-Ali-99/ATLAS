"""Conversation-state helpers for elliptical follow-ups.

These detectors are discourse-shaped, not domain-shaped. They do not special-case
warehouse, temperature, CRM entity names, or any other product vocabulary.
"""

from __future__ import annotations

import re

from app.domains.assistant.routing import refers_to_earlier_record

_TOKEN = re.compile(r"[a-z0-9]+")
_PRONOUN_FOLLOW_UP = re.compile(
    r"^(and|also|what about|how about)\b|"
    r"\b(it|that|this|those|them|their|its|there)\b"
)
_CONFIRMATION = re.compile(
    r"^(?:does|do|is|are|can|will|should|did|was|were)\b|"
    r"\b(?:apply|applies|still(?:\s+true)?|the\s+same|as\s+well)\b"
)
_NEW_SUBJECT = re.compile(
    r"\b(?:according to|in the document|from the file|based on)\b|"
    r"\b(?:what is the|what's the|how much|how many|when (?:is|are|does)|where is)\b",
    re.IGNORECASE,
)
_STOP = {
    "about",
    "also",
    "does",
    "from",
    "have",
    "into",
    "only",
    "that",
    "their",
    "this",
    "what",
    "when",
    "where",
    "which",
    "with",
    "your",
    "apply",
    "still",
}


def is_conversational_follow_up(question: str, history: list[tuple[str, str]]) -> bool:
    """True when the turn depends on prior thread context to stand alone."""

    text = " ".join(question.split())
    if len(text) < 2:
        return False
    if not any(role == "user" and turn.strip() for role, turn in history):
        return False
    lowered = text.lower()
    if _PRONOUN_FOLLOW_UP.search(lowered) or refers_to_earlier_record(text):
        return True
    if _NEW_SUBJECT.search(lowered):
        return False
    words = _TOKEN.findall(lowered)
    if len(words) <= 10 and _CONFIRMATION.search(lowered):
        # Short polarity questions that already name several concrete terms are
        # usually self-contained ("Is bonded warehousing available at the pier?").
        content_words = [word for word in words if word not in _STOP and len(word) >= 4]
        if len(content_words) >= 4:
            return False
        return True
    return False


def continuity_terms(question: str, history: list[tuple[str, str]], titles: list[str]) -> list[str]:
    """Carry concrete terms from the prior user turn and cited titles."""

    current = {
        word for word in _TOKEN.findall(question.lower()) if len(word) >= 4 and word not in _STOP
    }
    carried: list[str] = []
    prior = next(
        (turn.strip() for role, turn in reversed(history) if role == "user" and turn.strip()),
        "",
    )
    if prior:
        for word in _TOKEN.findall(prior.lower()):
            if word in current or word in _STOP or len(word) < 4 or word in carried:
                continue
            carried.append(word)
            if len(carried) == 8:
                break
    for title in titles[:2]:
        title_words = {word for word in _TOKEN.findall(title.lower()) if len(word) >= 4}
        if current and not (title_words & current) and carried and not (title_words & set(carried)):
            # Keep titles that share discourse terms with the prior turn.
            if not (title_words & set(carried)):
                continue
        for word in _TOKEN.findall(title.lower()):
            if len(word) < 5 or word in current or word in carried or word in _STOP:
                continue
            carried.append(word)
            if len(carried) >= 12:
                return carried
    return carried
