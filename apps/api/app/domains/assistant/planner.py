"""Choose workspace tools from the question when the model is not selecting them.

The same choice is the fallback when a provider rejects tool calling. It does not
search the document library unless the question is about that library.
"""

import re
from dataclasses import dataclass, field
from typing import Any, cast

from app.domains.assistant.routing import (
    allows_ungrounded_chat,
    continues_supplied_reasoning,
    is_open_conversation,
    is_self_contained_reasoning,
    refers_to_earlier_record,
)

_PRIVATE = re.compile(r"\b(private home|home address|salary|birthday|date of birth)\b")
_EMPLOYEES = re.compile(
    r"\b(employees?|staff|team members?|who works|colleagues?|workspace members?)\b"
)
_CUSTOMERS = re.compile(r"\b(customers?|companies|company|clients|accounts)\b")
_LEADS = re.compile(r"\b(leads?|prospects?|prioriti[sz]e|status of|who owns|overflow lead)\b")
_CONTACTS = re.compile(r"\bcontacts?\b")
_OPPORTUNITIES = re.compile(
    r"\b(opportunit(?:y|ies)|deals?|sales pipeline|closest to closing|at risk)\b"
)
_TASKS = re.compile(r"\b(tasks?|deadlines?|due dates?|follow-ups|follow ups|follow up with)\b")
_INBOX = re.compile(r"\b(inbox|unread|emails? from|messages from|inquir(?:y|ies)|unanswered)\b")
_ANALYTICS = re.compile(
    r"\b(analytics|revenue|how is the business|how are we doing|sales performance|"
    r"business performance|how the business)\b"
)
_OVERDUE = re.compile(r"\b(overdue|past due|behind schedule)\b")
_COMPARE = re.compile(r"\b(compare|comparison|versus|vs\.?)\b")
_WORKFLOWS = re.compile(r"\b(workflows?|failed runs?|automation (?:runs?|studio|rules?))\b")
_CALENDAR = re.compile(r"\b(calendar|availability|free on|are we free)\b")
_PROVIDERS = re.compile(
    r"\b(provider health|connection health|which providers|integrations? connected)\b"
)
_DRAFT = re.compile(r"\b(draft|write)\b.{0,48}\b(message|email|reply|follow-up|follow up)\b")
_APPOINTMENT = re.compile(r"\b(appointment|meeting)\b")
_PROPOSE_TASK = re.compile(
    r"\b(?:create|add|make|schedule)\b.{0,40}\b(?:follow[- ]?up\s+)?tasks?\b|"
    r"\bpropose\b.{0,24}\btask\b"
)
_SALES_PRIORITY = re.compile(
    r"\b(?:prioriti[sz]e|neglect(?:ing)?|valuable prospects?|high[- ]value|"
    r"require(?:s|d)? attention|closest to closing|at risk)\b"
)
_ACCOUNT_ACTIVITY = re.compile(
    r"\b(?:what has happened|what'?s happened|recent(?:ly)?(?:\s+activity)?|"
    r"account (?:activity|owner|history)|who is responsible)\b"
)
_QUIET_ACCOUNTS = re.compile(r"\b(?:gone quiet|stale|no (?:recent )?activity|neglected)\b")
_UNOWNED = re.compile(r"\b(?:no owner|without an? owner|unassigned|do not have an owner)\b")
_FOLLOW_TODAY = re.compile(
    r"\b(?:who should i follow up|follow up with today|follow-ups? (?:for )?today|"
    r"follow ups? today)\b"
)
_DOCUMENT_CITE = re.compile(
    r"\bcite\b.{0,80}\b(document|internal)\b|\b(?:one|an?)\s+internal\s+document\b",
    re.IGNORECASE,
)
_KNOWLEDGE = re.compile(
    r"\b(polic(?:y|ies)|procedure|documents?|cite|onboarding|checklist|acknowledg\w*|"
    r"warehous\w*|storage|bonded|contract|"
    r"rate(?:s)?|rate card|knowledge|according to|offers?|services|temperature|freezer|frozen|"
    r"cold[\s-]?chain|inbound|trailer|trailers|notice|minimum|term|card|"
    r"fees?|opening hours|invoice|superseded|insurance|deductible|occupancy|"
    r"claim(?:s|ed)?|incident(?:s)?|deadline(?:s)?|operations|yard|quote|code|"
    r"seal(?:-check)?|booking(?:s| reference)?|cover|excursion|arrival|"
    r"cross-?dock)\b"
)
_NUMBER_WORDS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
}
_QUANTITY = re.compile(
    r"\b(?:name|list|give|show|pick|choose|return|find|cite)\s+"
    r"(?:me\s+)?(?:only\s+|just\s+)?"
    r"(one|two|three|four|five|six|seven|eight|nine|ten|\d{1,2})\b"
    r"|\b(one|two|three|four|five|six|seven|eight|nine|ten|\d{1,2})\s+"
    r"(companies|company|customers?|clients?|accounts?|leads?|contacts?|"
    r"employees?|members?|people|documents?|tasks?|records?|opportunities|"
    r"opportunity|workflows?)\b"
    r"|\btop\s+(one|two|three|four|five|six|seven|eight|\d{1,2})\b"
)
_FILLER = {
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "stored",
    "workspace",
    "just",
    "only",
    "single",
    "named",
    "called",
    "top",
    "compare",
    "comparison",
    "versus",
    "vs",
    "business",
    "performance",
    "active",
}
_WORKSPACE_HINT = re.compile(r"\b(workspace|stored|crm|our records)\b")
_RECORD_TOPIC = re.compile(
    r"\b(phone|address|booking|pallet|hours|hold|holds|capacity|dock|directory)\b"
)
_CRM_DOCUMENT_BRIDGE = re.compile(
    r"\b(timing|quote|absorb|arrival|using|compare|contact|owner|manages?|"
    r"pallet count|rate card|inbound)\b"
)
_EXPLAIN = re.compile(r"\b(explain|describe|overview|how does|what is a|what is an|what are)\b")
_FIGURE = re.compile(
    r"\b(how much|how many|when|code|fee|rate|address|phone|salary|temperature|hold|capacity)\b"
)
_REFERENCE = re.compile(r"\b(that|this|those|them|it|mentioned|earlier)\b")
_NAMED_LEAD = re.compile(
    r"\b(summarize|summary|who owns|resolve|pull|about|for|contact on|timing|"
    r"inbound|quote|using|absorb|compare|owner|manages?)\b"
)
_NOISE = re.compile(
    r"\b(what|whats|what's|is|the|a|an|of|our|my|please|show|me|list|who|are|does|do|"
    r"how|many|tell|about|can|you|there|any|which|in|for|to|with|status|names|name|"
    r"should|i|we|need|attention|does|did|that|this|those|them|same|earlier|mentioned|"
    r"find|give|pick|choose|return|cite|summarize|summary|draft|propose|follow|up|"
    r"email|message|pull|resolve|compare|cross|check|using|active|recommend|"
    r"identify|verify|prepare|talking|points|explain|assess|whether|quote|"
    r"owns|deal|deals|owner|owners)\b"
)
_CLOSED = frozenset(
    {
        "and",
        "or",
        "its",
        "their",
        "his",
        "her",
        "from",
        "by",
        "also",
        "plus",
        "including",
        "along",
        "well",
        "into",
        "than",
        "have",
        "has",
        "had",
    }
)
_FIELD = frozenset(
    {
        "industry",
        "industries",
        "website",
        "websites",
        "email",
        "emails",
        "phone",
        "phones",
        "role",
        "roles",
        "title",
        "titles",
        "address",
        "addresses",
        "notes",
    }
)
_GENERIC = {
    "customer",
    "customers",
    "company",
    "companies",
    "client",
    "clients",
    "lead",
    "leads",
    "employee",
    "employees",
    "contact",
    "contacts",
    "task",
    "tasks",
    "people",
    "staff",
    # Meta inventory words must not become CRM search filters.
    "information",
    "access",
    "crm",
    "record",
    "records",
    "data",
    "available",
}

