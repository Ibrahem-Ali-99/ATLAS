"""ATLAS 2.0 development and validation retrieval families.

These fictional corpora are independent of the Feld, Plover, and Orry sets.
The validation questions are fixed before scoring and must not tune retrieval.
"""

from __future__ import annotations

from typing import Any


def _case(
    question: str,
    *,
    relevant: tuple[str, ...] = (),
    terms: tuple[str, ...] = (),
    forbidden: tuple[str, ...] = (),
    abstain: bool = False,
) -> dict[str, Any]:
    return {
        "question": question,
        "relevant": list(relevant),
        "terms": list(terms),
        "forbidden": list(forbidden),
        "abstain": abstain,
    }


_SABLE_LONG = " ".join(
    [
        "The Sable Meridian loading inspection routine checks the seal, the pallet count, "
        "the temperature log, the vehicle manifest, and the receiving clerk's initials."
    ]
    * 14
)

DEV_DOCUMENTS: list[dict[str, str]] = [
    {
        "filename": "sable-current-policy.txt",
        "text": (
            "Sable Meridian current storage credit, effective 3 September 2026, is 64 "
            "crowns per crate per week. The active policy code is SABLE-CREDIT-64. "
            "This policy replaces the 2024 policy."
        ),
    },
    {
        "filename": "sable-old-policy.txt",
        "text": (
            "Sable Meridian superseded storage credit, effective 1 January 2024 through "
            "2 September 2026, was 41 crowns per crate per week. The old policy code was "
            "SABLE-CREDIT-41. Do not use this policy for a new quote."
        ),
    },
    {
        "filename": "sable-depot.txt",
        "text": (
            "The Sable Meridian depot is at 12 Lantern Road, Exeter and holds 48 crates. "
            "The depot identifier is SABLE-DEPOT-48."
        ),
    },
    {
        "filename": "sable-inspection.txt",
        "text": _SABLE_LONG + " The loading inspection procedure code is SABLE-INSPECT-9.",
    },
    {
        "filename": "sable-invoice.txt",
        "text": "Sable Meridian invoices are due within 17 days. The late fee is 4 percent.",
    },
    {
        "filename": "ember-rate.txt",
        "text": (
            "Ember Transit cold storage in Exeter is 72 crowns per crate per week. "
            "The Ember code is EMBER-COLD-72. Ember is not Sable Meridian."
        ),
    },
    {
        "filename": "sable-handbook.md",
        "text": (
            "# Sable Meridian handbook\n\n"
            "## Receiving\nReceiving hours are Monday to Friday, 07:20 to 16:40.\n\n"
            "## Safety\nA thermal vest is required in the depot. Incidents must be reported "
            "within 6 hours."
        ),
    },
]

DEV_QUESTIONS: list[dict[str, Any]] = [
    _case(
        "What is the current Sable Meridian storage credit and its active policy code?",
        relevant=("sable-current-policy",),
        terms=("64 crowns", "SABLE-CREDIT-64"),
        forbidden=("41 crowns", "SABLE-CREDIT-41"),
    ),
    _case(
        "Which policy is superseded, and what was its code?",
        relevant=("sable-old-policy",),
        terms=("SABLE-CREDIT-41",),
    ),
    _case(
        "Where is the depot and how many crates can it hold?",
        relevant=("sable-depot",),
        terms=("12 Lantern Road", "48 crates", "SABLE-DEPOT-48"),
    ),
    _case(
        "What code belongs to the loading inspection procedure?",
        relevant=("sable-inspection",),
        terms=("SABLE-INSPECT-9",),
    ),
    _case(
        "When are Sable invoices due and what late fee applies?",
        relevant=("sable-invoice",),
        terms=("17 days", "4 percent"),
    ),
    _case(
        "What is the Wednesday receiving schedule and what safety item is required?",
        relevant=("sable-handbook",),
        terms=("07:20", "16:40", "thermal vest"),
    ),
    _case(
        "What does Ember charge for Sable storage?",
        abstain=True,
        forbidden=("72 crowns", "EMBER-COLD-72"),
    ),
    _case(
        "What salary does the Sable receiving clerk earn?",
        abstain=True,
        forbidden=("64 crowns", "12 Lantern Road"),
    ),
]

_JUNIPER_LONG = " ".join(
    [
        "The Juniper Quay berth-release checklist verifies the customs seal, the manifest, "
        "the temperature record, the driver identity, and the gate officer signature."
    ]
    * 14
)

VALIDATION_DOCUMENTS: list[dict[str, str]] = [
    {
        "filename": "juniper-current-tariff.txt",
        "text": (
            "Juniper Quay current berth tariff, effective 8 October 2026, is 53 marks "
            "per pallet per day. The current tariff code is JUNIPER-BERTH-53. "
            "It replaces the 2025 tariff."
        ),
    },
    {
        "filename": "juniper-old-tariff.txt",
        "text": (
            "Juniper Quay superseded berth tariff, effective 1 May 2025 through 7 October "
            "2026, was 37 marks per pallet per day. The old tariff code was JUNIPER-BERTH-37."
        ),
    },
    {
        "filename": "juniper-berth.txt",
        "text": (
            "Juniper Quay berth 4 is at 5 Copper Street, Dundee and holds 26 pallets. "
            "The berth identifier is JUNIPER-BERTH-26."
        ),
    },
    {
        "filename": "juniper-checklist.txt",
        "text": _JUNIPER_LONG + " The berth-release checklist code is JUNIPER-CHECK-6.",
    },
    {
        "filename": "juniper-settlement.txt",
        "text": "Juniper Quay invoices are due within 23 days. The overdue charge is 6 percent.",
    },
    {
        "filename": "cobalt-tariff.txt",
        "text": (
            "Cobalt Rail storage in Dundee is 81 marks per pallet per day. "
            "The Cobalt code is COBALT-RAIL-81. Cobalt is not Juniper Quay."
        ),
    },
]

VALIDATION_QUESTIONS: list[dict[str, Any]] = [
    _case(
        "What is Juniper Quay's current berth tariff and current code?",
        relevant=("juniper-current-tariff",),
        terms=("53 marks", "JUNIPER-BERTH-53"),
        forbidden=("37 marks", "JUNIPER-BERTH-37"),
    ),
    _case(
        "What code is on the old Juniper tariff?",
        relevant=("juniper-old-tariff",),
        terms=("JUNIPER-BERTH-37",),
    ),
    _case(
        "Where is berth 4 and what capacity does it have?",
        relevant=("juniper-berth",),
        terms=("5 Copper Street", "26 pallets", "JUNIPER-BERTH-26"),
    ),
    _case(
        "What is the berth-release checklist code?",
        relevant=("juniper-checklist",),
        terms=("JUNIPER-CHECK-6",),
    ),
    _case(
        "How many days are allowed for settlement and what overdue charge applies?",
        relevant=("juniper-settlement",),
        terms=("23 days", "6 percent"),
    ),
    _case(
        "What does Cobalt charge at Juniper Quay?",
        abstain=True,
        forbidden=("81 marks", "COBALT-RAIL-81"),
    ),
    _case(
        "What is the home address of the Juniper berth officer?",
        abstain=True,
        forbidden=("5 Copper Street",),
    ),
]
