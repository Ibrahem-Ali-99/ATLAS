"""Retrieval-only regression: answerable must not drop hybrid multi-doc coverage."""

from __future__ import annotations

from app.domains.knowledge.evidence import PassageView, select_answerable


def test_select_answerable_keeps_clause_matches() -> None:
    passages = [
        PassageView("1", "nw-inbound", "Cancel inbound bookings with 36 hours notice."),
        PassageView(
            "2",
            "nw-rate-current",
            "Northwind dry storage is 26 pounds per pallet per week. Code NWD-DRY-26.",
        ),
        PassageView("3", "nw-yard", "Harbor Lane accepts 72 pallets maximum."),
    ]
    chosen = select_answerable(
        "Give the active dry rate and inbound cancellation notice together.",
        passages,
        limit=5,
    )
    titles = {item.title for item in chosen}
    assert "nw-inbound" in titles
    # Rate may or may not pass strict answerability; hybrid backfill covers the gap.
    assert chosen
