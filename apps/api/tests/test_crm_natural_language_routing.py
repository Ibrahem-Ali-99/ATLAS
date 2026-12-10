"""Natural-language CRM routing without hardcoded acceptance answers."""

from app.domains.assistant.execution_plan import plan_structured_request
from app.domains.assistant.planner import plan_request


def _tool_names(question: str, history: list[tuple[str, str]] | None = None) -> list[str]:
    structured = plan_structured_request(question, history or [])
    if structured is not None and structured.steps:
        return [step.tool_name for step in structured.steps]
    decision = plan_request(question, history or [])
    return [name for name, _arguments in decision.tools]


def test_follow_up_queue_routes_to_attention_work() -> None:
    tools = _tool_names("Who should I follow up with today?")
    assert "list_tasks" in tools or "list_leads" in tools or "sales_prioritization" in tools
    assert "search_knowledge" not in tools


def test_neglected_prospects_route_to_sales_prioritization() -> None:
    assert "sales_prioritization" in _tool_names("Are we neglecting any valuable prospects?")


def test_unanswered_inquiries_route_to_inbox() -> None:
    tools = _tool_names("Which customer inquiries are still unanswered?")
    assert "search_inbox" in tools
    assert "list_companies" not in tools


def test_account_activity_routes_to_customer_summary() -> None:
    tools = _tool_names("What has happened with Beacon Holdings recently?")
    assert "customer_summary" in tools or "resolve_entity" in tools


def test_task_proposal_from_discussed_customer() -> None:
    history = [
        ("user", "Tell me about Harbor Freight Solutions."),
        ("assistant", "Harbor Freight Solutions is an active customer account."),
    ]
    tools = _tool_names(
        "Create a follow-up task for the customer we just discussed.",
        history,
    )
    assert "propose_task" in tools


def test_closing_deals_and_priorities_prefer_opportunities_or_sales() -> None:
    closing = _tool_names("What deals are closest to closing?")
    assert "list_opportunities" in closing or "sales_prioritization" in closing
    prioritize = _tool_names("What should our sales team prioritize this week?")
    assert "sales_prioritization" in prioritize
