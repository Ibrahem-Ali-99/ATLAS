"""Tenant-scoped, layered entity resolution for Assistant requests.

Layers, strongest first: explicit record id, normalized exact name, legal-suffix
normalized name, a known name embedded in a longer sentence (longest span first),
and a bounded leading-token match. Anything that stays uncertain is reported as
ambiguous or not found, never silently chosen. Every query is scoped to one
organization, skips archived rows and reads only id and name columns.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domains.crm.models import Company, Contact, Lead, Opportunity

KINDS = ("company", "contact", "lead", "opportunity")
_MODELS: dict[str, tuple[Any, str]] = {
    "company": (Company, "name"),
    "contact": (Contact, "full_name"),
    "lead": (Lead, "title"),
    "opportunity": (Opportunity, "title"),
}
_LEGAL_SUFFIXES = frozenset(
    {
        "inc", "incorporated", "llc", "ltd", "limited", "corp", "corporation", "co",
        "company", "gmbh", "plc", "sa", "ag", "bv", "pty", "llp", "lp",
    }
)  # fmt: skip
# Words that are never a distinctive entity name on their own.
_COMMON = frozenset(
    {
        "open", "tell", "show", "what", "which", "about", "that", "this", "with", "from",
        "have", "give", "list", "find", "make", "need", "your", "their", "them", "does",
        "task", "tasks", "lead", "leads", "deal", "deals", "customer", "customers",
        "company", "companies", "contact", "contacts", "account", "accounts", "sales",
        "group", "holdings", "services", "logistics", "freight", "cargo", "partners",
        "overview", "summary", "status", "email", "phone", "address", "recent", "stored",
    }
)  # fmt: skip
_MAX_ROWS = 5000
_MAX_CANDIDATES = 8


@dataclass(frozen=True)
class EntityMatch:
    kind: str
    id: uuid.UUID | None
    label: str
    confidence: str
    candidates: tuple[dict[str, str], ...] = ()

    @property
    def ambiguous(self) -> bool:
        return bool(self.candidates) and self.id is None


@dataclass(frozen=True)
class Mention:
    """A record found in free text, with the evidence that selected it."""

    kind: str
    id: uuid.UUID
    label: str
    method: str  # id | exact | suffix | embedded | leading_token
    start: int  # token offsets in the normalized text
    end: int


@dataclass(frozen=True)
class Ambiguity:
    kind: str
    text: str
    candidates: tuple[tuple[uuid.UUID, str], ...]
    start: int = 0
    end: int = 0


@dataclass
class Mentions:
    """Structured outcome of scanning one request for stored records."""

    found: list[Mention] = field(default_factory=list)
    ambiguous: list[Ambiguity] = field(default_factory=list)

    def of(self, kind: str) -> list[Mention]:
        return [item for item in self.found if item.kind == kind]

    @property
    def status(self) -> str:
        if self.ambiguous:
            return "ambiguous"
        return "resolved" if self.found else "not_found"

    def diagnostics(self) -> list[dict[str, str]]:
        rows = [
            {"kind": m.kind, "label": m.label, "method": m.method, "id": str(m.id)}
            for m in self.found
        ]
        rows += [
            {"kind": a.kind, "label": a.text, "method": "ambiguous", "id": ""}
            for a in self.ambiguous
        ]
        return rows


def normalize(value: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", value.casefold()).split())


def core_name(value: str) -> str:
    """Normalized name without trailing legal-form words ("Harbor & Co." -> "harbor")."""

    return _strip_legal(normalize(value))


def _strip_legal(normalized: str) -> str:
    tokens = normalized.split()
    while len(tokens) > 1 and tokens[-1] in _LEGAL_SUFFIXES:
        tokens.pop()
    return " ".join(tokens)


class EntityCatalog:
    """Per-turn cache of (id, name) pairs so one request issues one query per kind."""

    def __init__(self, db: Session, organization_id: uuid.UUID) -> None:
        self.db = db
        self.organization_id = organization_id
        self._rows: dict[str, list[tuple[uuid.UUID, str]]] = {}
        self._names: dict[str, list[tuple[uuid.UUID, str, str]]] = {}

    def names(self, kind: str) -> list[tuple[uuid.UUID, str, str]]:
        """Rows with their normalized name, computed once per turn."""

        if kind not in self._names:
            self._names[kind] = [(rid, name, normalize(name)) for rid, name in self.rows(kind)]
        return self._names[kind]

    def rows(self, kind: str) -> list[tuple[uuid.UUID, str]]:
        if kind not in self._rows:
            model, column = _MODELS[kind]
            self._rows[kind] = [
                (row_id, str(name))
                for row_id, name in self.db.execute(
                    select(model.id, getattr(model, column))
                    .where(
                        model.organization_id == self.organization_id,
                        model.archived_at.is_(None),
                    )
                    # Bounded scan; the order keeps results stable across runs.
                    .order_by(getattr(model, column), model.id)
                    .limit(_MAX_ROWS)
                ).all()
            ]
        return self._rows[kind]


def find_mentions(
    db: Session,
    organization_id: uuid.UUID,
    text: str,
    kinds: tuple[str, ...] = KINDS,
    *,
    catalog: EntityCatalog | None = None,
) -> Mentions:
    """Find stored records named inside a sentence. Longest, strongest spans win."""

    catalog = catalog or EntityCatalog(db, organization_id)
    tokens = normalize(text).split()
    result = Mentions()
    if not tokens:
        return result
    covered = [False] * len(tokens)
    words_in_text = set(tokens)

    def span_of(phrase: str) -> list[int]:
        words = phrase.split()
        size = len(words)
        return [i for i in range(len(tokens) - size + 1) if tokens[i : i + size] == words]

    # Layer 1: explicit ids.
    for raw in re.findall(
        r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", text.casefold()
    ):
        parsed = uuid.UUID(raw)
        for kind in kinds:
            label = next((name for rid, name in catalog.rows(kind) if rid == parsed), None)
            if label is not None:
                result.found.append(Mention(kind, parsed, label, "id", 0, 0))
    # Layers 2-4: names embedded in the sentence, longest first.
    candidates: list[tuple[int, str, str, uuid.UUID, str, str]] = []
    for kind in kinds:
        for rid, name, full in catalog.names(kind):
            # A phrase can only occur if its first word does; most names stop here.
            if len(full) < 3 or full.partition(" ")[0] not in words_in_text:
                continue
            candidates.append((len(full.split()), kind, full, rid, name, "exact"))
            core = _strip_legal(full)
            if core != full and len(core) >= 3:
                candidates.append((len(core.split()), kind, core, rid, name, "suffix"))
    candidates.sort(key=lambda item: (-item[0], -len(item[2]), item[1], item[4]))
    grouped: dict[tuple[int, int], list[Mention]] = {}
    for size, kind, phrase, rid, name, method in candidates:
        if size == 1 and phrase in _COMMON:
            continue
        for start in span_of(phrase):
            end = start + size
            if any(covered[start:end]):
                # A longer name already claimed these words; only identical spans
                # (duplicate names) stay in the running so they can be flagged.
                if (start, end) not in grouped:
                    continue
            grouped.setdefault((start, end), []).append(
                Mention(kind, rid, name, "embedded" if method == "exact" else "suffix", start, end)
            )
            for index in range(start, end):
                covered[index] = True
    for (start, end), group in sorted(grouped.items()):
        unique: dict[uuid.UUID, Mention] = {}
        for item in group:
            unique.setdefault(item.id, item)
        same_kind = {item.kind for item in unique.values()}
        if len(unique) == 1 or len(same_kind) > 1 and _distinct_kinds(unique.values()):
            result.found.extend(unique.values())
        else:
            first = next(iter(unique.values()))
            result.ambiguous.append(
                Ambiguity(
                    first.kind,
                    " ".join(tokens[start:end]),
                    tuple((item.id, item.label) for item in unique.values())[:_MAX_CANDIDATES],
                    start,
                    end,
                )
            )
    # Layer 5: a distinctive leading word ("Pier", "Mara") that no longer name covers.
    leading: dict[tuple[str, str], list[tuple[uuid.UUID, str]]] = {}
    for kind in kinds:
        for rid, name, full in catalog.names(kind):
            head = full.partition(" ")[0]
            if head in words_in_text and len(head) >= 4 and head not in _COMMON:
                leading.setdefault((kind, head), []).append((rid, name))
    capitalized = _capitalized_tokens(text, len(tokens))
    for index, token in enumerate(tokens):
        if covered[index]:
            continue
        for kind in kinds:
            options = leading.get((kind, token))
            if not options:
                continue
            covered[index] = True
            if len(options) == 1:
                # "Keystone Secrets Ltd" must not resolve to "Keystone Holdings": a single
                # candidate is accepted only when no further name word follows the token.
                if capitalized is None or (index + 1 < len(tokens) and capitalized[index + 1]):
                    continue
                rid, name = options[0]
                result.found.append(Mention(kind, rid, name, "leading_token", index, index + 1))
            else:
                result.ambiguous.append(
                    Ambiguity(kind, token, tuple(options)[:_MAX_CANDIDATES], index, index + 1)
                )
            break
    return result


def _capitalized_tokens(text: str, expected: int) -> list[bool] | None:
    """Per normalized token: was the word written with an initial capital letter?"""

    words = re.findall(r"[A-Za-z0-9]+", text)
    if len(words) != expected:
        return None
    return [word[:1].isupper() for word in words]


def _distinct_kinds(items: Any) -> bool:
    kinds = [item.kind for item in items]
    return len(kinds) == len(set(kinds))


def resolve_entity(
    db: Session,
    organization_id: uuid.UUID,
    kind: str,
    query: str,
    *,
    catalog: EntityCatalog | None = None,
) -> EntityMatch:
    """Resolve one named record of ``kind``. Never picks between several candidates."""

    if kind not in _MODELS:
        return EntityMatch(kind=kind, id=None, label=query, confidence="unsupported")
    catalog = catalog or EntityCatalog(db, organization_id)
    rows = catalog.rows(kind)
    text = query.strip()
    try:
        parsed: uuid.UUID | None = uuid.UUID(text)
    except (ValueError, AttributeError):
        parsed = None
    if parsed is not None:
        for rid, name in rows:
            if rid == parsed:
                return EntityMatch(kind, rid, name, "id")
    folded = normalize(text)
    if not folded:
        return EntityMatch(kind, None, text, "not_found")
    exact = [(rid, name) for rid, name in rows if normalize(name) == folded]
    if len(exact) == 1:
        return EntityMatch(kind, exact[0][0], exact[0][1], "exact")
    if len(exact) > 1:
        return _ambiguous(kind, text, exact)
    core = core_name(text)
    suffix = [(rid, name) for rid, name in rows if core_name(name) == core]
    if len(suffix) == 1:
        return EntityMatch(kind, suffix[0][0], suffix[0][1], "suffix")
    if len(suffix) > 1:
        return _ambiguous(kind, text, suffix)
    contains = [(rid, name) for rid, name in rows if folded in normalize(name)]
    if len(contains) == 1:
        return EntityMatch(kind, contains[0][0], contains[0][1], "contains")
    if contains:
        return _ambiguous(kind, text, contains)
    # The name may be embedded in a longer phrase ("Keystone Holdings recent interactions").
    mentions = find_mentions(db, organization_id, text, (kind,), catalog=catalog)
    named = [item for item in mentions.found if item.method in {"embedded", "suffix"}]
    if len(named) == 1 and not mentions.ambiguous:
        return EntityMatch(kind, named[0].id, named[0].label, "embedded")
    pool = [(item.id, item.label) for item in named]
    for item in mentions.ambiguous:
        pool.extend(item.candidates)
    if pool:
        return _ambiguous(kind, text, pool)
    if kind == "lead":
        return _lead_through_company(db, organization_id, text, catalog)
    return EntityMatch(kind, None, text, "not_found")


def _ambiguous(kind: str, text: str, rows: list[tuple[uuid.UUID, str]]) -> EntityMatch:
    return EntityMatch(
        kind,
        None,
        text,
        "ambiguous",
        tuple({"id": str(rid), "label": name} for rid, name in rows[:_MAX_CANDIDATES]),
    )


def _lead_through_company(
    db: Session, organization_id: uuid.UUID, text: str, catalog: EntityCatalog
) -> EntityMatch:
    """A company name stands for its leads: one lead resolves, several are ambiguous."""

    company = resolve_entity(db, organization_id, "company", text, catalog=catalog)
    if company.id is None:
        return EntityMatch("lead", None, text, "not_found")
    rows = db.execute(
        select(Lead.id, Lead.title)
        .where(
            Lead.organization_id == organization_id,
            Lead.company_id == company.id,
            Lead.archived_at.is_(None),
        )
        .order_by(Lead.updated_at.desc())
        .limit(_MAX_CANDIDATES + 1)
    ).all()
    leads = [(rid, str(title)) for rid, title in rows]
    if len(leads) == 1:
        return EntityMatch("lead", leads[0][0], leads[0][1], "via_company")
    if leads:
        return _ambiguous("lead", text, leads)
    return EntityMatch("lead", None, text, "not_found")
