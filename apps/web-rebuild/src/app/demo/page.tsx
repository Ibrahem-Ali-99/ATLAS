import type { Metadata } from "next";

import { LaunchDemo } from "@/presentation/launch-demo";
import { ProductShot, SiteFrame } from "@/presentation/site-frame";

export const metadata: Metadata = {
  title: "Demo · ATLAS",
  description: "What a public ATLAS visitor can open, and what stays refused.",
};

const allowed = [
  "Overview, CRM, inbox, knowledge, the assistant, workflows, analytics, campaigns, and approvals for a fictional Harbor & Co. organization.",
  "A new company, a knowledge note inside the visitor allowance, and an assistant question inside the reply budget.",
  "Rejecting a prepared customer message, and approving a prepared note that only changes a lead record.",
];

const refused = [
  "Live email, live campaigns, live WhatsApp, Google Calendar connect, n8n, billing checkout, invitations, and webhook keys.",
  "Executing a customer message or a new appointment. The API returns a refusal and does not stage the send.",
  "The administrator password, the staff password, the private Harbor review database, and any other organization's rows.",
  "Public language-model inference. Visitor document search uses the deterministic stand-in.",
];

export default function DemoPage() {
  return (
    <SiteFrame>
      <article className="site-prose">
        <p className="site-kicker">Interactive demo</p>
        <h1>One live visitor workspace. Three documented industry journeys.</h1>
        <p>
          Launch creates a short-lived Harbor & Co. organization, sets an HttpOnly cookie, and opens the workspace.
          The organization expires after 45 minutes. Restart replaces it. This is the complete interactive visitor
          experience. Professional Services, Real Estate, and Digital Agency packs are demonstrated below from
          stored qualification screenshots so the visitor path does not provision extra workspaces.
        </p>
        <div className="site-actions">
          <LaunchDemo label="Launch interactive demo" />
          <a className="site-button-secondary" href="/case-study">Read the case study</a>
        </div>

        <h2 id="professional-services">Professional Services</h2>
        <p>
          Consultation inquiry, qualification, proposal pipeline, follow-up or onboarding automation, and an
          approval-controlled internal task. The interactive visitor workspace is a general Harbor desk; the
          Professional Services pack is the same product with a different pipeline and fields.
        </p>

        <h2 id="real-estate">Real Estate</h2>
        <p>
          Property inquiry, buyer or tenant preferences, qualification, an internal viewing-coordination task,
          opportunity progression, and dashboard metrics from stored rows. A viewing-coordination task is not a
          confirmed calendar booking.
        </p>
        <ProductShot
          src="/portfolio/industry-real-estate-pipeline.png"
          alt="Real Estate opportunity pipeline in ATLAS."
          label="Real Estate · Pipeline"
          caption="Stages include viewing scheduled and offer negotiation. Won means the opportunity closed, not that a legal sale completed."
        />

        <h2 id="digital-agency">Digital Agency</h2>
        <p>
          Project inquiry, requirements and budget, proposal pipeline, approved client onboarding, a persisted
          internal task, and operational insights. Winning an opportunity is not project delivery.
        </p>
        <ProductShot
          src="/portfolio/industry-digital-agency-pipeline.png"
          alt="Digital Agency opportunity pipeline in ATLAS."
          label="Digital Agency · Pipeline"
          caption="Proposal sent is an opportunity stage. Onboarding work waits for human approval."
        />

        <h2>What you can do in the live visitor session</h2>
        <ul>
          {allowed.map((item) => <li key={item}>{item}</li>)}
        </ul>

        <h2>What stays closed</h2>
        <ul>
          {refused.map((item) => <li key={item}>{item}</li>)}
        </ul>

        <h2>Limits on one session</h2>
        <ul>
          <li>400 requests, 12 assistant replies, 3 uploaded documents, and 500 KB of knowledge files.</li>
          <li>Prepared demonstration files do not count toward that allowance. A file you upload does.</li>
          <li>At most 40 visitor organizations exist at once. Cleanup only deletes organizations whose slug starts with <code>harbor-visitor-</code>.</li>
        </ul>
      </article>
    </SiteFrame>
  );
}
