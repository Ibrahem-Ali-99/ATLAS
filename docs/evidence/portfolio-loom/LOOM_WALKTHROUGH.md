# ATLAS portfolio Loom walkthrough (3–5 minutes)

**Production (published):** [https://ibrahem-ali-99.github.io/ATLAS/](https://ibrahem-ali-99.github.io/ATLAS/)

| Page | URL |
|------|-----|
| Marketing site | https://ibrahem-ali-99.github.io/ATLAS/site/ |
| Demo overview | https://ibrahem-ali-99.github.io/ATLAS/demo/ |
| Case study | https://ibrahem-ali-99.github.io/ATLAS/case-study/ |
| Interactive workspace | https://ibrahem-ali-99.github.io/ATLAS/workspace/ |

**Deployed with:** merge commit `4de2b19` (PR #9, 2026-12-10). Screenshots in this folder were captured from that production build.

**Scenario:** Summit Lane Group operations — a Harborline Holdings expansion inquiry needs a **grounded policy answer**, **governed agent follow-through**, **workflow handoff**, and **human approval** before anything external happens.

**Open:** [Demo overview](https://ibrahem-ali-99.github.io/ATLAS/demo/) → **Open interactive showcase**, or go directly to the [workspace](https://ibrahem-ali-99.github.io/ATLAS/workspace/). Default appearance is **dark** for new visitors; use the header theme control if you prefer light or system.

**Disclosure (once):** Expand **About this demo** on the **Demo workspace** banner — pre-recorded responses on this site; approvals update this browser session only.

Screenshots for each beat live in this folder (`docs/evidence/portfolio-loom/`).

---

## 1. Frame the business question (0:00–0:30)

**Screen:** Overview — `01-overview.png`

**Say:** Harborline Holdings asked about bonded storage and timing. Metrics, pipeline, and **1 pending approval** are already on the overview.

**Show:** Command rail → **Assistant**; note **Approvals (1)** in the sidebar.

---

## 2. Grounded answer with citations (0:30–1:20)

**Navigation:** **Assistant** → conversation **Cold-chain policy**

**Ask (or open thread):** “What does our warehouse policy require for cold-chain handling?”

**Expect:** Answer citing **chilled bays with temperature logging** and onboarding timelines; **Sources** / citation chips; expandable **tool steps**.

**Screenshot:** `02-assistant-cold-chain.png`

**Optional:** Open a citation in **Context** to show the knowledge passage.

---

## 3. Agent execution and approval checkpoint (1:20–2:05)

**Navigation:** **Agent Runs** (first run selected; detail drawer open)

**Expect:** Timeline (classify → retrieve → qualify → propose → **await approval**); linked inquiry **Harborline expansion**; proposals for lead update, response draft, and appointment.

**Screenshot:** `03-agent-run.png`

**Say:** The agent proposes; it does not approve itself.

---

## 4. Automation Studio — durable workflow (2:05–2:45)

**Navigation:** **Automation Studio** → **Run monitor** → select a **succeeded** handoff run

**Expect:** Step list with success and an **approval-rejection** example available in the run list (switch runs if needed). Canvas shows the published graph.

**Screenshot:** `04-automation-studio.png`

---

## 5. Human approval gate (2:45–3:20)

**Navigation:** **Approvals**

**Expect:** Pending **Create task** for Harborline expansion; inspect payload; mention **Approve** / **Reject** (demo session updates counts locally).

**Screenshot:** `05-approvals.png`

---

## 6. Business outcome in CRM (3:20–3:50)

**Navigation:** **CRM** → **Companies**

**Expect:** Summit Lane accounts (e.g. Harborline Holdings, Atlas Co.); open a company for contacts, leads, and opportunities.

**Screenshot:** `06-crm.png`

**Optional 10s:** **Knowledge** — open a warehouse / policy document (`07-knowledge.png`).

---

## 7. Close — intelligence, not hype (3:50–4:30)

**Navigation:** **Intelligence**

**Expect:** Active conditions (unassigned leads, overdue tasks) driven from stored records.

**Screenshot:** `08-intelligence.png`

**Outro:** “Engineering evidence — retrieval tables and limits — is on **Case study**; this demo is Summit Lane sample data on a hosted snapshot.”

---

## Fallback sequence (if something fails to load)

1. **Reset demonstration** on the workspace banner, then reload.
2. Skip live typing — use **Cold-chain policy** from Assistant history only.
3. **Approvals** → **CRM** → **Knowledge** if Agent Runs drawer will not close (close **Close run details** in the drawer header first).
4. Link to **Case study** for verified metrics if the workspace cannot be opened.

---

## Screenshot index

| File | Route |
|------|--------|
| `01-overview.png` | Workspace overview |
| `02-assistant-cold-chain.png` | Assistant · Cold-chain policy |
| `03-agent-run.png` | Agent Runs · inquiry timeline |
| `04-automation-studio.png` | Automation Studio · run detail |
| `05-approvals.png` | Approvals |
| `06-crm.png` | CRM · Companies |
| `07-knowledge.png` | Knowledge · document inspector |
| `08-intelligence.png` | Intelligence |

Full desktop/mobile acceptance set: `docs/evidence/visual-acceptance/` (includes **Monitoring** as `12-monitoring.png`).