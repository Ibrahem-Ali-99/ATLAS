# ATLAS 2.0 showcase recording plan

This is a recording plan for a 90–120 second portfolio video. No video was recorded for this release. The previous showcase is unchanged. Record only after the owner reviews `atlas-2.0.0-rc.1`.

Use the canonical client, a fictional workspace with persisted CRM rows, deterministic or explicitly private providers, and sandbox billing. Do not show credentials, personal data, or an empty serial-test workspace as the product.

## Narration draft

ATLAS is a business workspace for teams that need customer context, evidence, and a controlled next step in one place. An inquiry lands against the right company. The Assistant answers from the workspace's documents and CRM records, and it shows the evidence it used. The Intelligence Center flags operational issues already present in the data, such as a follow-up that has slipped. Automation Studio turns that work into a visual workflow that actually runs. A consequential change waits for a person to approve the exact action. The same product can be configured for professional services, real estate, or a digital agency without becoming a different application. Administration, entitlements, and the technical boundary stay visible: the model can investigate, and a person still decides what gets written or sent.

## Shot list

| Time | Shot | Required state | Evidence |
| --- | --- | --- | --- |
| 0:00–0:08 | Product landing | Public site at `/site` | `docs/evidence/stage-6/01-product-landing.png` |
| 0:08–0:18 | Workspace overview | Signed in to a fictional workspace with records | `docs/evidence/stage-6/02-workspace-overview.png` |
| 0:18–0:30 | CRM pipeline | Opportunities with fictional titles visible | `docs/evidence/stage-6/03-crm-pipeline.png` |
| 0:30–0:45 | Assistant with evidence | A completed grounded reply, not a loading state | `docs/evidence/stage-6/04-assistant-evidence.png` |
| 0:45–0:55 | Intelligence Center | At least one persisted insight card | `docs/evidence/stage-6/05-intelligence-center.png` |
| 0:55–1:10 | Automation Studio | Template canvas with the node registry | `docs/evidence/stage-6/06-automation-studio.png` |
| 1:10–1:22 | Execution inspector | A succeeded internal run and the step inspector | `docs/evidence/stage-6/07-execution-inspector.png` |
| 1:22–1:32 | Industry configuration | Settings showing the industry catalog | `docs/evidence/stage-6/08-industry-configuration.png` |
| 1:32–1:42 | Sandbox billing | Billing page labeled sandbox | `docs/evidence/stage-6/09-billing-usage.png` |
| 1:42–1:55 | Case study close | Architecture and limitation language visible | `docs/evidence/stage-6/10-case-study.png` |

## Recording instructions

1. Start the release with `.\scripts\start-dev.ps1` and a fictional seed. Confirm the API ready check before recording.
2. Use a 1440 by 900 desktop viewport. Hide unrelated applications and notifications.
3. Capture the populated fictional workspace, not the empty serial Playwright organization.
4. If the Assistant is on the deterministic provider, say so. Do not call that reply live model performance.
5. Keep billing on the sandbox page. Do not open a live checkout.
6. Stop at about two minutes. The case-study limitations stay in the close.

## Still required before publication

Owner review of the release candidate, a separate decision to record, and a separate decision to publish. This plan does not authorize either one.