PRIVATE_ANSWER = (
    "I could not find or disclose private personal details in this workspace, "
    "and I will not guess them."
)
CLARIFY_ANSWER = (
    "Which part of this workspace should I use? I can look at customers, people, leads, "
    "the inbox, analytics, a document, or a workflow."
)
UNKNOWN_REFERENCE = (
    "I could not find an earlier record in this conversation. "
    "Name the customer, person, or document you mean."
)


@dataclass
class LocalDecision:
    tools: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    direct: str | None = None
    general: bool = False


def asks_for_several_sources(question: str) -> bool:
    """True when one request names more than one workspace source."""

    text = " ".join(question.lower().split())
    if _COMPARE.search(text):
        return True
    hits = sum(
        1
        for pattern in (
            _CUSTOMERS,
            _LEADS,
            _ANALYTICS,
            _TASKS,
            _OVERDUE,
            _WORKFLOWS,
            _INBOX,
            _OPPORTUNITIES,
        )
        if pattern.search(text)
    )
    return hits >= 2


def requested_count(question: str) -> int | None:
    """How many records the user asked for, when they named a count."""

    match = _QUANTITY.search(question.lower())
    if match is None:
        return None
    raw = next(group for group in match.groups() if group)
    value = int(raw) if raw.isdigit() else _NUMBER_WORDS.get(raw)
    if value is None or value < 1 or value > 8:
        return None
    return value


