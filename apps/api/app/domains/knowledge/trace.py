"""Request-scoped retrieval and embedding observations for qualification runs."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, cast

_retrieval_events: ContextVar[list[dict[str, Any]] | None] = ContextVar(
    "atlas_retrieval_events", default=None
)
_embedding_cache: ContextVar[dict[tuple[int, str], list[float]] | None] = ContextVar(
    "atlas_embedding_cache", default=None
)


@contextmanager
def capture_retrieval() -> Iterator[list[dict[str, Any]]]:
    """Capture raw candidates and selected evidence without persisting content."""

    events: list[dict[str, Any]] = []
    token = _retrieval_events.set(events)
    try:
        yield events
    finally:
        _retrieval_events.reset(token)


@contextmanager
def embedding_cache_scope() -> Iterator[None]:
    """Reuse identical query vectors for one request only."""

    token = _embedding_cache.set({})
    try:
        yield
    finally:
        _embedding_cache.reset(token)


def embed_query(embedder: Any, query: str) -> list[float]:
    cache = _embedding_cache.get()
    key = (id(embedder), query)
    if cache is not None and key in cache:
        return cache[key]
    vector = cast(list[float], embedder.embed([query])[0])
    if cache is not None:
        cache[key] = vector
    return vector


def record_retrieval(
    *,
    query: str,
    pipeline: str,
    raw_candidates: list[dict[str, Any]],
    selected_evidence: list[dict[str, Any]],
) -> None:
    events = _retrieval_events.get()
    if events is None:
        return
    events.append(
        {
            "query": query,
            "pipeline": pipeline,
            "raw_candidates": raw_candidates,
            "selected_evidence": selected_evidence,
        }
    )
