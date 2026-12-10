"""Turn a follow-up into a standalone retrieval query without a model call.

Elliptical confirmations, pronoun continuations, and short property questions are
expanded from the previous user turn and titles already cited in the thread. A
new question that names its own subject is left unchanged.
"""

import re

from app.domains.assistant.continuity import continuity_terms, is_conversational_follow_up


def rewrite_question(question: str, history: list[tuple[str, str]], titles: list[str]) -> str:
    text = " ".join(question.split())
    text = (
        re.sub(
            r"^you mentioned[^?—\-]*(?:—|-)\s*",
            "",
            text,
            flags=re.IGNORECASE,
        ).strip()
        or text
    )
    if len(text) < 2:
        return text
    prior = [turn.strip() for role, turn in history if role == "user" and turn.strip()]
    if not prior and not titles:
        return text
    if not is_conversational_follow_up(text, history):
        return text
    extra = continuity_terms(text, history, titles)
    if not extra:
        return text
    return f"{text} {' '.join(extra)}"