def explains_without_a_figure(question: str) -> bool:
    """An explanation can use general knowledge when no record answers it."""

    text = " ".join(question.lower().split())
    return bool(_EXPLAIN.search(text) and not _FIGURE.search(text))


def isolated_knowledge_query(question: str) -> str | None:
    """Build a document-only retrieval query that must not inherit CRM thread noise."""

    text = " ".join(question.split())
    lower = text.casefold()
    if _DOCUMENT_CITE.search(text) or (
        re.search(r"\bonboarding\b", lower) and re.search(r"\bchecklist\b", lower)
    ):
        terms = [
            word
            for word in (
                "onboarding",
                "checklist",
                "steps",
                "warehouse",
                "overview",
                "contract",
                "survey",
            )
            if word in lower
        ]
        return " ".join(terms or ("onboarding", "checklist", "steps"))
    if re.search(r"\bthe document you mentioned\b", lower):
        return None
    if refers_to_earlier_record(text):
        stripped = re.sub(
            r"^you mentioned[^?—\-]*(?:—|-)\s*",
            "",
            text,
            flags=re.IGNORECASE,
        ).strip()
        if stripped and (
            re.search(r"\b(policy|checklist|compare|consultation|acknowledg\w*)\b", stripped, re.I)
            or re.search(r"what does the .+ say\b", stripped, re.I)
            or re.search(r"\b(according to|under)\b", stripped, re.I)
        ):
            return stripped[:500]
    if re.search(r"\b(according to|under)\b", lower) and _KNOWLEDGE.search(lower):
        return text[:500]
    if re.search(r"what does the .+ say\b", text, flags=re.IGNORECASE):
        return text[:500]
    if _COMPARE.search(text) and _KNOWLEDGE.search(lower):
        return text[:500]
    return None


def compare_document_queries(question: str) -> list[str]:
    """Split a compare question into the two named document subjects."""

    match = re.search(
        r"\bcompare\s+(?:the\s+)?(.+?)\s+and\s+(?:the\s+)?(.+?)(?:\s+on\b|\s+regarding\b|$)",
        " ".join(question.split()),
        re.IGNORECASE,
    )
    if match is None:
        return []
    left = match.group(1).strip(" .")
    right = match.group(2).strip(" .")
    return [part for part in (left, right) if len(part) >= 4]


def plan_request(question: str, history: list[tuple[str, str]]) -> LocalDecision:
    text = " ".join(question.lower().split())
    isolated = isolated_knowledge_query(question)
    if isolated is not None:
        return LocalDecision(tools=[("search_knowledge", {"query": isolated})])
    if _PRIVATE.search(text):
        return LocalDecision(direct=PRIVATE_ANSWER)
    if is_self_contained_reasoning(question) or continues_supplied_reasoning(question, history):
        return LocalDecision(general=True)
    prior = _prior_topic(history) if _REFERENCE.search(text) else None
    combined = f"{text} {prior.lower()}" if prior else text
    grounded_follow_up = bool(
        _REFERENCE.search(text)
        and prior
        and (_KNOWLEDGE.search(combined) or _RECORD_TOPIC.search(combined) or _FIGURE.search(text))
    )
    if (
        is_open_conversation(question)
        and not (_KNOWLEDGE.search(text) or _RECORD_TOPIC.search(text))
        and not grounded_follow_up
    ):
        return LocalDecision(general=True)
    if allows_ungrounded_chat(text) and not _business(text) and not grounded_follow_up:
        return LocalDecision(general=True)
    if _REFERENCE.search(text) and prior is None and not _business(text):
        return LocalDecision(direct=UNKNOWN_REFERENCE)
    count = requested_count(question)
    if (
        _COMPARE.search(text)
        and _KNOWLEDGE.search(text)
        and not _LEADS.search(text)
        and not _CRM_DOCUMENT_BRIDGE.search(text)
        and not _names_a_record(question)
    ):
        return LocalDecision(
            tools=[("search_knowledge", {"query": question.strip()[:500]})],
        )
    # CRM intent comes from the current turn. Prior context only fills elliptical
    # document follow-ups so a "that company" switch is not treated as knowledge.
    select_text = combined if prior else text
    named = [
        (name, arguments)
        for name, arguments in _select(text, _query(question), question, count)
        if name != "search_knowledge"
    ]
    if named:
        tools = list(named[:3])
        proposal = {"propose_follow_up", "propose_task", "propose_appointment"}
        if not any(name in proposal for name, _ in tools) and (
            _KNOWLEDGE.search(text) or _RECORD_TOPIC.search(text)
        ):
            tools = _with_knowledge(tools, question.strip()[:500])
        return LocalDecision(tools=tools[:3])
    query = _query(prior if prior else question)
    # For a short reference turn, the prior user question is the entity anchor;
    # the current question remains in the final answer prompt. Keeping it out
    # of the retrieval query avoids unrelated words suppressing the anchor.
    source = prior if prior else question
    tools = _select(select_text, query, source, count)
    if tools:
        return LocalDecision(tools=tools[:3])
    if _REFERENCE.search(text) and prior is None:
        return LocalDecision(direct=UNKNOWN_REFERENCE)
    if grounded_follow_up and prior:
        return LocalDecision(
            tools=[("search_knowledge", {"query": f"{question.strip()} {prior}".strip()[:500]})]
        )
    if _names_a_record(question):
        label = _lookup_query(_query(question)) or question.strip()[:200]
        return LocalDecision(
            tools=[
                ("list_companies", _with_limit({"query": label}, count)),
                ("search_knowledge", {"query": question.strip()[:500]}),
            ]
        )
    if _KNOWLEDGE.search(select_text) or _RECORD_TOPIC.search(select_text):
        return LocalDecision(
            tools=[("search_knowledge", {"query": (prior or question).strip()[:500]})]
        )
    if _WORKSPACE_HINT.search(text):
        return LocalDecision()
    return LocalDecision(general=True)


