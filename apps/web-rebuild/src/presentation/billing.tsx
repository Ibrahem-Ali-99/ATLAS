import { useEffect, useState } from "react";
import {
  AlertCircle,
  ArrowRight,
  Check,
  CircleGauge,
  CreditCard,
  ExternalLink,
  LockKeyhole,
  PackageCheck,
  Sparkles,
  X,
} from "lucide-react";
import {
  cancelBilling,
  checkoutBilling,
  failureMessage,
  loadBilling,
  loadBillingPlans,
  openBillingPortal,
  resumeBilling,
  type BillingPlan,
  type BillingSnapshot,
} from "@/data/resources";
import { Badge, Button } from "./components";

const RESOURCE_LABELS: Record<string, string> = {
  seats: "Team seats",
  ai_requests: "Intelligence requests",
  knowledge_storage_bytes: "Knowledge storage",
  active_workflows: "Active workflows",
};

function resourceLabel(key: string) {
  return RESOURCE_LABELS[key] || key.replaceAll("_", " ");
}

function usageValue(key: string, value: number) {
  if (key === "knowledge_storage_bytes") return `${(value / 1_000_000_000).toFixed(2)} GB`;
  return value.toLocaleString();
}

export function BillingWorkspace({ onToast }: { onToast: (message: string) => void }) {
  const [unavailable, setUnavailable] = useState<"checkout" | "portal" | null>(null);
  const [billing, setBilling] = useState<BillingSnapshot | null>(null);
  const [plans, setPlans] = useState<BillingPlan[]>([]);
  const [notice, setNotice] = useState("");
  const [pendingPlan, setPendingPlan] = useState<string | null>(null);
  const [interval, setInterval] = useState<"monthly" | "yearly">("monthly");
  const [working, setWorking] = useState(false);

  const refresh = () => loadBilling().then(setBilling).catch((error: unknown) => setNotice(failureMessage(error)));

  useEffect(() => {
    void refresh();
    void loadBillingPlans().then(setPlans).catch(() => setPlans([]));
  }, []);

  const sandbox = billing?.mode !== "stripe";
  const closeAction = () => { setUnavailable(null); setPendingPlan(null); };

  const startCheckout = (planCode: string) => {
    if (billing?.mode === "stripe") {
      setWorking(true);
      void checkoutBilling(planCode, interval).then((result) => {
        if (result.checkout_url?.startsWith("http")) { window.location.assign(result.checkout_url); return; }
        setNotice("Checkout did not return a provider address.");
        setUnavailable("checkout");
      }).catch((error: unknown) => { setNotice(failureMessage(error)); setUnavailable("checkout"); }).finally(() => setWorking(false));
      return;
    }
    setPendingPlan(planCode);
  };

  const confirmCheckout = () => {
    if (!pendingPlan) return;
    setWorking(true);
    void checkoutBilling(pendingPlan, interval).then((result) => {
      const message = result.status === "scheduled"
        ? `The ${pendingPlan} change is scheduled for the current billing period end.`
        : `Sandbox plan recorded as ${result.status}.`;
      setNotice(message);
      onToast(message);
      closeAction();
      return refresh();
    }).catch((error: unknown) => setNotice(failureMessage(error))).finally(() => setWorking(false));
  };

  const openPortal = () => {
    setWorking(true);
    void openBillingPortal().then((result) => {
      if (result.portal_url?.startsWith("http")) { window.location.assign(result.portal_url); return; }
      setNotice("The billing portal did not return an address.");
      setUnavailable("portal");
    }).catch((error: unknown) => { setNotice(failureMessage(error)); setUnavailable("portal"); }).finally(() => setWorking(false));
  };

  const cancel = () => {
    setWorking(true);
    void cancelBilling().then(() => {
      setNotice("Cancellation is scheduled for the current period end. Existing data remains available.");
      onToast("Cancellation scheduled");
      return refresh();
    }).catch((error: unknown) => setNotice(failureMessage(error))).finally(() => setWorking(false));
  };

  const resume = () => {
    setWorking(true);
    void resumeBilling().then(() => {
      setNotice("Scheduled cancellation reversed.");
      onToast("Subscription resumed");
      return refresh();
    }).catch((error: unknown) => setNotice(failureMessage(error))).finally(() => setWorking(false));
  };

  return <main className="module-main billing-main">
    <div className="module-heading"><div><div className="eyebrow"><span className="live-dot" /> Subscription management</div><h1>Billing</h1><p>Authoritative subscription state, usage allowances, and sandbox billing controls.</p></div><Badge tone={sandbox ? "amber" : "green"}><AlertCircle size={13} /> {billing?.mode || "Loading"}</Badge></div>
    <div className={`billing-alert${billing?.attention ? "" : " billing-ok"}`}>{billing?.attention ? <AlertCircle size={18} /> : <Check size={18} />}<span><strong>{billing?.attention ? `Billing attention: ${billing.attention.replaceAll("_", " ")}` : billing ? "No billing action is needed" : "Checking billing"}</strong><p>{notice || (billing ? `The ${resourceLabel(billing.subscription.plan_code)} plan is ${billing.subscription.status}. ${sandbox ? "Sandbox billing never charges a card." : "Payment confirmation is provider-authoritative."}` : "Loading billing status.")}</p></span></div>
    <section className="billing-grid">
      <article className="settings-card current-plan"><div className="plan-heading"><span className="integration-icon badge-purple"><Sparkles size={18} /></span><span><small>Effective plan</small><strong>{billing ? resourceLabel(billing.subscription.entitled_plan_code) : "Unknown"}</strong></span><Badge tone={sandbox ? "amber" : "green"}>{billing?.subscription.status || "Unknown"}</Badge></div><p>{billing?.subscription.scheduled_plan_code ? `Scheduled change: ${billing.subscription.scheduled_plan_code} ${billing.subscription.scheduled_billing_interval || ""} at period end.` : billing?.subscription.cancels_at_period_end ? "Cancellation is scheduled at period end; existing data is retained." : "Plan access is resolved by the server from the persisted subscription state."}</p><div className="plan-actions"><Button variant="primary" disabled={!billing?.checkout_available} onClick={() => billing && startCheckout(billing.subscription.plan_code)}>Manage plan <ArrowRight size={14} /></Button><Button disabled={working || !billing?.portal_available} onClick={openPortal}>Billing portal <ExternalLink size={14} /></Button>{sandbox && billing?.subscription.cancels_at_period_end ? <Button disabled={working} onClick={resume}>Resume</Button> : sandbox && billing?.subscription.plan_code !== "free" ? <Button variant="danger" disabled={working} onClick={cancel}>Cancel at period end</Button> : null}</div></article>
      <article className="settings-card payment-state"><CreditCard size={20} /><div><strong>{billing?.pending_checkout ? "Checkout pending" : sandbox ? "Sandbox billing" : "Provider billing"}</strong><p>{billing?.pending_checkout ? "The plan remains unchanged until authoritative reconciliation." : sandbox ? "Plan transitions are deterministic and never charge a card." : "Stripe test mode owns payment confirmation and subscription state."}</p></div><Badge tone={billing?.pending_checkout ? "amber" : "blue"}>{billing?.pending_checkout ? "Pending" : "Test-safe"}</Badge></article>
    </section>
    <div className="billing-sections">
      <section className="settings-card"><div className="settings-card-title"><CircleGauge size={17} /><div><strong>Usage dashboard</strong><p>{billing?.metering.period_policy || "Usage is resolved from the current allowance period."}</p></div></div><div className="usage-list">{Object.entries(billing?.usage_breakdown || {}).map(([key, item]) => {
        const ratio = item.limit > 0 ? Math.min(1, item.consumed / item.limit) : 0;
        return <div key={key} className="usage-row"><div className="usage-row-head"><span>{resourceLabel(key)}</span><strong>{usageValue(key, item.consumed)} / {usageValue(key, item.limit)}</strong></div><div className="usage-meter" aria-hidden="true"><span style={{ width: `${Math.round(ratio * 100)}%` }} /></div><small>{usageValue(key, item.remaining)} remaining{item.reserved ? ` · ${usageValue(key, item.reserved)} reserved` : ""}</small></div>;
      })}</div></section>
      <section className="settings-card"><div className="settings-card-title"><PackageCheck size={17} /><div><strong>Feature access</strong><p>Feature policy is server-owned; navigation is not enforcement.</p></div></div><ul className="entitlement-list">{Object.entries(billing?.features || {}).filter(([key]) => !key.includes("live") && key !== "public_inference").map(([key, enabled]) => <li key={key}>{enabled ? <Check size={15} /> : <LockKeyhole size={15} />} {resourceLabel(key)} <Badge tone={enabled ? "green" : "neutral"}>{enabled ? "Available" : "Unavailable"}</Badge></li>)}<li><LockKeyhole size={15} /> Live customer messaging <Badge>Disabled</Badge></li><li><LockKeyhole size={15} /> Live external operations <Badge>Restricted</Badge></li><li><LockKeyhole size={15} /> Public inference <Badge>Restricted</Badge></li></ul></section>
    </div>
    <section className="available-plans"><div className="settings-heading"><h2>Plan comparison</h2><p>Configured sandbox catalog limits. This screen does not establish commercial market pricing.</p></div><label className="field billing-interval"><span>Billing interval</span><select aria-label="Billing interval" value={interval} onChange={(event) => setInterval(event.target.value === "yearly" ? "yearly" : "monthly")}><option value="monthly">Monthly</option><option value="yearly">Yearly</option></select></label><div className="plan-grid">{plans.map((plan) => <article className="settings-card" key={plan.code}><Badge tone={plan.code === billing?.subscription.plan_code ? "blue" : "neutral"}>{plan.code === billing?.subscription.plan_code ? "Current" : "Available"}</Badge><h3>{plan.name}</h3><ul className="plan-limits">{Object.entries(plan.entitlements).filter(([key]) => key !== "name").map(([key, value]) => <li key={key}>{resourceLabel(key)}: {key === "knowledge_storage_bytes" ? usageValue(key, Number(value)) : Number(value).toLocaleString()}</li>)}</ul><Button disabled={!billing?.checkout_available || plan.code === billing?.subscription.plan_code || working} onClick={() => startCheckout(plan.code)}>{plan.code === billing?.subscription.plan_code ? "Current" : billing?.mode === "stripe" ? "Review checkout" : "Select plan"}</Button></article>)}</div></section>
    {(unavailable || pendingPlan) && <><button className="drawer-backdrop" aria-label="Close billing" onClick={closeAction} /><aside className="drawer billing-drawer" aria-label="Billing action"><div className="drawer-header"><div><h2>{pendingPlan ? `Update ${pendingPlan}` : unavailable === "checkout" ? "Checkout unavailable" : "Billing portal unavailable"}</h2><p>{notice || "No payment is started from this screen."}</p></div><Button size="icon" variant="ghost" aria-label="Close billing" onClick={closeAction}><X size={17} /></Button></div><div className="drawer-content"><div className="module-empty"><CreditCard size={25} /><strong>{pendingPlan ? "Confirm the sandbox plan change" : `Unable to open ${unavailable}`}</strong><p>{pendingPlan ? "This records the selected plan or schedules a non-destructive downgrade. It does not charge a card." : notice || "The billing provider did not accept this request."}</p><div className="plan-actions">{pendingPlan && <Button variant="primary" disabled={working} onClick={confirmCheckout}>{working ? "Saving…" : "Confirm"}</Button>}<Button onClick={closeAction}>Return to billing</Button></div></div></div></aside></>}
  </main>;
}
