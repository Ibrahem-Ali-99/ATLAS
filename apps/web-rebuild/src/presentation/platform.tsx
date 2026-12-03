import { useCallback, useEffect, useRef, useState } from "react";
import { Building2, HeartPulse, Search, Shield } from "lucide-react";
import {
  failureMessage,
  loadPlatformEvents,
  loadPlatformHealth,
  loadPlatformOrganization,
  loadPlatformOrganizations,
  loadPlatformOverview,
  restorePlatformOrganization,
  suspendPlatformOrganization,
  type PlatformOrganization,
  type PlatformOverview,
} from "@/data/resources";
import { Badge, Button } from "./components";

const SERVICE_LABELS: Record<string, string> = {
  database: "Database",
  automation_worker: "Automation worker",
  public_inference: "Public inference",
  live_billing: "Billing provider",
  live_email: "Live email",
};

function serviceLabel(name: string) {
  return SERVICE_LABELS[name] ?? name.replaceAll("_", " ").replace(/\b\w/g, (char) => char.toUpperCase());
}

function healthTone(state: string): "green" | "amber" | "neutral" | "purple" {
  if (state === "healthy" || state === "active") return "green";
  if (state === "degraded" || state === "unknown") return "amber";
  if (state === "disabled") return "neutral";
  return "purple";
}