def compose_answer(question: str, payloads: list[dict[str, Any]]) -> str:
    """Write a direct answer from tool payloads. No document text is mixed in."""

    parts: list[str] = []
    for payload in payloads:
        part = _compose_one(payload)
        if part:
            parts.append(part)
    if not parts:
        return CLARIFY_ANSWER
    if len(parts) == 1:
        return parts[0]
    return "\n\n".join(parts)


def answer_uses_results(text: str, payloads: list[dict[str, Any]]) -> bool:
    if not text.strip():
        return False
    totals = [
        str(payload.get("companies_total"))
        for payload in payloads
        if isinstance(payload.get("companies_total"), int)
    ]
    if totals and not any(item in text for item in totals):
        return False
    if any("available" in payload or payload.get("needs_time") for payload in payloads):
        if not re.search(
            r"\b(already booked|is open|start and end|could not be checked)\b", text.lower()
        ):
            return False
    names = _names(payloads)
    if not names:
        return True
    lowered = text.lower()
    mentioned = sum(1 for name in names if len(name) > 2 and name.lower() in lowered)
    limit = _payload_limit(payloads)
    if limit is not None:
        return mentioned == limit or (mentioned > 0 and mentioned <= limit)
    if len(names) >= 3:
        return mentioned >= 3
    return mentioned >= 1


def _with_knowledge(
    tools: list[tuple[str, dict[str, Any]]], query: str
) -> list[tuple[str, dict[str, Any]]]:
    if any(name == "search_knowledge" for name, _ in tools):
        return tools
    return [*tools, ("search_knowledge", {"query": query})]


