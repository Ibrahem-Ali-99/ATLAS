"""Structured interpretation of business questions.

One deterministic pass turns a question into: the business subject(s) it is about
(explicit mentions, typed context references, or the conversation focus), a small
set of constraints (open, overdue, stalled, unassigned), and a validated plan over
the existing typed tools. It never calls a model and never emits SQL. When the turn
is not clearly a CRM question it returns ``None`` and the established routing runs.

Constraints are read from the current turn only. Only the subject entity is carried
across turns, so a topic change cannot inherit stale filters.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.domains.assistant.entity_resolution import (
    EntityCatalog,
    Mentions,
    find_mentions,
)
from app.domains.assistant.execution_plan import ExecutionPlan, PlanStep, validate_plan
from app.domains.assistant.focus import Focus, ResolvedContext, Scope, load_focus, load_scope
from app.domains.crm.metrics import ACTIVE_LEAD_STATUSES
from app.domains.crm.models import Lead
from app.domains.intelligence.service import stalled_threshold_days

# Fallback only: the workspace's Intelligence Center threshold is used when it is configured.
STALLED_DAYS = 30
_PRECEDENCE = {"opportunity": 0, "lead": 1, "contact": 2, "company": 3}

_DOCUMENT = re.compile(
    r"\b(polic(?:y|ies)|procedures?|documents?|according to|cite|rate card|knowledge|handbook|"
    r"checklist|sop|manual|contract terms)\b"
)
_KNOWLEDGE_WORDS = re.compile(
    r"\b(warehous\w*|storage|services?|offers?|offering|capacity|temperature|bonded|freezer|"
    r"cold[\s-]?chain|insurance|claims?|opening hours|invoice|procedure|rates?)\b"
)
_MIXED_VOCAB = re.compile(
    r"\b(polic(?:y|ies)|requirements?|terms|sla|service levels?|billing|onboarding|"
    r"contract(?:ual|s)?|procedures?|documented|documentation|offering|constraints?|"
    r"commitments?|pricing|rate card)\b"
)
_THIS_RECORD = re.compile(
    r"\b(?:this|that|their|its|the)\s+(?:customer|company|account|client|lead|inquiry|enquiry|"
    r"request|conversation|opportunity|deal)(?:'s|s')?\b|\b(?:their|them|they)\b"
)
_REQUEST_MATCH = re.compile(r"\b(?:request|inquiry|enquiry|asking|needs?)\b")
_MATCHES = re.compile(r"\b(?:match|offering|offer|cover|covered|support|provide|available)\b")
_QUERY_STOP = frozenset(
    "a an the and or of to for in on with by at is are be do does did we our us you your this that "
    "these those their its it them they what which who whom how when where why can could should "
    "would will shall may might must have has had having based given summarize summarise summary "
    "identify apply applies applying match matches recommend recommendation recommendations "
    "still missing information customer customers company account client request requests "
    "recent inquiries inquiry open opportunities opportunity list relevant matter tell about "
    "documented document mention compare against under need needs any from into than also "
    "policy policies constraint constraints".split()
)
_HEAD_OPP = re.compile(r"\b(opportunit(?:y|ies)|deals?|pipeline)\b")
_HEAD_LEAD = re.compile(r"\b(leads?|prospects?)\b")
_HEAD_TASK = re.compile(r"\b(tasks?|to-?dos?|follow[- ]?ups?|due)\b")
_HEAD_COMPANY = re.compile(r"\b(compan(?:y|ies)|customers?|accounts?|clients?)\b")
_OVERDUE = re.compile(
    r"\b(overdue|past (?:their |its )?due|behind schedule|late|miss(?:ed)?|slipped|lapsed)\b"
)
_STALLED = re.compile(
    r"\b(stalled|stuck|stagnant|idle|gone quiet|stopped moving|not moving|"
    r"haven'?t moved|no movement)\b"
)
_UNOWNED = re.compile(
    r"\b(no (?:assigned )?owner|unassigned|unowned|(?:lack|lacks|lacking|without) an? owner|"
    r"(?:has|have) no owner|do not have an owner|don'?t have an owner|"
    r"(?:nobody|no ?one)\s+owns?|ownerless)\b"
)
_PRIORITY = re.compile(
    r"\b(prioriti[sz]e|priorit(?:y|ies)|deserve|most important|focus on|neglect\w*|"
    r"attention first|at risk|rank)\b"
)
_CONTACT_FIRST = re.compile(
    r"\b(?:who|whom)\b.{0,30}\b(?:contact|call|reach|follow up|ping|chase)\b.{0,30}\bfirst\b|"
    r"\b(?:contact|call|reach out to|follow up with)\b.{0,20}\bfirst\b"
)
_COMPARE = re.compile(r"\b(compare|versus|vs|side by side|difference between)\b")
_SUMMARY = re.compile(
    r"\b(summari[sz]e|summary|overview|rundown|status|where (?:do )?we stand|"
    r"going on with|tell me about|what do we know|relationship|how (?:is|are) .{1,40} doing|"
    r"open the|details? (?:of|on|for)|profile)\b"
)
_ATTENTION = re.compile(
    r"\b(?:needs?|requires?|requiring|deserves?) (?:my |our |the team's )?attention\b|"
    r"\bshould (?:i|we) (?:handle|work on|follow up)\b"
)
_OPENISH = re.compile(r"\b(open|active|live|outstanding|current|pending)\b")
_CLOSEDISH = re.compile(r"\b(closed|won|lost)\b")
_BIGGEST = re.compile(r"\b(biggest|largest|highest[- ]value|most valuable|top)\b")
_WHY = re.compile(
    r"^why\b|\bwhy (?:do|did|would) you\b|\bwhat(?:'s| is) the (?:reason|basis)\b|"
    r"\bexplain (?:that|this|why|your|the recommendation)\b"
)
_ACTION_TASK = re.compile(
    r"\b(?:create|draft|prepare|add|make|schedule|set up|open)\b.{0,40}\b(?:follow[- ]?up\s+)?"
    r"tasks?\b|\bfollow[- ]?up task\b"
)
_SEND = re.compile(
    r"\bsend\b|(?:^|\b(?:please|can you|could you|just|now|then)\s+)"
    r"(?:email|text|whatsapp|message)\b(?!\s+address)"
)
_MUTATE = re.compile(
    r"\b(delete|remove|wipe|erase|purge|drop|update|change|edit|modify|rename|archive|merge)\b"
)
_OPERATION_VERB = re.compile(
    r"\b(?:prepare|draft|write|compose|schedule|book|arrange|propose|appointments?|meetings?)\b|"
    r"\brequest an?\b"
)
# A command to produce something. Words such as "onboarding" or "pricing" in the named record
# must not turn it into a policy question, or no proposal is ever prepared.
_OPERATION_COMMAND = re.compile(
    r"^(?:please\s+|can you\s+|could you\s+)?"
    r"(?:prepare|draft|write|compose|schedule|book|arrange|propose|request)\b"
)
_FORECAST = re.compile(
    r"\b(predict|forecast|project(?:ion)?|will (?:we|the)|going to (?:book|close|make))\b.{0,60}"
    r"\b(revenue|sales|pipeline|deals?|bookings?|close|win)\b|"
    r"\b(revenue|sales|bookings?)\b.{0,40}\bnext (?:year|quarter|month)\b|"
    r"\b(?:will|would|going to)\b.{0,50}\b(spend|buy|order|renew|churn|close|win|sign|pay)\b"
)
_ANAPHORA = re.compile(
    r"\b(ones?|those|these|them|they|their|theirs|its|it|same)\b|"
    r"\bthis\b(?=\s*(?:[?.!,]|$|one\b|company\b|customer\b|lead\b|contact\b|deal\b|"
    r"opportunity\b|account\b|record\b|client\b|task\b))|"
    r"\bthat\b(?!\s+(?:have|has|are|is|were|was|do|does|did|will|can|could|should|would|need))"
)
_ELLIPSIS = re.compile(r"^(?:and|also|then|so|what about|how about|next)\b")
_GLOBAL = re.compile(
    r"\b(all|every|across|overall|workspace|whole|entire|our (?:team|pipeline|leads|deals)|"
    r"the (?:sales )?team)\b"
)
_ENTITY_CUE = re.compile(
    r"\b(tell me about|about|status of|summari[sz]e|overview|open the|details|what do we know|"
    r"show me|pull up|brief me|look up|bring up|what(?:'s| is) the story|anything .{1,20} with|"
    r"update on|record|profile|"
    r"what(?:'s| is) .{1,30}(?:email|phone|address|number|owner)|who (?:is|owns)|"
    r"going on with)\b"
)
_FIELD_REQUEST = re.compile(r"\b(email|phone|address|number|title|role|owner)\b")

FORECAST_ANSWER = (
    "I can't predict future revenue or deal outcomes. I can report what is stored today: "
    "open pipeline by stage and currency, overdue follow-ups, and stalled opportunities. "
    "Tell me which of those you want."
)
SEND_ANSWER = (
    "I did not send anything, and I can't send messages from this chat. For a lead, I can "
    "prepare a follow-up that is "
    "only sent after an administrator approves it. Tell me which lead or customer it is for."
)


@dataclass
class Interpretation:
    plan: ExecutionPlan | None = None
    direct: str | None = None
    task_lead: Lead | None = None
    operation: str | None = None  # "task" | "summary": runs through the governed operation path
    target_lead_id: uuid.UUID | None = None
    trace: dict[str, Any] = field(default_factory=dict)


def interpret_turn(
    db: Session,
    organization_id: uuid.UUID,
    conversation_id: uuid.UUID,
    text: str,
    context: ResolvedContext | None = None,
) -> Interpretation | None:
    lowered = " ".join(text.casefold().split())
    # "past their due date" is an idiom, not a reference to an earlier subject.
    lowered = re.sub(r"\bpast (?:their |its )?due(?: date)?\b", "overdue", lowered)
    if not lowered:
        return None
    if _MIXED_VOCAB.search(lowered) and not _OPERATION_COMMAND.search(lowered):
        mixed = _mixed_interpretation(db, organization_id, conversation_id, text, lowered, context)
        if mixed is not None:
            return mixed
    if _DOCUMENT.search(lowered):
        return None
    trace: dict[str, Any] = {}
    if _KNOWLEDGE_WORDS.search(lowered) and not (
        _HEAD_OPP.search(lowered) or _HEAD_LEAD.search(lowered) or _HEAD_TASK.search(lowered)
    ):
        return None  # mixed CRM and knowledge questions keep the established routing
    if _FORECAST.search(lowered):
        return Interpretation(direct=FORECAST_ANSWER, trace={"intent": "unsupported_forecast"})
    wants_task = bool(_ACTION_TASK.search(lowered))
    if not wants_task and _SEND.search(lowered) and not _SUMMARY.search(lowered):
        return Interpretation(direct=SEND_ANSWER, trace={"intent": "send_unsupported"})
    if not wants_task and _MUTATE.search(lowered):
        return None  # the established mutation guard answers honestly
    if not wants_task and _OPERATION_VERB.search(lowered):
        return None  # drafts and appointments keep the established governed operations
    catalog = EntityCatalog(db, organization_id)
    mentions = find_mentions(db, organization_id, text, catalog=catalog)
    trace["mentions"] = mentions.diagnostics()
    heads = {
        "opportunity": bool(_HEAD_OPP.search(lowered)),
        "lead": bool(_HEAD_LEAD.search(lowered)),
        "task": bool(_HEAD_TASK.search(lowered)),
        "company": bool(_HEAD_COMPANY.search(lowered)),
    }
    flags = {
        "overdue": bool(_OVERDUE.search(lowered)),
        "stalled": bool(_STALLED.search(lowered)),
        "unowned": bool(_UNOWNED.search(lowered)),
        "priority": bool(_PRIORITY.search(lowered)),
        "contact_first": bool(_CONTACT_FIRST.search(lowered)),
        "compare": bool(_COMPARE.search(lowered)),
        "summary": bool(_SUMMARY.search(lowered)),
        "open": bool(_OPENISH.search(lowered)) and not _CLOSEDISH.search(lowered),
        "attention": bool(_ATTENTION.search(lowered)),
        "biggest": bool(_BIGGEST.search(lowered)),
        "why": bool(_WHY.search(lowered)),
    }
    trace["heads"] = [key for key, value in heads.items() if value]
    trace["flags"] = [key for key, value in flags.items() if value]
    focus = load_focus(db, organization_id, conversation_id)
    explicit = _explicit_scopes(db, organization_id, mentions, lowered, heads, flags)
    if explicit is None:
        return _clarify_ambiguity(mentions, text, trace)
    has_cue = any(heads.values()) or any(
        flags[key] for key in ("overdue", "stalled", "unowned", "priority", "contact_first")
    )
    entity_lookup = (
        bool(_ENTITY_CUE.search(lowered))
        or flags["summary"]
        or (bool(explicit) and not _FIELD_REQUEST.search(lowered))
    )
    if not (has_cue or flags["compare"] or wants_task or flags["why"] or entity_lookup):
        if not (focus.pending and explicit):
            return None
    if focus.pending and explicit and not has_cue and len(lowered.split()) <= 8:
        return _answer_pending(db, organization_id, conversation_id, focus, explicit, context)
    global_scope = bool(_GLOBAL.search(lowered))
    ref_scopes = list(context.scopes) if context else []
    follow_up = False
    inherited: list[Scope] = []
    if not explicit and not global_scope:
        anaphoric = bool(_ANAPHORA.search(lowered)) or bool(_ELLIPSIS.search(lowered))
        workspace_predicate = any(
            flags[key] for key in ("unowned", "stalled", "priority", "contact_first", "overdue")
        )
        short_fragment = len(lowered.split()) <= 6 and not workspace_predicate
        if ref_scopes:
            inherited, follow_up = ref_scopes, True
        elif (focus.subjects or focus.gone) and (
            anaphoric or wants_task or flags["why"] or short_fragment
        ):
            inherited, follow_up = list(focus.subjects), True
            if not inherited:
                gone = ", ".join(item.label for item in focus.gone)
                return Interpretation(
                    direct=(
                        f"{gone} is no longer available (it was archived or removed), so I won't "
                        "answer from earlier messages. Name the customer or record you want "
                        "me to look at."
                    ),
                    trace={**trace, "intent": "stale_reference"},
                )
    if (
        not explicit
        and not inherited
        and has_cue
        and (heads["opportunity"] or heads["lead"] or heads["task"])
        and anaphoric_only(lowered)
    ):
        return _clarification(
            "Which customer do you mean? Name the company, contact or lead.",
            text,
            "reference_without_subject",
            trace,
        )
    if context and context.conflict and not explicit:
        return _clarification(context.conflict, text, "context_conflict", trace)
    if flags["compare"] and len(explicit) < 2 and focus.subjects:
        inherited, follow_up = list(focus.subjects[:1]), True
    unresolved = None if (explicit or inherited or mentions.ambiguous) else _unresolved(text)
    if unresolved is not None:
        return Interpretation(
            direct=(
                f"No customer, contact, lead or opportunity named '{unresolved}' is stored "
                "in this workspace. Check the spelling or search the CRM."
            ),
            trace={**trace, "intent": "named_record_not_found"},
        )
    trace["follow_up"] = follow_up
    scopes = explicit or inherited[:1]
    trace["scope"] = [
        {"kind": s.kind, "label": s.label, "source": s.source, "id": str(s.id)} for s in scopes
    ]
    if flags["summary"] and heads["lead"] and scopes and scopes[0].kind in {"contact", "lead"}:
        return None  # a named lead is summarized by the established lead summary
    if wants_task:
        return _task_request(db, organization_id, text, scopes, trace)
    if flags["why"] and not has_cue:
        return _explain_last(focus, scopes, trace)
    if flags["compare"]:
        return _compare(text, explicit, inherited, trace)
    if not (has_cue or entity_lookup or follow_up):
        return None
    stalled = stalled_threshold_days(db, organization_id) if flags["stalled"] else STALLED_DAYS
    result = _single_subject_plan(text, lowered, scopes, heads, flags, trace, stalled)
    if (
        result is not None
        and result.plan is not None
        and explicit
        and flags["summary"]
        and explicit[0].kind in {"company", "contact", "lead"}
        and result.plan.steps[0].tool_name != "customer_summary"
    ):
        # "Summarize X and its open deals": the profile first, then the filtered list.
        head = PlanStep(
            step_id="step-0",
            tool_name="customer_summary",
            arguments={"kind": explicit[0].kind, "query": str(explicit[0].id)},
        )
        result.plan = validate_plan(
            result.plan.model_copy(update={"steps": [head, *result.plan.steps][:8]})
        )
    return result


_NAMED = re.compile(
    r"\b(?:called|named)\s+(?:the\s+)?[\"']?([A-Za-z][\w&.\- ]{2,60}?)[\"']?\s*(?:\?|\.|$)"
)
_LOOKUP_NAME = re.compile(
    r"\b(?:summari[sz]e|tell me about|status of|overview of|what do we know about|"
    r"about|open the)\s+(?:the\s+)?([A-Z][\w&.\-]*(?:\s+[A-Z&][\w&.\-]*)*)"
)
_THE_NAME = re.compile(
    r"\bthe\s+([A-Z][\w&.\-]*(?:\s+[\w&.\-]+){0,4}?)\s+(?:deal|opportunity|lead|account)\b"
)


def _unresolved(text: str) -> str | None:
    """A proper name the user typed that matched no stored record."""

    for pattern in (_NAMED, _LOOKUP_NAME, _THE_NAME):
        match = pattern.search(text)
        if match:
            name = match.group(1).strip(" .?!")
            if name and name.casefold() not in {"this", "that", "it", "them", "our", "my"}:
                return name[:80]
    return None


def anaphoric_only(lowered: str) -> bool:
    """The question points back at something ("their", "those") with nothing to point at."""

    return bool(_ANAPHORA.search(lowered)) and not _GLOBAL.search(lowered)


def _explicit_scopes(
    db: Session,
    organization_id: uuid.UUID,
    mentions: Mentions,
    lowered: str,
    heads: dict[str, bool],
    flags: dict[str, bool],
) -> list[Scope] | None:
    """Scopes for explicitly named records; ``None`` means an ambiguity must be asked."""

    strong = [m for m in mentions.found if m.method != "leading_token"]
    weak = [m for m in mentions.found if m.method == "leading_token"]
    seeks_entity = bool(_ENTITY_CUE.search(lowered)) or any(heads.values()) or flags["summary"]
    if mentions.ambiguous and (seeks_entity or _FIELD_REQUEST.search(lowered)) and not strong:
        return None
    if mentions.ambiguous and not strong:
        return []
    chosen = strong or (weak if seeks_entity or _FIELD_REQUEST.search(lowered) else [])
    scopes: list[Scope] = []
    seen: set[uuid.UUID] = set()
    for mention in sorted(chosen, key=lambda m: (_PRECEDENCE[m.kind], m.start)):
        if mention.id in seen:
            continue
        seen.add(mention.id)
        scope = load_scope(db, organization_id, mention.kind, mention.id, "explicit")
        if scope is not None:
            scopes.append(scope)
    # Keep one scope per business subject: a lead mention already implies its company.
    if len(scopes) > 1 and not flags["compare"]:
        companies = [s for s in scopes if s.kind == "company"]
        others = [s for s in scopes if s.kind != "company"]
        if others and len({s.company_id for s in others}) <= 1:
            return others[:1]
        return (companies or others)[:3]
    return scopes[:3]


def _clarify_ambiguity(mentions: Mentions, text: str, trace: dict[str, Any]) -> Interpretation:
    item = mentions.ambiguous[0]
    names = ", ".join(sorted(label for _id, label in item.candidates))
    message = f"More than one {item.kind} matches '{item.text}': {names}. Which one do you mean?"
    return _clarification(message, text, "ambiguous_entity", trace)


def _clarification(message: str, text: str, intent: str, trace: dict[str, Any]) -> Interpretation:
    plan = ExecutionPlan(
        journey="business_clarify",
        clarification=message[:500],
        context={"pending_question": text[:300], "pending_intent": intent},
    )
    return Interpretation(plan=plan, trace={**trace, "intent": intent})


def _answer_pending(
    db: Session,
    organization_id: uuid.UUID,
    conversation_id: uuid.UUID,
    focus: Focus,
    chosen: list[Scope],
    context: ResolvedContext | None,
) -> Interpretation | None:
    """The user answered a clarification: re-ask the original question with that record."""

    question = focus.pending.get("pending_question", "")
    lowered = question.casefold()
    heads = {
        "opportunity": bool(_HEAD_OPP.search(lowered)),
        "lead": bool(_HEAD_LEAD.search(lowered)),
        "task": bool(_HEAD_TASK.search(lowered)),
        "company": bool(_HEAD_COMPANY.search(lowered)),
    }
    flags = {
        "overdue": bool(_OVERDUE.search(lowered)),
        "stalled": bool(_STALLED.search(lowered)),
        "unowned": bool(_UNOWNED.search(lowered)),
        "priority": bool(_PRIORITY.search(lowered)),
        "contact_first": bool(_CONTACT_FIRST.search(lowered)),
        "compare": False,
        "summary": True,
        "open": bool(_OPENISH.search(lowered)),
        "attention": bool(_ATTENTION.search(lowered)),
        "biggest": bool(_BIGGEST.search(lowered)),
        "why": False,
    }
    trace: dict[str, Any] = {"intent": "answered_clarification", "question": question}
    stalled = stalled_threshold_days(db, organization_id) if flags["stalled"] else STALLED_DAYS
    return _single_subject_plan(question, lowered, chosen[:1], heads, flags, trace, stalled)


def _steps(*calls: tuple[str, dict[str, Any]]) -> list[PlanStep]:
    return [
        PlanStep(step_id=f"step-{index}", tool_name=name, arguments=arguments)
        for index, (name, arguments) in enumerate(calls, start=1)
    ]


def _scope_args(scope: Scope | None) -> dict[str, Any]:
    """Tool filters for one subject. Ids come from re-read records, never from text."""

    if scope is None:
        return {}
    args: dict[str, Any] = {}
    if scope.company_id:
        args["company_id"] = str(scope.company_id)
    return args


def _plan(question: str, journey: str, calls: list[tuple[str, dict[str, Any]]]) -> ExecutionPlan:
    return validate_plan(
        ExecutionPlan(
            journey=journey,
            requested_information=question[:500],
            steps=_steps(*calls),
        )
    )


def _single_subject_plan(
    question: str,
    lowered: str,
    scopes: list[Scope],
    heads: dict[str, bool],
    flags: dict[str, bool],
    trace: dict[str, Any],
    stalled_days: int = STALLED_DAYS,
) -> Interpretation | None:
    scope = scopes[0] if scopes else None
    filters = _scope_args(scope)
    subject_args: dict[str, Any] = (
        {"lead_id": str(scope.lead_id)} if scope is not None and scope.lead_id else {}
    )
    if scope is not None and scope.kind == "contact" and scope.contact_id:
        subject_args = {"contact_id": str(scope.contact_id)}
    if scope is not None and scope.kind == "contact" and not scope.company_id:
        filters = {}
    open_only = flags["open"] or flags["stalled"]

    def done(journey: str, calls: list[tuple[str, dict[str, Any]]], intent: str) -> Interpretation:
        return Interpretation(
            plan=_plan(question, journey, calls), trace={**trace, "intent": intent}
        )

    if flags["contact_first"]:
        return done(
            "business_follow_ups",
            [
                ("list_tasks", {"overdue_only": True, **filters, **subject_args, "limit": 5}),
                ("list_leads", {"needs_attention": True, **filters, "limit": 5}),
            ],
            "contact_first",
        )
    if flags["stalled"] or (heads["opportunity"] and flags["stalled"]):
        return done(
            "business_stalled",
            [("list_opportunities", {"stalled_days": stalled_days, **filters})],
            "stalled_opportunities",
        )
    if flags["unowned"] and (heads["lead"] or not heads["opportunity"]):
        return done(
            "business_unowned_leads",
            [("list_leads", {"needs_attention": True, "unassigned_only": True, **filters})],
            "unassigned_leads",
        )
    if flags["overdue"] or (heads["task"] and not heads["opportunity"] and not heads["lead"]):
        return done(
            "business_tasks",
            [("list_tasks", {"overdue_only": flags["overdue"], **filters, **subject_args})],
            "tasks" if not flags["overdue"] else "overdue_tasks",
        )
    if flags["priority"] or (flags["biggest"] and scope is None and heads["opportunity"]):
        if heads["lead"] and not heads["opportunity"]:
            return done(
                "business_follow_ups",
                [("list_leads", {"needs_attention": True, **filters})],
                "lead_priorities",
            )
        return done(
            "business_prioritization",
            [("sales_prioritization", {"limit": 8, **filters})],
            "prioritization",
        )
    if heads["opportunity"]:
        if scope is not None and scope.kind == "opportunity":
            return done(
                "business_opportunity",
                [("list_opportunities", {"opportunity_id": str(scope.id)})],
                "opportunity_lookup",
            )
        return done(
            "business_pipeline",
            [("list_opportunities", {"open_only": open_only, **filters})],
            "pipeline",
        )
    if heads["lead"]:
        lead_filters: dict[str, Any] = {
            "needs_attention": flags["open"] or flags["attention"],
            **filters,
        }
        return done("business_leads", [("list_leads", lead_filters)], "leads")
    if scope is None:
        return None
    if scope.kind == "opportunity":
        return done(
            "business_opportunity",
            [("list_opportunities", {"opportunity_id": str(scope.id)})],
            "opportunity_lookup",
        )
    if scope.kind == "lead":
        return Interpretation(
            operation="summary", target_lead_id=scope.id, trace={**trace, "intent": "lead_summary"}
        )
    return done(
        "business_summary",
        [("customer_summary", {"kind": scope.kind, "query": str(scope.id)})],
        "record_summary",
    )


def _explain_last(
    focus: Focus, scopes: list[Scope], trace: dict[str, Any]
) -> Interpretation | None:
    """Explain a recommendation by recomputing it from current records, not from old text."""

    scope = scopes[0] if scopes else None
    args = _scope_args(scope)
    if "sales_prioritization" in focus.last_tools:
        plan = _plan(
            "Why was this recommended?",
            "business_prioritization",
            [("sales_prioritization", {"limit": 8, **args})],
        )
        return Interpretation(plan=plan, trace={**trace, "intent": "explain_recommendation"})
    if scope is not None:
        plan = _plan(
            "Explain the basis",
            "business_summary",
            [("customer_summary", {"kind": scope.kind, "query": str(scope.id)})],
        )
        return Interpretation(plan=plan, trace={**trace, "intent": "explain_recommendation"})
    return Interpretation(
        direct=(
            "I don't have a recommendation from earlier in this conversation to explain. "
            "Ask for one, for example which open opportunities to prioritize."
        ),
        trace={**trace, "intent": "nothing_to_explain"},
    )


def _compare(
    question: str,
    explicit: list[Scope],
    inherited: list[Scope],
    trace: dict[str, Any],
) -> Interpretation:
    companies: list[Scope] = []
    seen: set[uuid.UUID] = set()
    for scope in [*inherited[:1], *explicit]:
        if scope.company_id and scope.company_id not in seen:
            seen.add(scope.company_id)
            companies.append(scope)
    if len(companies) < 2:
        return _clarification(
            "Which two customers should I compare? Name both, for example "
            "'compare the open pipeline of Keystone Holdings and Southbank Holdings'.",
            question,
            "compare_needs_two",
            trace,
        )
    calls: list[tuple[str, dict[str, Any]]] = []
    for scope in companies[:2]:
        calls.append(("customer_summary", {"kind": scope.kind, "query": str(scope.id)}))
        calls.append(
            ("list_opportunities", {"open_only": True, "company_id": str(scope.company_id)})
        )
    plan = _plan(question, "business_compare_pipelines", calls)
    return Interpretation(plan=plan, trace={**trace, "intent": "compare_pipelines"})


def _task_request(
    db: Session,
    organization_id: uuid.UUID,
    question: str,
    scopes: list[Scope],
    trace: dict[str, Any],
) -> Interpretation:
    """Resolve the one lead a follow-up task attaches to, or ask which."""

    if not scopes:
        return _clarification(
            "Which customer or lead is the task for? Name it, or open the record first.",
            question,
            "task_needs_target",
            trace,
        )
    scope = scopes[0]
    if scope.kind == "lead":
        lead = db.scalar(
            select(Lead).where(
                Lead.id == scope.id,
                Lead.organization_id == organization_id,
                Lead.archived_at.is_(None),
            )
        )
        leads = [lead] if lead is not None else []
    else:
        conditions = [
            Lead.organization_id == organization_id,
            Lead.archived_at.is_(None),
            Lead.status.in_(ACTIVE_LEAD_STATUSES),
        ]
        if scope.kind == "contact" and scope.contact_id:
            conditions.append(Lead.contact_id == scope.contact_id)
        elif scope.company_id:
            conditions.append(Lead.company_id == scope.company_id)
        else:
            conditions.append(Lead.id.is_(None))
        leads = list(
            db.scalars(select(Lead).where(*conditions).order_by(Lead.updated_at.desc()).limit(6))
        )
    trace = {**trace, "intent": "propose_task"}
    if not leads:
        return Interpretation(
            direct=(
                f"{scope.label} has no active lead to attach a task to. I prepare follow-up "
                "tasks for leads; record or reopen a lead for this customer first."
            ),
            trace=trace,
        )
    if len(leads) > 1:
        titles = ", ".join(sorted(item.title for item in leads))
        return _clarification(
            f"{scope.label} has more than one active lead: {titles}. Which one is the task for?",
            question,
            "task_needs_lead",
            trace,
        )
    return Interpretation(task_lead=leads[0], operation="task", trace=trace)


def _summary_target(scope: Scope) -> tuple[str, uuid.UUID]:
    if scope.kind in {"company", "contact", "lead"}:
        return scope.kind, scope.id
    if scope.lead_id:
        return "lead", scope.lead_id
    return "company", scope.company_id or scope.id


def _knowledge_query(lowered: str, scopes: list[Scope]) -> str:
    names = {word for scope in scopes for word in re.findall(r"[a-z0-9]+", scope.label.casefold())}
    raw = re.findall(r"[a-z0-9][a-z0-9-]*", lowered.replace("'s", " "))
    words = [word for word in raw if word not in _QUERY_STOP and word not in names]
    return " ".join(dict.fromkeys(words))[:300]


def _request_text(db: Session, organization_id: uuid.UUID, scopes: list[Scope]) -> str | None:
    """The customer's own stored request (inquiry subject), read under the organization."""

    from app.domains.crm.models import Inquiry

    scope = scopes[0]
    clauses = []
    if scope.kind == "lead":
        clauses.append(Inquiry.lead_id == scope.id)
    if scope.company_id:
        clauses.append(Inquiry.company_id == scope.company_id)
    elif scope.kind == "company":
        clauses.append(Inquiry.company_id == scope.id)
    if not clauses:
        return None
    subjects = db.scalars(
        select(Inquiry.subject)
        .where(
            Inquiry.organization_id == organization_id,
            Inquiry.archived_at.is_(None),
            or_(*clauses),
        )
        .order_by(Inquiry.created_at.desc())
        .limit(2)
    ).all()
    text = "; ".join(item for item in subjects if item)
    return text[:300] or None


