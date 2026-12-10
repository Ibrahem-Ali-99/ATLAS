import type { Metadata } from "next";
import Image from "next/image";

import { LaunchDemo } from "@/presentation/launch-demo";
import { ProductShot, SiteFrame } from "@/presentation/site-frame";
import { ShowcaseScenarioGuide } from "@/showcase/scenario-guide";

export const metadata: Metadata = {
  title: "ATLAS — intelligent operations workspace",
  description:
    "ATLAS is an independently developed operations workspace: CRM, knowledge, AI-assisted investigation, visual workflows, and human approval across configurable industry packs.",
};

const capabilities = [
  ["01", "One customer record", "Companies, conversations, documents, and follow-up stay on the same organization."],
  ["02", "An answer with a source", "The assistant reads that organization's files and CRM, and keeps the passage it used."],
  ["03", "A person still decides", "A reply, a booking, or a CRM change waits until an administrator approves the stored proposal."],
  ["04", "Work you can see", "Agent runs record the tools, the records, and where a run paused."],
  ["05", "Automation with a trail", "A workflow shows the matching path and the otherwise path, then stores which one ran."],
  ["06", "Numbers from the rows", "Overview and analytics count what is already stored. Currencies are not added together."],
];

export default function SitePage() {
  return (
    <SiteFrame>
      <div className="site-landing">
      <div className="site-wrap site-hero site-hero-product-first">
        <div className="site-hero-copy">
          <p className="site-kicker">ATLAS operations workspace</p>
          <h1>AI agents for business operations.</h1>
          <p className="site-lede site-hero-subhead">
            Grounded answers, durable workflows, and human approval in one workspace—so operations teams
            can investigate, draft, and act without losing source context.
          </p>
          <div className="site-actions">
            <LaunchDemo label="Open interactive showcase" />
            <a className="site-button-secondary" href="/case-study">Engineering evidence</a>
          </div>
          <details className="site-disclosure">
            <summary>About this static showcase</summary>
            <p>
              This public site replays recorded Summit Lane CRM, knowledge, assistant, and workflow
              responses from a static fixture—no live inference or outbound actions on GitHub Pages.
              The primary assistant demo uses curated replay labels where the original recording was
              incomplete; other modules show fixture-backed rows or an explicit empty state when no
              recording exists. Simulated approvals and workflow runs update browser state only.
              Clone the repository to run the full API, providers, and tenant isolation locally.
            </p>
          </details>
          <dl className="site-evidence-strip" aria-label="Verified engineering metrics">
            <div>
              <dt>Business tools</dt>
              <dd>23</dd>
            </div>
            <div>
              <dt>Evaluation cases</dt>
              <dd>154</dd>
            </div>
            <div>
              <dt>API tests</dt>
              <dd>782</dd>
            </div>
            <div>
              <dt>Migrations</dt>
              <dd>67</dd>
            </div>
          </dl>
        </div>
        <h2 className="sr-only">Product preview</h2>
        <div className="site-hero-preview">
          <ProductShot
            src="/portfolio/04-assistant.png"
            alt="ATLAS assistant answering a Summit Lane operations question with cited sources."
            label="Summit Lane · Assistant"
            caption="Recorded answer with passages and tool steps—not live inference on GitHub Pages."
            priority
          />
        </div>
      </div>

      <div className="site-wrap site-scenario-panel">
        <ShowcaseScenarioGuide />
      </div>

      <section className="site-band" id="product">
        <div className="site-wrap site-section">
          <p className="site-kicker">What the team gets</p>
          <h2>A desk for the work that used to live in three tools.</h2>
          <p className="site-copy">
            Inquiries arrive in one queue. The company file is already there. The assistant can draft from it. Nothing is sent, booked, or written back until someone on the account says so.
          </p>
          <div className="site-grid">
            {capabilities.map(([index, title, body]) => (
              <article className="site-card" key={title}>
                <p className="site-index">{index}</p>
                <strong>{title}</strong>
                <p>{body}</p>
              </article>
            ))}
          </div>
        </div>
      </section>

      <section className="site-wrap site-section">
        <div className="site-split">
          <div className="site-copy-block">
            <p className="site-kicker">Customers</p>
            <h2>The account, the thread, and the draft stay together.</h2>
            <p className="site-copy">
              CRM holds the company, the contact, the lead, and the opportunity. Inbox holds the conversation. A reply on screen is a draft until an administrator approves it. The Summit Lane thread in this picture was not sent.
            </p>
          </div>
          <ProductShot
            src="/portfolio/03-inbox.png"
            alt="ATLAS inbox for Summit Lane showing a customer conversation and an unsent draft."
            label="Summit Lane · Inbox"
            caption="One organization's queue. Email, WhatsApp, and website chat can open a thread here. Sending still waits for approval."
          />
        </div>
      </section>

      <section className="site-band">
        <div className="site-wrap site-section">
          <div className="site-split reverse">
            <div className="site-copy-block">
              <p className="site-kicker">Knowledge and the assistant</p>
              <h2>Ask the library the company already has.</h2>
              <p className="site-copy">
                Service notes are stored, split, and searched for that organization only. The assistant answers from the passages and CRM rows that qualify, and it stores a refusal when they do not. The engineering rules for that search are in the case study.
              </p>
              <p className="site-copy">
                <a href="/case-study">Read how retrieval and approval work.</a>
              </p>
            </div>
            <ProductShot
              src="/portfolio/04-assistant.png"
              alt="ATLAS assistant in the Summit Lane workspace."
              label="Summit Lane · Assistant"
              caption="A stored Summit Lane question. The answer names companies from the workspace and shows the records it used."
            />
          </div>
          <div className="site-grid" style={{ marginTop: 28 }}>
            <ProductShot
              src="/portfolio/05-knowledge.png"
              alt="ATLAS knowledge library for Summit Lane"
              label="Knowledge"
              caption="Documents belong to one organization. Search does not cross that boundary."
            />
            <ProductShot
              src="/portfolio/02-crm.png"
              alt="ATLAS CRM company list for Summit Lane"
              label="CRM"
              caption="Companies, contacts, leads, inquiries, opportunities, and tasks stay on the membership."
            />
            <figure className="site-shot">
              <div className="site-phone">
                <Image src="/portfolio/11-overview-mobile.png" alt="ATLAS overview on a phone-width screen." width={390} height={844} />
              </div>
              <figcaption className="site-caption">The same workspace at a phone width. Navigation moves into a drawer.</figcaption>
            </figure>
          </div>
        </div>
      </section>

      <section className="site-wrap site-section">
        <div className="site-split">
          <div className="site-copy-block">
            <p className="site-kicker">Automation</p>
            <h2>A visible path, then a recorded run.</h2>
            <p className="site-copy">
              A workflow can match every condition or any condition, then take the matching path or the otherwise path. Runs can pause for a person. Sandbox email stays in the local mailbox. A simulated booking is a row in ATLAS until Google Calendar is connected and an administrator approves it.
            </p>
          </div>
          <ProductShot
            src="/portfolio/07-automation-studio.png"
            alt="ATLAS workflows for Summit Lane"
            label="Summit Lane · Workflows"
            caption="Definitions and runs are stored. A preview does not send a message."
          />
        </div>
      </section>

      <section className="site-band">
        <div className="site-wrap site-section">
          <div className="site-split reverse">
            <div className="site-copy-block">
              <p className="site-kicker">Transparency</p>
              <h2>See what the agent did, and what is still waiting.</h2>
              <p className="site-copy">
                Agent runs list the stored steps. Approvals show the payload a person can accept or reject. If that payload changes before execution, the write does not happen. The model does not approve itself.
              </p>
            </div>
            <ProductShot
              src="/portfolio/08-agent-runs.png"
              alt="ATLAS agent runs for Summit Lane"
              label="Summit Lane · Agent runs"
              caption="A run is a stored record of tools and pauses. It is not a claim that a message was delivered."
            />
          </div>
          <div style={{ marginTop: 28 }}>
            <ProductShot
              src="/portfolio/06-approvals.png"
              alt="ATLAS approvals for Summit Lane"
              label="Summit Lane · Approvals"
              caption="Pending and historical decisions stay on the organization. Rejecting a reply leaves it unsent."
            />
          </div>
        </div>
      </section>

      <section className="site-wrap site-section" id="reporting">
        <div className="site-split">
          <div className="site-copy-block">
            <p className="site-kicker">Reporting</p>
            <h2>The chart is the table, counted.</h2>
            <p className="site-copy">
              Overview and analytics use the signed-in organization and the period on screen. A conversion rate stays blank when there is nothing to divide. Amounts in different currencies stay apart. Monitoring shows recorded issues. It does not call a provider just to draw the page.
            </p>
          </div>
          <ProductShot
            src="/portfolio/09-analytics.png"
            alt="ATLAS analytics for Summit Lane"
            label="Summit Lane · Analytics"
            caption="Summit Lane is a prepared demonstration workspace. The counts come from its stored rows."
          />
        </div>
      </section>

      <section className="site-band" id="integrations">
        <div className="site-wrap site-section">
          <div className="site-split reverse">
            <div className="site-copy-block">
              <p className="site-kicker">Connections</p>
              <h2>Providers are explicit, and a public visitor cannot use them.</h2>
              <p className="site-copy">
                Email, WhatsApp, Resend, Google Calendar, Stripe, and n8n are real integrations in the product. Credentials stay encrypted in the workspace. The public demo refuses live email, live campaigns, live WhatsApp, a payment key, a calendar secret, and an n8n URL. The private Summit Lane review is a separate database and is not this public site.
              </p>
            </div>
            <ProductShot
              src="/portfolio/10-integrations.png"
              alt="ATLAS integrations for the Summit Lane workspace."
              label="Summit Lane · Integrations"
              caption="The private Summit Lane review. Connection state is labeled, secrets are not shown, and a public visitor cannot open these credentials."
            />
          </div>
          <div className="site-grid">
            <article className="site-card">
              <strong>Customer channels</strong>
              <p>Sandbox email by default. Website chat lands in Inbox. WhatsApp and Resend stay behind their own live gates and an approval.</p>
            </article>
            <article className="site-card">
              <strong>Calendar and automation</strong>
              <p>Google Calendar uses a signed-in consent flow. n8n receives a lead event only after the approval point, and the editor is not on the public site.</p>
            </article>
            <article className="site-card">
              <strong>Models and billing</strong>
              <p>Public replies use a local model with a session budget and a site budget. Stripe test prices change the plan only after the provider confirms the subscription.</p>
            </article>
          </div>
        </div>
      </section>

      <section className="site-wrap site-section" id="pricing">
        <p className="site-kicker">Plans</p>
        <h2>The catalog the billing screen uses.</h2>
        <p className="site-copy">
          These are the stored plan limits and the Stripe test prices. They are not a quote for a customer deployment, and a public visitor cannot open checkout.
        </p>
        <div className="site-prices">
          <article className="site-price"><strong>Free</strong><b>$0</b><p>2 seats, 100 assistant requests, 1 GB of files, 2 active workflows.</p></article>
          <article className="site-price"><strong>Starter</strong><b>$19</b><p>5 seats, 1,000 requests, 10 GB, 10 workflows. $190 a year.</p></article>
          <article className="site-price"><strong>Pro</strong><b>$49</b><p>20 seats, 5,000 requests, 100 GB, 50 workflows. $490 a year.</p></article>
          <article className="site-price"><strong>Business</strong><b>$99</b><p>100 seats, 25,000 requests, 1 TB, 200 workflows. $990 a year.</p></article>
        </div>
      </section>

      <section className="site-band" id="industries">
        <div className="site-wrap site-section">
          <p className="site-kicker">Industry configuration</p>
          <h2>One product, four packs. Not four applications.</h2>
          <p className="site-copy">
            A workspace selects a versioned industry pack: General Business, Professional Services, Real Estate, or Digital Agency. Packs configure pipeline stages, typed fields, recommended automations, and dashboard metrics. They do not auto-activate workflows or invent revenue.
          </p>
          <div className="site-grid">
            <article className="site-card">
              <strong>Professional Services</strong>
              <p>Inquiry through proposal and internal onboarding. Winning an opportunity is a signed engagement, not project delivery.</p>
            </article>
            <article className="site-card">
              <strong>Real Estate</strong>
              <p>Property inquiry, qualification, and viewing-coordination tasks. A requested viewing is not a calendar booking.</p>
            </article>
            <article className="site-card">
              <strong>Digital Agency</strong>
              <p>Project inquiry, proposal pipeline, and approved onboarding. This is not timesheets or accounting.</p>
            </article>
          </div>
          <div className="site-grid" style={{ marginTop: 28 }}>
            <ProductShot
              src="/portfolio/industry-catalog.png"
              alt="Industry pack selection during ATLAS workspace setup."
              label="Pack catalog"
              caption="Packs are selected from the server catalog. Ordinary onboarding does not insert fictional customer records."
            />
            <ProductShot
              src="/portfolio/industry-real-estate.png"
              alt="Real Estate industry dashboard with stored workspace metrics."
              label="Real Estate"
              caption="Metrics come from persisted inquiries, leads, opportunities, and tasks."
            />
            <ProductShot
              src="/portfolio/industry-digital-agency.png"
              alt="Digital Agency industry dashboard with stored workspace metrics."
              label="Digital Agency"
              caption="Pipeline amounts are open opportunity value, not billed revenue."
            />
          </div>
        </div>
      </section>

      <section className="site-wrap" style={{ paddingBottom: 72 }}>
        <div className="site-close">
          <div>
            <p className="site-kicker">Interactive showcase</p>
            <h2>Explore Summit Lane with recorded API responses.</h2>
            <p className="site-copy">
              Opens the fictional Summit Lane workspace from a static fixture. Simulated actions update local state only.
              Self-hosted deployments can still provision a short-lived visitor tenant via the API. Industry pack journeys
              on the demo page use qualification screenshots.
            </p>
          </div>
          <LaunchDemo label="Open interactive showcase" />
        </div>
      </section>
      </div>
    </SiteFrame>
  );
}