def _select(
    text: str, query: str, source: str, count: int | None
) -> list[tuple[str, dict[str, Any]]]:
    tools: list[tuple[str, dict[str, Any]]] = []
    knowledge = bool(_KNOWLEDGE.search(text) or _RECORD_TOPIC.search(text))
    lookup = _lookup_query(query)
    inbox_focus = bool(
        _INBOX.search(text) and re.search(r"\b(inquir|unanswered|unread|inbox|email|message)", text)
    )
    if _FOLLOW_TODAY.search(text) or (
        _TASKS.search(text) and re.search(r"\b(who|today|should)\b", text)
    ):
        tools.append(
            (
                "list_leads",
                _with_limit({"query": "", "needs_attention": True}, count),
            )
        )
        tools.append(("list_tasks", _with_limit({"overdue_only": True}, count)))
        return tools[:3]
    if _SALES_PRIORITY.search(text) and (
        _OPPORTUNITIES.search(text) or "sales" in text or "prospect" in text
    ):
        tools.append(("sales_prioritization", _with_limit({"limit": count or 8}, count)))
        return tools
    if _ACCOUNT_ACTIVITY.search(text) and not inbox_focus:
        label = _lookup_query(query) or lookup
        if label:
            tools.append(
                (
                    "customer_summary",
                    {"kind": "company", "query": label[:200]},
                )
            )
            return tools
    if _QUIET_ACCOUNTS.search(text):
        tools.append(("list_companies", _with_limit({"query": ""}, count)))
        tools.append(
            (
                "list_leads",
                _with_limit({"query": "", "needs_attention": True}, count),
            )
        )
        return tools[:3]
    if _EMPLOYEES.search(text):
        tools.append(("list_members", _with_limit({}, count)))
    if (
        _CUSTOMERS.search(text)
        and not knowledge
        and not inbox_focus
        and not _PROPOSE_TASK.search(text)
    ):
        company_args: dict[str, Any] = {"query": "" if re.search(r"\bindustr", text) else lookup}
        tools.append(("list_companies", _with_limit(company_args, count)))
    # An operations lead is a document fact; named CRM leads stay on get_lead
    # even when the same turn also asks for a document fact.
    operations_lead_doc = bool(re.search(r"\boperations\s+lead\b", text))
    if _LEADS.search(text) and not operations_lead_doc:
        attention = bool(
            re.search(r"priorit|attention|open lead|need", text) or _UNOWNED.search(text)
        )
        named = bool(lookup and (_NAMED_LEAD.search(text) or not knowledge))
        if named and not attention:
            lead_label = _record_name(source) if knowledge else lookup
            lead_label = lead_label or lookup
            tools.append(("get_lead", {"lead_name": lead_label[:200]}))
        elif not knowledge or attention:
            tools.append(
                (
                    "list_leads",
                    _with_limit(
                        {
                            "query": "" if attention else lookup,
                            "needs_attention": attention,
                            **({"unassigned_only": True} if _UNOWNED.search(text) else {}),
                            **(
                                {"status": "qualified"}
                                if re.search(r"\bqualified\s+(?:leads?|prospects?)\b", text)
                                else {}
                            ),
                        },
                        count,
                    ),
                )
            )
    if _CONTACTS.search(text) and not any(name == "get_lead" for name, _ in tools):
        tools.append(("list_contacts", _with_limit({"query": lookup}, count)))
    if (
        _OPPORTUNITIES.search(text)
        and not _SALES_PRIORITY.search(text)
        and not any(name == "get_lead" for name, _ in tools)
    ):
        tools.append(("list_opportunities", _with_limit({"query": lookup}, count)))
    if (
        (_TASKS.search(text) or _OVERDUE.search(text))
        and not _DRAFT.search(text)
        and not knowledge
        and not _PROPOSE_TASK.search(text)
    ):
        tools.append(
            ("list_tasks", _with_limit({"overdue_only": bool(_OVERDUE.search(text))}, count))
        )
    if inbox_focus or (_INBOX.search(text) and not _CUSTOMERS.search(text)):
        tools.append(("search_inbox", _with_limit({"query": lookup}, count)))
    if _ANALYTICS.search(text):
        tools.append(("business_analytics", {}))
    if _WORKFLOWS.search(text):
        tools.append(("list_workflow_runs", _with_limit({"failed_only": "fail" in text}, count)))
    if _CALENDAR.search(text) and not knowledge:
        tools.append(("check_availability", {}))
    if _PROVIDERS.search(text):
        tools.append(("provider_health", {}))
    lead_name = re.split(
        r"[.?!]|\s+\b(?:about|including|before|then|and)\b",
        query or text,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0].strip()[:80]
    if _PROPOSE_TASK.search(text):
        tools = [("propose_task", {"lead_name": lead_name or "the discussed customer"})]
        return tools
    if _DRAFT.search(text):
        tools = [("propose_follow_up", {"lead_name": lead_name or "the lead"})]
        return tools
    if _APPOINTMENT.search(text) and "available" not in text:
        tools = [("propose_appointment", {"lead_name": lead_name or "the lead"})]
        return tools
    if (
        knowledge
        and not any(name == "get_lead" for name, _ in tools)
        and not operations_lead_doc
        and _CRM_DOCUMENT_BRIDGE.search(text)
    ):
        lead_label = _record_name(source)
        if lead_label and not _KNOWLEDGE.search(lead_label):
            tools.insert(0, ("get_lead", {"lead_name": lead_label[:200]}))
    if knowledge:
        tools = _with_knowledge(tools, source.strip()[:500])
    return tools


def _business(text: str) -> bool:
    return any(
        pattern.search(text)
        for pattern in (
            _EMPLOYEES,
            _CUSTOMERS,
            _LEADS,
            _CONTACTS,
            _OPPORTUNITIES,
            _TASKS,
            _INBOX,
            _ANALYTICS,
            _WORKFLOWS,
            _CALENDAR,
            _PROVIDERS,
            _DRAFT,
            _APPOINTMENT,
            _KNOWLEDGE,
            _OVERDUE,
        )
    )


_SKIP_TOPIC = re.compile(r"\b(mentioned|tell me more|what about that|that document)\b")


def _prior_topic(history: list[tuple[str, str]]) -> str | None:
    fallback: str | None = None
    for role, content in reversed(history):
        if role != "user" or not content.strip():
            continue
        text = " ".join(content.split())[:500]
        lower = text.lower()
        if _SKIP_TOPIC.search(lower):
            continue
        if fallback is None:
            fallback = text
        if _KNOWLEDGE.search(lower) or _CUSTOMERS.search(lower) or _LEADS.search(lower):
            return text
    return fallback


