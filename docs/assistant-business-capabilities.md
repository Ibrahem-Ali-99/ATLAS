# Assistant business capabilities

Type `/business` in Assistant to see the available commands. These commands select a fixed business procedure. Ordinary questions still use the existing Assistant routes and can be evaluated separately.

| Command | Required information | Completion and output |
| --- | --- | --- |
| `/business customer <name or ID>` | One stored company, contact, or lead | Resolves the record and lists bounded related inquiries, opportunities, and tasks. Ties ask for clarification. |
| `/business lead <title or ID>` | One stored lead | Reports its stored status, owner, and contact. Empty assignments are displayed as unassigned. |
| `/business unassigned` | None | Lists up to eight qualified leads with an empty owner field. |
| `/business priorities` | None | Ranks up to eight opportunities using the existing stored value, probability, close-date, and overdue-task signals. |
| `/business compare <title or ID> \| <title or ID>` | Two distinct stored opportunities | Returns each stage and amount in its stored currency. It does not convert amounts across currencies. |
| `/business research <question>` | A question about workspace documents | Uses scoped retrieval, verifies the answer and cites supporting sources. Separate independent questions with a semicolon. Missing or conflicting evidence can produce a partial answer or abstention. |
| `/business failures [workflow name]` | Optional stored workflow type/name filter | Investigates recent stored failures and distinguishes a recorded cause from an unknown cause. |
| `/business analytics` | None | Returns the default 30-day analytics and deterministic pipeline totals grouped by currency and stage. It states when the workspace has no opportunities, when every stored opportunity is archived, when eligible opportunities are valued at zero, and when some have no recorded value. A failed lookup reports no totals. |
| `/business follow-ups` | Eligible opportunities linked to stored leads | Prepares bounded follow-up task drafts using the existing opportunity criteria. It does not create tasks. |
| `/business appointment <lead title or ID>` | A stored lead with an inquiry | Prepares an appointment draft. A time and approval are required before booking. |
| `/business response <lead title or ID>` | A stored lead with an inquiry and a usable contact/channel | Prepares a customer response draft. Missing recipients or channels prevent drafting. |

Assistant workspace permissions apply. Record and evidence reads stay within the active organization. Drafts still require the existing confirmation and approval process. These commands do not send a message, book a meeting, or create a task directly.

## Typed tool inventory

- Entity and CRM reads use `resolve_entity`, `customer_summary`, `get_lead`, `list_companies`, `list_contacts`, `list_leads`, `list_members`, `list_opportunities`, `list_tasks`, and `search_inbox`.
- Analysis uses `sales_prioritization`, `business_analytics`, `structured_business_analytics` and `workflow_investigation`.
- Workspace evidence and operations status use `search_knowledge`, `check_availability`, `provider_health` and `list_workflow_runs`.
- Approval-controlled preparation uses `draft_customer_message`, `propose_follow_up`, `propose_appointment`, `propose_task` and `prepare_follow_up_tasks`.

## Structured interpretation and conversation context

CRM questions are interpreted deterministically before the legacy routing. The interpreter names the records in the sentence (ids, exact and suffix-normalized names, distinctive leading tokens), decides the head (opportunities, leads, tasks, companies) and the constraints (open, overdue, stalled for 30 days, unowned, priority), and builds a validated plan over the typed tools above. Ambiguous names produce a clarification instead of a guess; unknown names are reported as not stored. Nothing is resolved across organizations.

Follow-ups inherit only the previous turn's subject record, re-read from the database on every turn. Filters are never inherited, an explicit new entity replaces the old subject, and an archived subject is reported as no longer available. Questions that point back at nothing ask which customer is meant.

Message requests accept an optional `context` list of `{type, id}` references (company, contact, lead, opportunity, inquiry, inbox_conversation, at most 5). The server validates each against the caller's organization and loads the records itself; a foreign, missing or archived record returns 404 `context_not_found`, an inquiry or conversation with no linked record returns 422 `context_unlinked`, and conflicting references are clarified. Requests without `context` behave as before.

## Mixed CRM and knowledge questions (Phase 3.2)

"Which onboarding requirements apply to Aldwych Foods?" combines the current CRM profile with
authorized document passages. The answer separates stored facts, documented statements, missing
information, observations and a rule-based next step. It does not convert currencies, calculate
prices, or give legal, financial or contractual conclusions.
