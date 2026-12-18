import { useCallback, useEffect, useMemo, useState } from "react";
import {
  BadgeCheck,
  Ban,
  CalendarClock,
  CheckCircle2,
  ChevronRight,
  Copy,
  Edit3,
  Eye,
  Filter,
  Link2Off,
  LoaderCircle,
  Mail,
  Megaphone,
  Plus,
  Save,
  Search,
  ShieldCheck,
  Users,
  X,
} from "lucide-react";
import { campaignTransport, cancelCampaignRow, createCampaignRow, failureMessage, listCampaignDeliveries, listCampaignRows, listSegments, previewCampaignRow, scheduleCampaignSandbox, updateCampaignRow, type SegmentRow } from "@/data/resources";
import { Avatar, Badge, Button, Modal, ModuleHeading, ModuleMetric, ModuleMetrics, type Tone } from "./components";

type CampaignStatus = "Draft" | "Scheduled" | "Dispatching" | "Completed" | "Completed with errors" | "Cancelled" | "Failed";
type Campaign = {
  id: string;
  name: string;
  status: CampaignStatus;
  audience: string;
  /** Null until the audience has been previewed. */
  recipients: number | null;
  owner: string;
  updated: string;
  subject: string;
  body: string;
  segmentId: string | null;
  scheduledAt: string | null;
  restricted?: boolean;
};

const STATUS: Record<string, CampaignStatus> = {
  draft: "Draft",
  scheduled: "Scheduled",
  dispatching: "Dispatching",
  completed: "Completed",
  completed_with_errors: "Completed with errors",
  cancelled: "Cancelled",
  failed: "Failed",
};
const campaignStatus = (value: string): CampaignStatus => STATUS[value] ?? "Draft";

const TONES: Record<CampaignStatus, Tone> = { Draft: "neutral", Scheduled: "blue", Dispatching: "purple", Completed: "green", "Completed with errors": "amber", Cancelled: "neutral", Failed: "red" };
const toneFor = (status: CampaignStatus): Tone => TONES[status];

const PROGRESS: Record<CampaignStatus, number> = {
  Draft: 12,
  Scheduled: 35,
  Dispatching: 62,
  Completed: 100,
  "Completed with errors": 88,
  Cancelled: 0,
  Failed: 45,
};

function deliveryTone(status: string): Tone {
  const value = status.toLowerCase();
  if (value.includes("fail") || value === "bounced") return "red";
  if (value.includes("pending") || value === "queued" || value === "dispatching") return "blue";
  if (value.includes("consent") || value === "suppressed") return "amber";
  if (value.includes("sent") || value.includes("deliver") || value === "completed") return "green";
  return "neutral";
}

function deliveryBucket(status: string): "delivered" | "pending" | "failed" | "consent" | "other" {
  const value = status.toLowerCase();
  if (value.includes("fail") || value === "bounced") return "failed";
  if (value.includes("consent") || value === "suppressed") return "consent";
  if (value.includes("pending") || value === "queued" || value === "dispatching") return "pending";
  if (value.includes("sent") || value.includes("deliver") || value === "completed") return "delivered";
  return "other";
}

function aggregateDeliveries(rows: { status: string }[]) {
  const buckets = { delivered: 0, pending: 0, failed: 0, consent: 0, other: 0 };
  for (const row of rows) buckets[deliveryBucket(row.status)] += 1;
  const total = rows.length || 1;
  return { buckets, total: rows.length };
}

function toCampaign(row: { id: string; name: string; status: string; segment_id: string | null; delivery_mode: string; updated_at: string; subject: string | null; body: string | null; scheduled_at?: string | null }, segments: SegmentRow[]): Campaign {
  return {
    id: row.id,
    name: row.name,
    status: campaignStatus(row.status),
    audience: segments.find((segment) => segment.id === row.segment_id)?.name || (row.segment_id ? "Saved segment" : "No segment"),
    recipients: null,
    owner: row.delivery_mode,
    updated: row.updated_at.slice(0, 10),
    subject: row.subject || "",
    body: row.body || "",
    segmentId: row.segment_id,
    scheduledAt: row.scheduled_at ?? null,
  };
}

