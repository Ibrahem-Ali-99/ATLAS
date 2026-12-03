"""Deterministic chat and embedding stand-ins.

These are not a live model provider. Production refuses to select them.
"""

import hashlib
import math
import re
from collections.abc import Iterator


def hash_embedding(text: str, dimensions: int = 1536) -> list[float]:
    vector = [0.0] * dimensions
    tokens = re.findall(r"[a-z0-9]+", text.lower()) or ["empty"]
    for token in tokens:
        digest = hashlib.sha256(token.encode()).digest()
        for offset in range(0, 16, 2):
            index = int.from_bytes(digest[offset : offset + 2], "big") % dimensions
            vector[index] += 1.0
    norm = math.sqrt(sum(value * value for value in vector)) or 1.0
    return [value / norm for value in vector]


class DeterministicEmbeddingClient:
    def embed(self, texts: list[str]) -> list[list[float]]:
        from app.core.config import get_settings

        width = get_settings().embedding_dimensions
        return [hash_embedding(text, width) for text in texts]


class DeterministicChatClient:
    def ensure_configured(self) -> None:
        return None

    def complete(self, system: str, user: str) -> str:
        if "subject and body only" in system:
            return '{"subject":"Your ATLAS inquiry","body":"Thank you for your inquiry."}'
        if "json" in system.lower():
            return (
                '{"category":"warehousing","contact_name":"Mina Patel","company_name":"Harbor",'
                '"summary":"Rates for bonded storage","lead_title":"Bonded storage inquiry",'
                '"draft_response":"We can discuss bonded storage."}'
            )
        if "Answer using only DOCUMENT EXCERPTS and CRM RECORDS" in system:
            for heading in ("DOCUMENT EXCERPTS (", "CRM RECORDS ("):
                section = user.partition(f"\n{heading}")[2]
                first_row = section.partition("\n")[2].split("\n", 1)[0]
                if first_row.startswith("- ") and ": " in first_row:
                    return first_row.split(": ", 1)[1]
            return (
                "I could not find enough verified workspace evidence to answer that safely."
            )
        if "You are the ATLAS assistant." in system and "CONVERSATION is earlier chat" in system:
            prompt = user.rsplit("QUESTION:", 1)[-1].strip().lower()
            if re.search(r"\b(hello|hi|hey|good morning|good afternoon)\b", prompt):
                return "Hello. What would you like to work on in this workspace?"
            if "how are you" in prompt:
                return (
                    "I'm doing well, thank you. What would you like to work on in this workspace?"
                )
            if re.search(r"\bwhat can you help|what can you do|how can you help\b", prompt):
                return (
                    "I can answer questions about your customers, documents, and day-to-day "
                    "operations, prepare drafts for review, and route consequential actions "
                    "through approval. Ask about a customer, policy, or task and I will use "
                    "your workspace data."
                )
            if re.search(r"\b(lead|opportunity|pipeline|crm)\b", prompt):
                return (
                    "A lead is an early customer interest that still needs qualification. "
                    "An opportunity is a qualified deal tracked through pipeline stages with value "
                    "and expected close timing."
                )
            return (
                "I can help with general business questions and workspace-specific work. "
                "Ask about a customer, document, or operation when you need answers grounded in "
                "your records."
            )
        return "I could not produce a verified answer from the available context."

    def stream(self, system: str, user: str) -> Iterator[str]:
        yield self.complete(system, user)