def _mixed_interpretation(
    db: Session,
    organization_id: uuid.UUID,
    conversation_id: uuid.UUID,
    text: str,
    lowered: str,
    context: ResolvedContext | None,
) -> Interpretation | None:
    """Policy vocabulary plus a customer in scope: stored records AND document passages.

    Pure document questions (no customer) return ``None`` and keep the established
    knowledge route. An explicit name always overrides a supplied reference.
    """

    trace: dict[str, Any] = {"intent": "mixed_investigation"}
    catalog = EntityCatalog(db, organization_id)
    mentions = find_mentions(db, organization_id, text, catalog=catalog)
    trace["mentions"] = mentions.diagnostics()
    heads = {"opportunity": False, "lead": False, "task": False, "company": False}
    flags = {"compare": bool(_COMPARE.search(lowered)), "summary": True}
    explicit = _explicit_scopes(db, organization_id, mentions, lowered, heads, flags)
    if explicit is None:
        return _clarify_ambiguity(mentions, text, trace)
    scopes: list[Scope] = list(explicit)
    if not scopes:
        if context and context.conflict:
            return _clarification(context.conflict, text, "context_conflict", trace)
        if context and context.scopes:
            scopes = list(context.scopes[:1])
        elif _THIS_RECORD.search(lowered):
            focus = load_focus(db, organization_id, conversation_id)
            if focus.subjects:
                scopes = list(focus.subjects[:1])
            elif focus.gone:
                return None
            else:
                return _clarification(
                    "Which customer do you mean? Name the company, contact or lead.",
                    text,
                    "reference_without_subject",
                    trace,
                )
    if not scopes:
        return None
    trace["scope"] = [
        {"kind": s.kind, "label": s.label, "source": s.source, "id": str(s.id)} for s in scopes
    ]
    calls: list[tuple[str, dict[str, Any]]] = []
    for scope in scopes[:3]:
        kind, record_id = _summary_target(scope)
        calls.append(("customer_summary", {"kind": kind, "query": str(record_id)}))
    if len(scopes) == 1 and (scopes[0].company_id or scopes[0].kind == "company"):
        company_id = scopes[0].company_id or scopes[0].id
        calls.append(("list_opportunities", {"company_id": str(company_id), "open_only": True}))
    query = _knowledge_query(lowered, scopes) or lowered[:300]
    calls.append(("search_knowledge", {"query": query}))
    request = None
    if _REQUEST_MATCH.search(lowered) and _MATCHES.search(lowered):
        request = _request_text(db, organization_id, scopes)
        if request:
            calls.append(("search_knowledge", {"query": request}))
    plan = _plan(text, "mixed_investigation", calls)
    plan.context = {"request_text": request or ""}
    return Interpretation(plan=plan, trace=trace)
