import type { Metadata } from "next";

import { SiteFrame } from "@/presentation/site-frame";

export const metadata: Metadata = {
  title: "Engineering evidence · ATLAS",
  description:
    "How Summit Lane Logistics uses ATLAS: tenant-scoped retrieval, governed agent actions, durable workflows, and human approvals before external effects.",
};

const measures = [
  ["Recall@5", "0.9286", "0.8056", "0.85"],
  ["Abstention accuracy", "0.8000", "1.0000", "0.90"],
  ["Factual correctness", "0.7143", "0.5000", "0.85"],
  ["Citation correctness", "0.7273", "0.7222", "—"],
  ["Mean retrieval latency", "10.81 ms", "11.62 ms", "—"],
];

const achievements = [
  "Public showcase: 56 recorded API responses with manifest SHA validation; 26/26 Playwright showcase tests and 67/67 frontend unit tests (see docs/evidence/experience-recovery-qualification.md)",
  "Experience recovery: Overview-aligned module shell across the signed-in desk, including Automation Studio and showcase banners",
  "Assistant business tools: 23 typed tools in app/domains/assistant/tools.py",
  "Business capability evaluation pack: 154 frozen cases in evaluation/business-capabilities/",
  "API pytest collection: 1,057 tests across 135 modules in apps/api/tests (see release verification for executed counts)",
  "Database migrations: 68 revisions through 20261216_0068",
  "Plover Dock final Recall@5: 92.86% (45 questions; hash embeddings; target 85%)",
  "Orry Beacon fresh Recall@5: 80.56% (26 questions scored afterward)",
];

export default function CaseStudyPage() {
  return (
    <SiteFrame>
      <article className="site-prose site-case-study">
        <p className="site-kicker">Engineering evidence</p>
        <h1>Summit Lane Logistics — governed operations on a fictional demo tenant.</h1>
        <p>
          Summit Lane is the fictional warehouse and logistics tenant in the public showcase. The business problem is familiar: inquiries arrive in multiple channels, facts live in documents and CRM rows, and consequential actions must wait for a person. ATLAS keeps one organization&apos;s data away from another, retrieves with citations, and stops before email, booking, or CRM writes without approval.
        </p>

        <h2>Business problem</h2>
        <p>
          Operators need a single workspace for inbox, CRM, knowledge, and automation without mixing tenants. Drafts must cite stored passages. Agents may propose lead updates, replies, and tasks, but external delivery and CRM mutations require an administrator decision bound to the stored payload.
        </p>

        <h2>Implemented solution</h2>
        <ul>
          <li>Identity with Argon2, HttpOnly sessions, CSRF, roles, and tenant-scoped API routes.</li>
          <li>CRM, inbox, knowledge ingestion, assistant with citations or stored refusal, inquiry agent runs, visual workflows, campaigns, billing, and industry packs.</li>
          <li>Public portfolio client in apps/web-rebuild; screenshots are viewport captures of the same UI reading demonstration data—not a separate mock front end.</li>
          <li>Hosted assistant examples use pre-recorded responses; demonstration answers that were aligned to citations are labeled in the conversation UI.</li>
        </ul>

        <h2>Architecture</h2>
        <ol className="site-flow">
          <li>Browser (Next.js showcase client)</li>
          <li>FastAPI modular monolith</li>
          <li>PostgreSQL + pgvector</li>
          <li>Optional n8n webhook (empty on public demo)</li>
        </ol>
        <p>
          LangGraph coordinates inquiry processing. Domain services own business rules. A read-only MCP process supplies scoped CRM and knowledge context. Ingestion, workflow recovery, and public inference budgets run inside the API process.
        </p>

        <h2>Verified engineering achievements</h2>
        <p>
          Figures below are committed in documentation and evaluation artifacts. They are engineering measurements, not commercial SLAs. An informal 97.3% hybrid Recall@5 claim is unsupported in this repository; see docs/evidence/recall-benchmark-investigation.md.
        </p>
        <ul>
          {achievements.map((item) => (
            <li key={item}>{item}</li>
          ))}
        </ul>

        <h2>Agent orchestration</h2>
        <p>
          An inquiry run classifies the message, calls read-only tools (search_company_knowledge, find_contact, get_lead), then stores proposals for lead updates, reply drafts, and appointments before pausing. The model has no approval tool. Lead writes and executed approvals commit in one transaction; customer responses and appointments use durable execution intents with idempotency keys and reconciliation on failure.
        </p>

        <h2>Retrieval evaluations</h2>
        <p>
          Recorded 26 November 2026 after the answerable stage froze. Questions were not edited to raise scores. Neither evaluation corpus is Summit Lane. Both runs used hash embeddings and PostgreSQL full text on a disposable database with rollback. Ranked metrics use K = 5.
        </p>
        <div className="site-table-wrap">
          <table className="site-table">
            <caption className="sr-only">Plover Dock and Orry Beacon retrieval measures</caption>
            <thead>
              <tr>
                <th scope="col">Measure</th>
                <th scope="col">Plover Dock</th>
                <th scope="col">Orry Beacon</th>
                <th scope="col">Target</th>
              </tr>
            </thead>
            <tbody>
              {measures.map((row) => (
                <tr key={row[0]}>
                  {row.map((cell) => (
                    <td key={cell}>{cell}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <h2>Workflow durability</h2>
        <p>
          Automation Studio publishes immutable versions and records durable runs with step history, retries, and approval bindings. Visual definitions evaluate conditions, store the selected branch before approval, and refuse manual reuse across different records. n8n receives a signed webhook only after the approval point when configured.
        </p>

        <h2>Human approvals</h2>
        <p>
          Administrators approve or reject proposed actions. Execute applies the stored payload or does nothing if it changed. On the hosted demo workspace, approve and reject update the in-browser session without persisting CRM writes to a live backend.
        </p>

        <h2>Tenant isolation</h2>
        <p>
          Sessions identify the user; memberships scope organization access. Retrieval, CRM, knowledge, assistant, agent, and approval routes require membership. Approving consequential actions requires admin. Visitor organizations use isolated slugs and cannot trigger live side effects on the public demo stack.
        </p>

        <h2>Supporting evidence and limitations</h2>
        <details className="site-disclosure">
          <summary>Public inference gates and rate limits</summary>
          <p>
            ATLAS_PUBLIC_INFERENCE_ENABLED defaults to off. When enabled for visitor paths, replies are rate-limited, input is screened, and paid keys are refused on the portfolio stack. Login and demo launch limits are per process and not shared across containers.
          </p>
        </details>
        <details className="site-disclosure">
          <summary>What this page is not</summary>
          <p>
            Not a penetration test, compliance certificate, or customer testimonial. Exactly-once delivery to SMTP or n8n is not promised. Direct Google Calendar edits are not imported. Historical Stage 5 qualification counts remain in release verification artifacts; unrestricted intelligence targets are still unmet for some measures.
          </p>
        </details>
      </article>
    </SiteFrame>
  );
}