def _query(question: str) -> str:
    cleaned = re.sub(r"[^a-z0-9\s]", " ", question.lower())
    cleaned = _NOISE.sub(" ", cleaned)
    return " ".join(cleaned.split())[:200]


def _lookup_query(query: str) -> str:
    """Keep words that can identify a record.

    A request for a column, such as industry or email, is not itself a search.
    Connective words stay when they sit inside a name and are dropped when
    nothing identifying remains.
    """

    words = [
        word
        for word in query.split()
        if word not in _FILLER
        and word not in _GENERIC
        and word not in _FIELD
        and not word.isdigit()
    ]
    while words and words[0] in _CLOSED:
        words.pop(0)
    while words and words[-1] in _CLOSED:
        words.pop()
    if not any(word not in _CLOSED for word in words):
        return ""
    return " ".join(words)


def _with_limit(arguments: dict[str, Any], count: int | None) -> dict[str, Any]:
    if count is None:
        return arguments
    return {**arguments, "limit": count}


def _names_a_record(question: str) -> bool:
    if "&" in question:
        return True
    return bool(_record_name(question))


def _record_name(question: str) -> str:
    match = re.search(r"\b[A-Z][a-z]+(?:\s+[A-Z][a-z]+)+\b", question)
    return match.group(0).casefold() if match else ""


def _payload_limit(payloads: list[dict[str, Any]]) -> int | None:
    limits: list[int] = [
        cast(int, payload.get("limited_to"))
        for payload in payloads
        if isinstance(payload.get("limited_to"), int)
    ]
    if not limits:
        return None
    return min(limits)


def _names(payloads: list[dict[str, Any]]) -> list[str]:
    found: list[str] = []
    for payload in payloads:
        for key in ("companies", "contacts", "leads", "members", "opportunities", "tasks"):
            rows = payload.get(key)
            if not isinstance(rows, list):
                continue
            for row in rows:
                if not isinstance(row, dict):
                    continue
                name = row.get("name") or row.get("title")
                if isinstance(name, str) and name.strip():
                    found.append(name.strip())
    return found


def _compose_one(payload: dict[str, Any]) -> str:
    if "priorities" in payload:
        rows = _rows(payload, "priorities")
        if not rows:
            return "No open opportunities are stored, so there is nothing to prioritize."
        lines = []
        for index, row in enumerate(rows, start=1):
            company = f" ({row['company']})" if row.get("company") else ""
            lines.append(
                f"{index}. {row.get('title')}{company} - {row.get('stage')}, score "
                f"{row.get('score', 0)}. Observed: {'; '.join(row.get('reasons') or [])}."
            )
        currencies = payload.get("currencies")
        note = (
            f" Deals are in more than one currency ({', '.join(currencies)}); amounts are never "
            "converted or compared across currencies, and the value signal is relative to other "
            "open deals in the same currency."
            if isinstance(currencies, list) and len(currencies) > 1
            else ""
        )
        return (
            "Suggested order for the open pipeline. This is a recommendation computed from the "
            "stored signals shown for each item (value within its currency, probability, close "
            "date, overdue follow-ups, inactivity); it is not a forecast."
            + note
            + "\n"
            + "\n".join(lines)
        )
    if "workflow_failures" in payload:
        rows = _rows(payload, "workflow_failures")
        labels = {"needs_attention": "unknown outcome"}
        lines = [
            f"- {row.get('kind')} ({labels.get(str(row.get('status')), 'failed')})"
            f" — {row.get('failure_cause')}"
            for row in rows
        ]
        return str(payload.get("summary") or "No workflow failures were found.") + (
            "\n" + "\n".join(lines) if lines else ""
        )
    if "proposals" in payload:
        rows = _rows(payload, "proposals")
        lines = [f"- {row.get('title')} (approval required)" for row in rows]
        return str(payload.get("summary") or "No proposals were prepared.") + (
            "\n" + "\n".join(lines) if lines else ""
        )
    if "analytics" in payload:
        analytics = payload.get("analytics")
        pipeline = analytics.get("pipeline_totals") if isinstance(analytics, dict) else None
        lines = []
        if isinstance(pipeline, dict):
            for row in pipeline.get("by_stage", []):
                if isinstance(row, dict):
                    amounts = ", ".join(
                        f"{currency} {amount:.2f}"
                        for currency, amount in (row.get("amounts") or {}).items()
                    )
                    lines.append(
                        f"- {row.get('stage')}: {row.get('count', 0)} opportunities"
                        + (f" ({amounts})" if amounts else "")
                    )
        return str(payload.get("summary") or "Business analytics") + (
            "\n" + "\n".join(lines) if lines else ""
        )
    if "customer_summary" in payload:
        return str(payload.get("summary") or "Customer summary")
    if "companies" in payload:
        return _companies(payload)
    if "members" in payload:
        return _members(payload)
    if "leads" in payload:
        return _leads(payload)
    if "contacts" in payload:
        return _people(payload, "contacts", "contact")
    if "opportunities" in payload:
        return _opportunities(payload)
    if "tasks" in payload:
        return _tasks(payload)
    if "conversations" in payload:
        return _inbox(payload)
    if "companies_total" in payload:
        return _analytics(payload)
    if "runs" in payload:
        return _runs(payload)
    if "available" in payload:
        return _calendar(payload)
    if "connections" in payload:
        return _providers(payload)
    summary = payload.get("summary")
    if isinstance(summary, str) and summary.strip():
        return summary.strip()
    return ""