export function PlatformWorkspace({ onToast }: { onToast: (message: string) => void }) {
  const [overview, setOverview] = useState<PlatformOverview | null>(null);
  const [query, setQuery] = useState("");
  const [items, setItems] = useState<PlatformOrganization[]>([]);
  const [selected, setSelected] = useState<PlatformOrganization | null>(null);
  const [events, setEvents] = useState<{ id: string; action: string; reason: string; created_at: string }[]>([]);
  const [health, setHealth] = useState<{ name: string; state: string; detail: string }[]>([]);
  const [reason, setReason] = useState("Support review for disposable workspace");
  const directoryGeneration = useRef(0);
  const refresh = useCallback(() => {
    const generation = ++directoryGeneration.current;
    return Promise.all([
      loadPlatformOverview(),
      loadPlatformOrganizations(query),
      loadPlatformEvents(),
      loadPlatformHealth(),
    ]).then(([nextOverview, directory, nextEvents, nextHealth]) => {
      if (generation !== directoryGeneration.current) return;
      setOverview(nextOverview);
      setItems(directory.items);
      setEvents(nextEvents);
      setHealth(nextHealth.components);
    });
  }, [query]);
  useEffect(() => {
    const generation = ++directoryGeneration.current;
    let cancelled = false;
    loadPlatformOrganizations(query)
      .then((directory) => {
        if (!cancelled && generation === directoryGeneration.current) setItems(directory.items);
      })
      .catch((error: unknown) => {
        if (!cancelled && generation === directoryGeneration.current) onToast(failureMessage(error));
      });
    Promise.all([loadPlatformOverview(), loadPlatformEvents(), loadPlatformHealth()])
      .then(([nextOverview, nextEvents, nextHealth]) => {
        if (cancelled || generation !== directoryGeneration.current) return;
        setOverview(nextOverview);
        setEvents(nextEvents);
        setHealth(nextHealth.components);
      })
      .catch((error: unknown) => {
        if (!cancelled && generation === directoryGeneration.current) onToast(failureMessage(error));
      });
    return () => { cancelled = true; };
  }, [onToast, query]);
  const open = (id: string) => {
    void loadPlatformOrganization(id).then(setSelected).catch((error: unknown) => onToast(failureMessage(error)));
  };
  const act = (suspend: boolean) => {
    if (!selected) return;
    const work = suspend ? suspendPlatformOrganization : restorePlatformOrganization;
    void work(selected.id, reason)
      .then((detail) => {
        setSelected(detail);
        onToast(suspend ? "Workspace suspended" : "Workspace restored");
        return refresh();
      })
      .catch((error: unknown) => onToast(failureMessage(error)));
  };
  return (
    <main className="module-main settings-main platform-main">
      <div className="module-heading">
        <div>
          <div className="eyebrow"><span className="live-dot" /> Platform operations</div>
          <h1>Platform</h1>
          <p>Restricted operator diagnostics. Organization administrators cannot open this surface.</p>
        </div>
        <Badge tone="purple"><Shield size={13} /> Operator</Badge>
      </div>
      {overview ? (
        <section className="settings-card">
          <div className="settings-card-title"><strong>Workspace summary</strong></div>
          <ul className="stat-list">
            <li><span className="stat-label">Organizations</span><span className="stat-value"><Badge>{overview.organization_count}</Badge><small>{overview.active_organizations} active · {overview.suspended_organizations} suspended</small></span></li>
            <li><span className="stat-label">Registered accounts</span><span className="stat-value"><Badge>{overview.registered_accounts}</Badge><small>{overview.verified_accounts} verified</small></span></li>
            <li><span className="stat-label">Memberships</span><span className="stat-value"><Badge>{overview.membership_count}</Badge></span></li>
            <li><span className="stat-label">Pending approvals</span><span className="stat-value"><Badge>{overview.pending_approvals}</Badge><small>{overview.active_workflow_definitions} active workflow definitions</small></span></li>
          </ul>
        </section>
      ) : null}
      {overview?.sandbox_recurring_value_note ? <p className="subtle-copy">{overview.sandbox_recurring_value_note}</p> : null}
      <section className="settings-card">
        <div className="settings-card-title"><HeartPulse size={17} /><div><strong>Service health</strong><p>Configuration presence is not treated as a healthy live provider.</p></div></div>
        <ul className="health-list">
          {health.map((item) => (
            <li key={item.name} className="health-row">
              <div className="health-row-copy">
                <strong>{serviceLabel(item.name)}</strong>
                <small>{item.detail}</small>
              </div>
              <Badge tone={healthTone(item.state)}>{item.state}</Badge>
            </li>
          ))}
        </ul>
      </section>
      <section className="settings-card">
        <div className="settings-heading-row">
          <div className="settings-card-title"><Building2 size={17} /><div><strong>Organization directory</strong><p>Bounded search over administrative metadata only.</p></div></div>
          <label className="module-search"><Search size={15} /><input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search name or slug" aria-label="Search organizations" /></label>
        </div>
        <div className="directory-list">
          {items.map((item) => (
            <button key={item.id} type="button" className="directory-row" aria-label={`${item.name} workspace`} onClick={() => open(item.id)}>
              <span className="directory-row-copy">
                <strong>{item.name}</strong>
                <small>{item.slug} · {item.plan_code} · {item.lifecycle_status}</small>
              </span>
              <Badge tone={item.lifecycle_status === "suspended" ? "amber" : "green"}>{item.lifecycle_status}</Badge>
            </button>
          ))}
        </div>
      </section>
      {selected ? (
        <section className="settings-card">
          <div className="settings-card-title"><Shield size={17} /><div><strong>{selected.name}</strong><p>Authorized metadata, usage, and lifecycle controls.</p></div></div>
          <p className="detail-copy">Plan {selected.entitled_plan_code} · seats {selected.seats} · status {selected.lifecycle_status}</p>
          {(selected.restrictions || []).map((item) => <p key={item} className="detail-copy">{item}</p>)}
          <label className="field"><span>Administrative reason</span><input value={reason} onChange={(event) => setReason(event.target.value)} /></label>
          <div className="settings-card-footer">
            {selected.lifecycle_status === "active" ? <Button variant="danger" onClick={() => act(true)}>Suspend workspace</Button> : <Button variant="primary" onClick={() => act(false)}>Restore workspace</Button>}
          </div>
        </section>
      ) : null}
      <section className="settings-card">
        <div className="settings-card-title"><strong>Administrative history</strong></div>
        <ul className="plain-list record-list">
          {events.map((item) => (
            <li key={item.id}><strong>{item.action}</strong><small>{item.reason}</small></li>
          ))}
        </ul>
      </section>
    </main>
  );
}