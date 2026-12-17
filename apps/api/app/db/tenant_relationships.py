"""References between tenant-owned tables, and a read-only check of the stored rows."""

from __future__ import annotations

from sqlalchemy import Connection, text

# (child table, child column, parent table). Both tables carry organization_id.
TENANT_RELATIONSHIPS: tuple[tuple[str, str, str], ...] = (
    ("agent_events", "run_id", "agent_runs"),
    ("agent_runs", "inquiry_id", "inquiries"),
    ("approvals", "automation_run_id", "automation_studio_runs"),
    ("approvals", "run_id", "agent_runs"),
    ("assistant_execution_steps", "execution_id", "assistant_executions"),
    ("assistant_executions", "assistant_message_id", "messages"),
    ("assistant_executions", "conversation_id", "conversations"),
    ("assistant_executions", "user_message_id", "messages"),
    ("assistant_proposals", "approval_id", "approvals"),
    ("assistant_proposals", "conversation_id", "conversations"),
    ("assistant_proposals", "message_id", "messages"),
    ("assistant_proposals", "run_id", "agent_runs"),
    ("assistant_proposals", "task_id", "workflow_tasks"),
    ("automation_studio_runs", "version_id", "automation_studio_versions"),
    ("automation_studio_runs", "workflow_id", "automation_studio_workflows"),
    ("automation_studio_steps", "run_id", "automation_studio_runs"),
    ("automation_studio_versions", "workflow_id", "automation_studio_workflows"),
    ("calendar_bookings", "intent_id", "execution_intents"),
    ("calendar_bookings", "lead_id", "leads"),
    ("campaigns", "segment_id", "customer_segments"),
    ("chunks", "document_id", "documents"),
    ("contacts", "company_id", "companies"),
    ("conversation_summaries", "conversation_id", "conversations"),
    ("conversation_summaries", "through_message_id", "messages"),
    ("crm_field_values", "definition_id", "crm_field_definitions"),
    ("email_messages", "conversation_id", "inbox_conversations"),
    ("email_messages", "intent_id", "execution_intents"),
    ("email_messages", "lead_id", "leads"),
    ("embedding_reindex_vectors", "chunk_id", "chunks"),
    ("execution_attempts", "intent_id", "execution_intents"),
    ("execution_attempts", "workflow_run_id", "workflow_runs"),
    ("execution_intents", "approval_id", "approvals"),
    ("inbox_conversations", "contact_id", "contacts"),
    ("inbox_conversations", "lead_id", "leads"),
    ("inbox_messages", "conversation_id", "inbox_conversations"),
    ("ingestion_jobs", "document_id", "documents"),
    ("inquiries", "company_id", "companies"),
    ("inquiries", "lead_id", "leads"),
    ("intelligence_insight_events", "insight_id", "intelligence_insights"),
    ("interactions", "lead_id", "leads"),
    ("knowledge_evaluation_runs", "question_id", "knowledge_evaluation_questions"),
    ("lead_predictions", "lead_id", "leads"),
    ("leads", "company_id", "companies"),
    ("leads", "contact_id", "contacts"),
    ("marketing_consents", "contact_id", "contacts"),
    ("message_sources", "message_id", "messages"),
    ("messages", "conversation_id", "conversations"),
    ("opportunities", "company_id", "companies"),
    ("opportunities", "contact_id", "contacts"),
    ("opportunities", "lead_id", "leads"),
    ("webhook_events", "key_id", "webhook_keys"),
    ("workflow_runs", "agent_run_id", "agent_runs"),
    ("workflow_runs", "lead_id", "leads"),
    ("workflow_tasks", "contact_id", "contacts"),
    ("workflow_tasks", "lead_id", "leads"),
    ("workflow_tasks", "opportunity_id", "opportunities"),
    ("workflow_tasks", "workflow_run_id", "workflow_runs"),
)


def cross_tenant_violations(connection: Connection) -> dict[str, int]:
    """Count stored references that cross organizations. Reads only."""

    found: dict[str, int] = {}
    for child, column, parent in TENANT_RELATIONSHIPS:
        # Identifiers come from the constant above, never from input.
        count = connection.execute(
            text(
                f"SELECT count(*) FROM {child} c JOIN {parent} p ON p.id = c.{column} "  # noqa: S608
                "WHERE c.organization_id IS DISTINCT FROM p.organization_id"
            )
        ).scalar_one()
        if count:
            found[f"{child}.{column}"] = int(count)
    return found