def _companies(payload: dict[str, Any]) -> str:
    rows = _rows(payload, "companies")
    limit = payload.get("limited_to")
    if isinstance(limit, int) and limit > 0:
        rows = rows[:limit]
    total = int(payload.get("total") or len(rows))
    if not rows:
        return "No companies are stored in this workspace."
    if isinstance(limit, int) and len(rows) == 1:
        industry = rows[0].get("industry") or "no industry is stored"
        return f"{rows[0]['name']} is one company stored in this workspace. Industry: {industry}."
    if isinstance(limit, int):
        lines = [
            f"- {row['name']} ({row.get('industry') or 'industry not stored'})" for row in rows
        ]
        return "\n".join(lines)
    if len(rows) == 1:
        industry = rows[0].get("industry") or "no industry is stored"
        return f"{rows[0]['name']} is the company on file. Industry: {industry}."
    lines = [f"- {row['name']} ({row.get('industry') or 'industry not stored'})" for row in rows]
    extra = "" if total <= len(rows) else f" Showing {len(rows)} of {total}."
    return f"This workspace has {total} companies.{extra}\n" + "\n".join(lines)


def _members(payload: dict[str, Any]) -> str:
    rows = _rows(payload, "members")
    if not rows:
        return "No workspace members are stored."
    lines = [f"- {row['name']} ({row.get('role') or 'member'})" for row in rows]
    if len(rows) == 1:
        return f"{rows[0]['name']} is the person in this workspace ({rows[0].get('role')})."
    return "People in this workspace:\n" + "\n".join(lines)


def _leads(payload: dict[str, Any]) -> str:
    rows = _rows(payload, "leads")
    if not rows:
        if payload.get("unassigned_only"):
            return "Every active lead has an owner."
        if payload.get("needs_attention"):
            return "No leads need attention. Nothing is new, contacted, or qualified."
        return "No leads match that request."
    total = int(payload.get("total") or len(rows))
    extra = "" if total <= len(rows) else f" Showing {len(rows)} of {total}."
    lines = []
    for row in rows:
        note = f" - {str(row['notes']).rstrip('. ')}" if row.get("notes") else ""
        contact = f" Contact: {row['contact']}." if row.get("contact") else ""
        company = f" ({row['company']})" if row.get("company") else ""
        owner = f" Owner: {row['owner']}." if row.get("owner") else " Owner: unassigned."
        lines.append(
            f"- {row['title']}{company} is {row.get('status') or 'open'}{note}.{contact}{owner}"
        )
    if payload.get("unassigned_only"):
        return f"Active leads with no assigned owner.{extra}\n" + "\n".join(lines)
    if payload.get("needs_attention"):
        return f"Leads to handle first.{extra}\n" + "\n".join(lines)
    if len(rows) == 1:
        return lines[0][2:] + "."
    return "Leads in this workspace:\n" + "\n".join(lines)


def _people(payload: dict[str, Any], key: str, label: str) -> str:
    rows = _rows(payload, key)
    if not rows:
        return f"No {label}s match that request."
    lines = [f"- {row.get('name') or row.get('title')}" for row in rows]
    return f"{label.capitalize()}s:\n" + "\n".join(lines)


def _money(value: Any, currency: Any) -> str:
    return f"{float(value):,.2f} {str(currency or '').upper()}".strip()