export function CampaignsWorkspace({ onToast }: { onToast: (message: string) => void }) {
  const [campaigns, setCampaigns] = useState<Campaign[]>([]);
  const [segments, setSegments] = useState<SegmentRow[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [transport, setTransport] = useState("Checking delivery");
  const [preview, setPreview] = useState<{ eligible: number; suppressed: number; missing_consent: number } | null>(null);
  const [deliveries, setDeliveries] = useState<{ id: string; email: string; status: string }[]>([]);
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("All statuses");
  const [editorOpen, setEditorOpen] = useState(false);
  const [editing, setEditing] = useState<Campaign | null>(null);
  const [name, setName] = useState("");
  const [subject, setSubject] = useState("");
  const [segmentId, setSegmentId] = useState("");
  const [content, setContent] = useState("");
  const [previewOpen, setPreviewOpen] = useState(false);
  const [loading, setLoading] = useState(false);
  const emptyCampaign: Campaign = { id: "", name: "No campaigns", status: "Draft", audience: "No segment", recipients: 0, owner: "Workspace", updated: "", subject: "", body: "", segmentId: null, scheduledAt: null };
  const selected = campaigns.find((campaign) => campaign.id === selectedId) || campaigns[0] || emptyCampaign;
  const reload = useCallback(() => Promise.all([listCampaignRows(), listSegments()]).then(([rows, nextSegments]) => {
    setSegments(nextSegments);
    const next = rows.map((row) => toCampaign(row, nextSegments));
    setCampaigns(next);
    setSelectedId((current) => next.some((campaign) => campaign.id === current) ? current : next[0]?.id || "");
  }), []);
  useEffect(() => {
    reload().catch((error: unknown) => onToast(failureMessage(error)));
    campaignTransport().then((result) => setTransport(`${result.mode}${result.ready ? " · ready" : ""}${result.detail ? ` · ${result.detail}` : ""}`)).catch((error: unknown) => setTransport(failureMessage(error)));
  }, [onToast, reload]);
  const filtered = useMemo(() => campaigns.filter((campaign) =>
    `${campaign.name} ${campaign.audience} ${campaign.owner}`.toLowerCase().includes(search.toLowerCase()) &&
    (status === "All statuses" || campaign.status === status),
  ), [campaigns, search, status]);
  const openEditor = (campaign?: Campaign) => {
    setEditing(campaign || null);
    setName(campaign?.name || "");
    setSubject(campaign?.subject || "");
    setContent(campaign?.body || "");
    setSegmentId(campaign?.segmentId || "");
    setEditorOpen(true);
  };
  const save = () => {
    const body = { name, subject, body: content, segment_id: segmentId || null };
    const request = editing ? updateCampaignRow(editing.id, body) : createCampaignRow(body);
    void request.then((row) => {
      const next = toCampaign(row, segments);
      setCampaigns((current) => editing ? current.map((campaign) => campaign.id === row.id ? { ...next, recipients: campaign.recipients } : campaign) : [next, ...current]);
      setSelectedId(row.id);
      setEditorOpen(false);
      onToast(editing ? "Campaign updated" : "Campaign draft created");
    }).catch((error: unknown) => onToast(failureMessage(error)));
  };
  const duplicate = () => {
    if (!selected.id) return;
    void createCampaignRow({ name: `${selected.name} copy`.slice(0, 120), subject: selected.subject || "Copy", body: selected.body, segment_id: selected.segmentId }).then((row) => {
      setCampaigns((current) => [toCampaign(row, segments), ...current]);
      setSelectedId(row.id);
      onToast("Campaign draft duplicated");
    }).catch((error: unknown) => onToast(failureMessage(error)));
  };
  useEffect(() => {
    if (!selected.id) return;
    previewCampaignRow(selected.id).then((result) => {
      setPreview(result);
      setCampaigns((current) => current.map((campaign) => campaign.id === selected.id ? { ...campaign, recipients: result.eligible } : campaign));
    }).catch(() => setPreview(null));
    // Scheduling reloads the row, so the audience is counted again when the status changes.
  }, [selected.id, selected.status]);
  const requestApproval = () => {
    if (!selected.id) return;
    setLoading(true);
    void scheduleCampaignSandbox(selected.id).then(() => { onToast("Sandbox schedule recorded. Live delivery stayed disabled."); return reload(); }).catch((error: unknown) => onToast(failureMessage(error))).finally(() => setLoading(false));
  };
  const cancelSchedule = () => {
    if (!selected.id) return;
    setLoading(true);
    void cancelCampaignRow(selected.id).then(() => { onToast("Campaign schedule cancelled"); return reload(); }).catch((error: unknown) => onToast(failureMessage(error))).finally(() => setLoading(false));
  };
  useEffect(() => {
    if (!selected.id) {
      setDeliveries([]);
      return;
    }
    listCampaignDeliveries(selected.id).then(setDeliveries).catch(() => setDeliveries([]));
  }, [selected.id, selected.status]);
  const deliveryStats = useMemo(() => aggregateDeliveries(deliveries), [deliveries]);
  const draftCount = campaigns.filter((c) => c.status === "Draft").length;
  const liveCount = campaigns.filter((c) => c.status === "Scheduled" || c.status === "Dispatching").length;
  const closedCount = campaigns.filter((c) => ["Completed", "Completed with errors", "Failed", "Cancelled"].includes(c.status)).length;
  const progress = PROGRESS[selected.status] ?? 0;
  const progressClass = selected.status === "Failed" ? "err" : selected.status === "Completed with errors" ? "warn" : selected.status === "Completed" ? "done" : "";
  return (
    <main className="module-main campaigns-main module-recovery">
      <ModuleHeading
        kicker={<><span className="live-dot" /> Customer communication planning</>}
        title="Campaigns"
        description="Create reviewed campaign drafts, inspect consented audiences, and record sandbox schedules."
      >
        <Button variant="primary" onClick={() => openEditor()}><Plus size={15} /> New campaign</Button>
      </ModuleHeading>
      {campaigns.length ? (
        <ModuleMetrics>
          <ModuleMetric label="Drafts" value={draftCount} detail="Awaiting review" icon={Edit3} />
          <ModuleMetric label="Scheduled or sending" value={liveCount} detail="Stored schedule or dispatch" icon={CalendarClock} />
          <ModuleMetric label="Closed" value={closedCount} detail="Completed, cancelled or failed" icon={CheckCircle2} />
          <ModuleMetric label="Audiences" value={segments.length} detail="Saved segments" icon={Users} />
        </ModuleMetrics>
      ) : null}
      <div className="campaign-layout">
        <section className="panel campaign-library">
          <div className="operations-toolbar"><label className="module-search"><Search size={15} /><input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search campaigns" aria-label="Search campaigns" /></label><label className="toolbar-select"><Filter size={14} /><select value={status} onChange={(event) => setStatus(event.target.value)} aria-label="Filter campaign status"><option>All statuses</option><option>Draft</option>{Object.values(STATUS).filter((item) => item !== "Draft").map((item) => <option key={item}>{item}</option>)}</select></label></div>
          <div className="campaign-list">{!campaigns.length ? <p className="an-empty">No campaigns yet.</p> : filtered.length ? filtered.map((campaign) => <button className={selected.id === campaign.id ? "active" : ""} key={campaign.id} onClick={() => setSelectedId(campaign.id)}><span className="operation-icon"><Megaphone size={15} /></span><span><strong>{campaign.name}</strong><small>{campaign.audience}{campaign.recipients === null ? "" : ` · ${campaign.recipients} recipients`}</small></span><Badge tone={toneFor(campaign.status)}>{campaign.status}</Badge></button>) : <div className="module-empty compact"><Megaphone size={24} /><strong>No campaigns found</strong><p>Change your search or status filter.</p><Button size="sm" onClick={() => { setSearch(""); setStatus("All statuses"); }}>Clear filters</Button></div>}</div>
        </section>
        {!selected.id ? (
          <section className="panel campaign-detail"><div className="module-empty"><Megaphone size={24} /><strong>No campaign selected</strong><p>Create a draft to review its audience, content and sandbox schedule.</p></div><div className="delivery-unavailable"><Link2Off size={17} /><div><strong>Delivery transport</strong><p>{transport}. Live customer delivery stays disabled.</p></div></div></section>
        ) : (
        <section className="panel campaign-detail">
          <header><div><div className="campaign-title"><h2>{selected.name}</h2><Badge tone={toneFor(selected.status)}>{selected.status}</Badge></div><p>{selected.subject}</p></div></header>
          <div className="campaign-progress" aria-label="Campaign progress">
            <div className="campaign-progress-head"><span>Lifecycle</span><strong>{selected.status}</strong></div>
            <div className="campaign-progress-track" role="progressbar" aria-valuenow={progress} aria-valuemin={0} aria-valuemax={100}><i className={progressClass} style={{ width: `${progress}%` }} /></div>
            <small>{selected.status === "Draft" ? "Save content and preview the audience before scheduling." : selected.status === "Scheduled" ? "A sandbox schedule is stored. Live delivery stays disabled." : selected.status === "Dispatching" ? "Delivery rows are being recorded." : "Stored outcome from recorded delivery rows."}</small>
          </div>
          <div className="campaign-actions"><Button size="sm" disabled={selected.restricted || !selected.id} onClick={() => openEditor(selected)}><Edit3 size={13} /> Edit</Button><Button size="sm" disabled={!selected.id} onClick={duplicate}><Copy size={13} /> Duplicate</Button><Button size="sm" disabled={!selected.id} onClick={() => setPreviewOpen(true)}><Eye size={13} /> Review</Button>{selected.status === "Scheduled" ? <Button size="sm" disabled={loading} onClick={cancelSchedule}>Cancel schedule</Button> : <Button size="sm" variant="primary" disabled={selected.restricted || selected.status !== "Draft" || !selected.id || loading} onClick={requestApproval}>{loading ? <LoaderCircle size={13} /> : <BadgeCheck size={13} />} Schedule in sandbox</Button>}</div>
          <div className="delivery-unavailable"><Link2Off size={17} /><div><strong>Delivery transport</strong><p>{transport}. Live customer delivery stays disabled.</p></div><Badge tone="amber">{transport.startsWith("live") ? "Live" : "Sandbox"}</Badge></div>
          {selected.restricted && <div className="permission-state campaign-state"><ShieldCheck size={17} /><span><strong>Restricted campaign</strong><small>Only campaign administrators can edit this record or change its audience.</small></span></div>}
          <div className="campaign-grid">
            <section><div className="section-title"><h3>Audience</h3><Users size={15} /></div><div className="audience-card"><div><strong>{selected.audience}</strong><Badge tone="blue">{selected.recipients ?? "—"} recipients</Badge></div><p>Contacts with recorded marketing consent who are not suppressed.</p><button onClick={() => setPreviewOpen(true)}>Preview recipients <ChevronRight size={13} /></button></div></section>
            <section><div className="section-title"><h3>Consent and suppression</h3><ShieldCheck size={15} /></div><div className="consent-stats"><div><strong>{preview?.eligible ?? "—"}</strong><span>Eligible</span></div><div><strong>{preview?.suppressed ?? "—"}</strong><span>Suppressed</span></div><div><strong>{preview?.missing_consent ?? "—"}</strong><span>Missing consent</span></div></div><div className="suppression-note"><Ban size={14} /> Suppressed contacts are always excluded.</div>{deliveries.length ? (
              <div className="campaign-delivery-viz" aria-label="Recorded delivery breakdown">
                <div className="campaign-delivery-bars">
                  {(["delivered", "pending", "failed", "consent", "other"] as const).map((key) => deliveryStats.buckets[key] ? <i key={key} className={`camp-${key}`} style={{ flexGrow: deliveryStats.buckets[key] }} title={`${key}: ${deliveryStats.buckets[key]}`} /> : null)}
                </div>
                <div className="campaign-delivery-legend">
                  {deliveryStats.buckets.delivered ? <span className="camp-delivered">{deliveryStats.buckets.delivered} delivered</span> : null}
                  {deliveryStats.buckets.pending ? <span className="camp-pending">{deliveryStats.buckets.pending} pending</span> : null}
                  {deliveryStats.buckets.failed ? <span className="camp-failed">{deliveryStats.buckets.failed} failed</span> : null}
                  {deliveryStats.buckets.consent ? <span className="camp-consent">{deliveryStats.buckets.consent} consent blocked</span> : null}
                  {deliveryStats.buckets.other ? <span>{deliveryStats.buckets.other} other</span> : null}
                </div>
              </div>
            ) : <p className="detail-copy">No per-recipient delivery rows are stored yet.</p>}</section>
            <section className="campaign-content-section"><div className="section-title"><h3>Message content</h3><Mail size={15} /></div><div className="message-preview"><small>Subject</small><strong>{selected.subject || "No subject"}</strong><p style={{ whiteSpace: "pre-wrap" }}>{selected.body || "No message body is stored."}</p><span>Stored draft · delivery disabled in this workspace</span></div></section>
            <section><div className="section-title"><h3>Schedule</h3><CalendarClock size={15} /></div><div className="schedule-card"><strong>{selected.scheduledAt ? new Date(selected.scheduledAt).toLocaleString() : "Not scheduled"}</strong><span>{selected.status === "Scheduled" ? "Stored schedule" : "A sandbox schedule can be recorded from this draft"}</span></div></section>
          </div>
        </section>
        )}
      </div>

      <Modal open={editorOpen} title={editing ? "Edit campaign" : "New campaign"} description="Create a local campaign draft for review. No message will be delivered." onClose={() => setEditorOpen(false)}>
        <div className="dialog-body campaign-editor"><label className="field"><span>Campaign name</span><input autoFocus value={name} onChange={(event) => setName(event.target.value)} placeholder="Campaign name" /></label><label className="field"><span>Audience segment</span><select value={segmentId} onChange={(event) => setSegmentId(event.target.value)}><option value="">No segment</option>{segments.map((segment) => <option key={segment.id} value={segment.id}>{segment.name}</option>)}</select></label><div className="recipient-preview"><Users size={16} /><span><strong>{editing && preview ? `${preview.eligible} eligible recipients` : "Counted after save"}</strong><small>Consent and suppression come from the saved segment.</small></span></div><label className="field"><span>Subject</span><input value={subject} onChange={(event) => setSubject(event.target.value)} placeholder="Message subject" /></label><label className="field"><span>Content</span><textarea value={content} onChange={(event) => setContent(event.target.value)} /></label><div className="validation-summary"><CheckCircle2 size={16} /><span><strong>Consent rules enabled</strong><small>Suppressed and non-consented contacts stay excluded.</small></span></div></div>
        <div className="dialog-footer"><Button onClick={() => setEditorOpen(false)}>Cancel</Button><Button variant="primary" disabled={name.trim().length < 3 || subject.trim().length < 3} onClick={save}><Save size={14} /> Save draft</Button></div>
      </Modal>

      {previewOpen && <><button className="drawer-backdrop" aria-label="Close campaign review" onClick={() => setPreviewOpen(false)} /><aside className="drawer campaign-review"><div className="drawer-header"><div><h2>Campaign review</h2><p>{selected.name} · Stored preview</p></div><Button size="icon" variant="ghost" aria-label="Close campaign review" onClick={() => setPreviewOpen(false)}><X size={17} /></Button></div><div className="drawer-content"><div className="delivery-unavailable compact"><Link2Off size={16} /><div><strong>{transport}</strong><p>Live customer delivery stays disabled.</p></div></div><section className="drawer-section"><h3>Recipient preview</h3><div className="consent-stats"><div><strong>{preview?.eligible ?? "—"}</strong><span>Eligible</span></div><div><strong>{preview?.suppressed ?? "—"}</strong><span>Suppressed</span></div><div><strong>{preview?.missing_consent ?? "—"}</strong><span>Missing consent</span></div></div>{deliveries.length ? <div className="recipient-list">{deliveries.map((delivery) => {
                const bucket = deliveryBucket(delivery.status);
                return (
                  <div key={delivery.id} className={bucket === "failed" ? "delivery-failed" : bucket === "pending" ? "delivery-pending" : bucket === "consent" ? "delivery-consent" : ""}>
                    <Avatar initials={delivery.email.slice(0, 2).toUpperCase()} tone="blue" />
                    <span><strong>{delivery.email}</strong><small>{delivery.status}</small></span>
                    <Badge tone={deliveryTone(delivery.status)}>{delivery.status}</Badge>
                  </div>
                );
              })}</div> : <p className="detail-copy">No delivery rows are stored for this campaign.</p>}</section><section className="drawer-section"><h3>Content review</h3><div className="message-preview"><small>Subject</small><strong>{selected.subject || "No subject"}</strong><p style={{ whiteSpace: "pre-wrap" }}>{selected.body || "No message body is stored."}</p></div></section></div><div className="drawer-footer"><Button onClick={() => setPreviewOpen(false)}>Close</Button><Button variant="primary" disabled={selected.restricted || selected.status !== "Draft"} onClick={() => { setPreviewOpen(false); requestApproval(); }}>Schedule in sandbox</Button></div></aside></>}
    </main>
  );
}
