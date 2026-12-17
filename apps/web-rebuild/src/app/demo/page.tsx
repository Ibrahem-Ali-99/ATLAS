import Link from "next/link";
import type { Metadata } from "next";

import { LaunchDemo } from "@/presentation/launch-demo";
import { ProductShot, SiteFrame } from "@/presentation/site-frame";

export const metadata: Metadata = {
  title: "Demo · ATLAS",
  description: "Interactive demonstration of ATLAS capabilities and industry packs.",
};

const allowed = [
  "Overview, CRM, inbox, knowledge, the assistant, workflows, analytics, campaigns, and approvals for the Summit Lane demo workspace.",
  "Exploring guided assistant examples with citations, agent runs, automation studio, and human approvals.",
  "Rejecting or approving prepared actions to see how governance updates pending work in the workspace.",
];

const refused = [
  "Live email, live campaigns, live WhatsApp, Google Calendar connect, n8n, billing checkout, invitations, and webhook keys.",
  "Executing a customer message or scheduling a live appointment without the full self-hosted stack.",
  "Credentials, private review databases, and rows belonging to other organizations.",
];

export default function DemoPage() {
  return (
    <SiteFrame>
      <article className="site-prose">
        <p className="site-kicker">Interactive demonstration</p>
        <h1>Explore ATLAS on Summit Lane.</h1>
        <p>
          <strong>Open interactive showcase</strong> loads the Summit Lane Group demo workspace—CRM, knowledge,
          assistant, automation, and approvals in one story. Use <strong>About this demo</strong> in the banner for
          what is pre-recorded on hosted pages versus available when you self-host. Industry pack sections below use
          stored qualification screenshots; the interactive desk uses the General Business pack.
        </p>
        <div className="site-actions">
          <LaunchDemo label="Open interactive showcase" />
          <Link className="site-button-secondary" href="/case-study">Read the case study</Link>
        </div>

        <h2 id="professional-services">Professional Services</h2>
        <p>
          Consultation inquiry, qualification, proposal pipeline, follow-up or onboarding automation, and an
          approval-controlled internal task. The interactive visitor workspace is a general operations desk; the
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

        <h2>Recommended walkthrough</h2>
        <ol>
          <li>Workspace overview — priorities, metrics, and the command rail into key modules.</li>
          <li>Assistant — cold-chain policy example with citations and tool steps.</li>
          <li>Agent runs — inquiry processing with an approval checkpoint.</li>
          <li>Automation Studio — successful handoff workflow and a rejection path.</li>
          <li>Approvals — review payloads before external effects.</li>
          <li>CRM and Knowledge — companies, leads, and document inspection.</li>
          <li>Intelligence — operational conditions surfaced from stored records.</li>
        </ol>

        <h2>What you can do in the demo workspace</h2>
        <ul>
          {allowed.map((item) => <li key={item}>{item}</li>)}
        </ul>

        <h2>What stays closed on the hosted site</h2>
        <ul>
          {refused.map((item) => <li key={item}>{item}</li>)}
        </ul>

        <h2>Self-hosted visitor sessions</h2>
        <ul>
          <li>When you run the API locally, a short-lived Harbor visitor organization can be provisioned with session limits (see <code>docs/portfolio-deployment.md</code>).</li>
          <li>Prepared demonstration files do not count toward upload allowances; files you upload do.</li>
        </ul>
      </article>
    </SiteFrame>
  );
}