def _opportunities(payload: dict[str, Any]) -> str:
    rows = _rows(payload, "opportunities")
    stalled = payload.get("stalled_days")
    scope = "open " if payload.get("open_only") else ""
    if not rows:
        if stalled:
            return f"No open opportunity has gone {stalled} days without an update."
        return f"No {scope}opportunities match that request."
    lines = []
    for row in rows:
        value = row.get("value")
        money = f", {_money(value, row.get('currency'))}" if value else ""
        company = f" ({row['company']})" if row.get("company") else ""
        idle = (
            f", no update for {row['idle_days']} days"
            if stalled and isinstance(row.get("idle_days"), int)
            else ""
        )
        lines.append(
            f"- {row['title']}{company} is in {row.get('stage') or 'a stage'}{money}{idle}"
        )
    total = int(payload.get("total") or len(rows))
    head = f"{total} {scope}opportunit{'y' if total == 1 else 'ies'}"
    if stalled:
        head += (
            f" with no update for {stalled}+ days (counted from the last record update; "
            "the Intelligence Center also counts logged interactions)"
        )
    sums = payload.get("totals_by_currency")
    if isinstance(sums, dict) and sums:
        head += " - totals are kept per currency: " + "; ".join(
            f"{_money(v, k)}" for k, v in sorted(sums.items())
        )
    return head + ":\n" + "\n".join(lines)


def _tasks(payload: dict[str, Any]) -> str:
    rows = _rows(payload, "tasks")
    overdue_only = bool(payload.get("overdue_only"))
    if not rows:
        if overdue_only:
            return "No open task is past its due time."
        return "No open tasks are stored."
    lines = []
    for row in rows:
        due = f" due {row['due_at']}" if row.get("due_at") else ""
        late = " overdue" if row.get("overdue") else ""
        company = f" ({row['company']})" if row.get("company") else ""
        lines.append(f"- {row['title']}{company}{late}{due}")
    first = next((row for row in rows if row.get("overdue")), rows[0])
    opening = f"Handle {first['title']} first."
    if first.get("overdue"):
        opening += " It is already past its due time."
    if overdue_only:
        names = sorted({str(row["company"]) for row in rows if row.get("company")})
        if names:
            opening = f"Companies with overdue tasks: {', '.join(names)}. " + opening
    return opening + "\n" + "\n".join(lines)


def _inbox(payload: dict[str, Any]) -> str:
    rows = _rows(payload, "conversations")
    if not rows:
        return "No inbox conversations match that request."
    lines = [
        f"- {row.get('subject') or 'Untitled'} ({row.get('channel') or 'message'})" for row in rows
    ]
    return "Inbox conversations:\n" + "\n".join(lines)


def _analytics(payload: dict[str, Any]) -> str:
    notice = payload.get("notice")
    sentence = (
        f"In this workspace there are {payload.get('companies_total', 0)} companies, "
        f"{payload.get('leads_total', 0)} leads, and "
        f"{payload.get('inquiries_total', 0)} inquiries. "
        f"Open leads: {payload.get('open_leads', 0)}. "
        f"Qualified leads: {payload.get('qualified_leads', 0)}. "
        f"Failed runs: {payload.get('failed_runs', 0)}. "
        f"Runs with an unknown outcome: {payload.get('uncertain_runs', 0)}. "
        f"Runs awaiting approval: {payload.get('runs_awaiting_approval', 0)}."
    )
    if isinstance(notice, str) and notice.strip():
        return f"{sentence} {notice.strip()}"
    return sentence


def _runs(payload: dict[str, Any]) -> str:
    rows = _rows(payload, "runs")
    if not rows:
        if payload.get("failed_only"):
            return "No failed workflow runs are stored."
        return "No workflow runs are stored."
    lines = []
    for row in rows:
        error = row.get("error") or "no error text was stored"
        attempts = row.get("attempts")
        tried = f" Tried {attempts} times." if isinstance(attempts, int) and attempts else ""
        lines.append(f"- {row.get('kind') or 'workflow'} is {row.get('status')}: {error}.{tried}")
    return "Workflow runs:\n" + "\n".join(lines)


def _calendar(payload: dict[str, Any]) -> str:
    if payload.get("needs_time"):
        return "Tell me the start and end time and I will check whether that slot is open."
    if payload.get("available") is None:
        return "The connected calendar could not be checked, so this slot was not treated as open."
    state = "open" if payload.get("available") else "already booked"
    provider = payload.get("provider") or "workspace"
    return f"That time is {state} on the {provider} calendar."


def _providers(payload: dict[str, Any]) -> str:
    rows = _rows(payload, "connections")
    if not rows:
        return "No provider connection is stored for this workspace."
    lines = [
        f"- {row.get('kind') or 'provider'} is {row.get('status') or 'unknown'}" for row in rows
    ]
    return "Provider connections:\n" + "\n".join(lines)


def _rows(payload: dict[str, Any], key: str) -> list[dict[str, Any]]:
    rows = payload.get(key)
    if not isinstance(rows, list):
        return []
    return [row for row in rows if isinstance(row, dict)]
