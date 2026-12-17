import { useEffect, useState, type ReactNode } from "react";
import { ArrowDown, ArrowUp, ChevronsUpDown, MoreHorizontal } from "lucide-react";
import type { CompanyRow, ContactRow, CrmRow, InquiryRow, InteractionRow, LeadRow, OpportunityRow, TaskRow } from "@/data/crmData";
import { humanize, SORTS, type CrmSection, type Direction } from "@/data/crmQuery";
import { relativeTime } from "@/data/resources";
import { Avatar, Badge, type Tone } from "./components";

export function initialsOf(name: string): string {
  return (
    name
      .split(/\s+/)
      .filter(Boolean)
      .map((part) => part[0])
      .join("")
      .slice(0, 2)
      .toUpperCase() || "?"
  );
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return date.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
}

export function formatMoney(value: number | null, currency: string): string {
  if (value == null) return "No value";
  return `${currency} ${Math.round(value).toLocaleString("en-US")}`;
}

export const LEAD_TONE: Record<string, Tone> = { new: "blue", contacted: "amber", qualified: "green", unqualified: "neutral", won: "green", lost: "red" };
export const PRIORITY_TONE: Record<string, Tone> = { urgent: "red", high: "amber", normal: "neutral", low: "neutral" };
export function stageTone(stage: string): Tone {
  const key = stage.toLowerCase();
  if (key === "won") return "green";
  if (key === "lost") return "red";
  return "blue";
}

function daysFrom(iso: string): number {
  return Math.floor((Date.now() - new Date(iso).getTime()) / 86400000);
}

function Primary({ name, sub, onOpen, tone, avatar = true }: { name: string; sub?: string | null; onOpen: () => void; tone?: Tone; avatar?: boolean }) {
  return (
    <button type="button" className="crm-primary-cell" onClick={onOpen}>
      {avatar ? <Avatar initials={initialsOf(name)} tone={tone ?? "neutral"} size="sm" /> : null}
      <span><strong>{name}</strong>{sub ? <small>{sub}</small> : null}</span>
    </button>
  );
}

function Muted({ children }: { children: ReactNode }) {
  return <span className="crm-muted">{children}</span>;
}

function Person({ name }: { name: string | null }) {
  if (!name) return <Muted>Unassigned</Muted>;
  return <span className="crm-owner"><Avatar initials={initialsOf(name)} size="sm" />{name}</span>;
}

export type Column = {
  key: string;
  header: string;
  sort?: string;
  numeric?: boolean;
  width: string;
  hideBelow?: "narrow";
  cell: (row: CrmRow, open: () => void) => ReactNode;
};

const updated = (row: { updated_at: string }) => <span className="crm-date">{relativeTime(row.updated_at)}</span>;

export const COLUMNS: Record<CrmSection, Column[]> = {
  Companies: [
    { key: "name", header: "Company", sort: "name", width: "minmax(200px,1.6fr)", cell: (r, open) => { const c = r as CompanyRow; return <Primary name={c.name} sub={c.website} onOpen={open} />; } },
    { key: "industry", header: "Industry", sort: "industry", width: "minmax(110px,1fr)", cell: (r) => { const c = r as CompanyRow; return c.industry ? <span>{c.industry}</span> : <Muted>Not set</Muted>; } },
    { key: "contacts", header: "Contacts", sort: "contacts", numeric: true, width: "84px", cell: (r) => <span className="crm-num">{(r as CompanyRow).contact_count}</span> },
    { key: "leads", header: "Active leads", numeric: true, width: "96px", cell: (r) => <span className="crm-num">{(r as CompanyRow).active_lead_count}</span> },
    { key: "deals", header: "Open deals", sort: "opportunities", numeric: true, width: "92px", cell: (r) => <span className="crm-num">{(r as CompanyRow).open_opportunity_count}</span> },
    { key: "updated", header: "Updated", sort: "updated", width: "96px", cell: (r) => updated(r as CompanyRow) },
  ],
  Contacts: [
    { key: "name", header: "Contact", sort: "name", width: "minmax(190px,1.4fr)", cell: (r, open) => { const c = r as ContactRow; return <Primary name={c.full_name} sub={c.title} onOpen={open} />; } },
    { key: "company", header: "Company", sort: "company", width: "minmax(140px,1.1fr)", cell: (r) => { const c = r as ContactRow; return c.company_name ? <span>{c.company_name}</span> : <Muted>No company</Muted>; } },
    { key: "email", header: "Email", width: "minmax(170px,1.2fr)", cell: (r) => { const c = r as ContactRow; return c.email ? <a className="crm-link" href={`mailto:${c.email}`}>{c.email}</a> : <Muted>Not recorded</Muted>; } },
    { key: "phone", header: "Phone", width: "120px", hideBelow: "narrow", cell: (r) => { const c = r as ContactRow; return c.phone ? <span className="crm-num-left">{c.phone}</span> : <Muted>Not recorded</Muted>; } },
    { key: "updated", header: "Updated", sort: "updated", width: "96px", cell: (r) => updated(r as ContactRow) },
  ],
  Leads: [
    { key: "title", header: "Lead", sort: "title", width: "minmax(200px,1.5fr)", cell: (r, open) => { const l = r as LeadRow; return <Primary name={l.title} sub={l.source ? `Source: ${l.source}` : null} onOpen={open} tone={LEAD_TONE[l.status]} />; } },
    { key: "status", header: "Status", sort: "status", width: "112px", cell: (r) => { const l = r as LeadRow; return <Badge tone={LEAD_TONE[l.status] ?? "neutral"}>{humanize(l.status)}</Badge>; } },
    { key: "company", header: "Company", sort: "company", width: "minmax(150px,1.1fr)", cell: (r) => { const l = r as LeadRow; return l.company_name ? <span className="crm-stack"><span>{l.company_name}</span>{l.contact_name ? <small>{l.contact_name}</small> : null}</span> : <Muted>No company</Muted>; } },
    { key: "owner", header: "Owner", sort: "owner", width: "minmax(130px,0.9fr)", cell: (r) => <Person name={(r as LeadRow).owner_name} /> },
    { key: "activity", header: "Last activity", sort: "activity", width: "110px", cell: (r) => { const l = r as LeadRow; return l.last_activity_at ? <span className="crm-date">{relativeTime(l.last_activity_at)}</span> : <Muted>None recorded</Muted>; } },
    { key: "updated", header: "Updated", sort: "updated", width: "96px", hideBelow: "narrow", cell: (r) => updated(r as LeadRow) },
  ],
  Opportunities: [
    { key: "title", header: "Deal", sort: "title", width: "minmax(200px,1.5fr)", cell: (r, open) => { const o = r as OpportunityRow; return <Primary name={o.title} sub={o.lead_title ? `From lead: ${o.lead_title}` : null} onOpen={open} tone={stageTone(o.stage)} />; } },
    { key: "stage", header: "Stage", sort: "stage", width: "112px", cell: (r) => { const o = r as OpportunityRow; return <Badge tone={stageTone(o.stage)}>{humanize(o.stage)}</Badge>; } },
    { key: "value", header: "Value", sort: "value", numeric: true, width: "128px", cell: (r) => { const o = r as OpportunityRow; return o.value == null ? <Muted>No value</Muted> : <span className="crm-num">{formatMoney(o.value, o.currency)}</span>; } },
    { key: "company", header: "Company", sort: "company", width: "minmax(150px,1.1fr)", cell: (r) => { const o = r as OpportunityRow; return o.company_name ? <span className="crm-stack"><span>{o.company_name}</span>{o.contact_name ? <small>{o.contact_name}</small> : null}</span> : <Muted>No company</Muted>; } },
    { key: "owner", header: "Owner", width: "minmax(130px,0.9fr)", hideBelow: "narrow", cell: (r) => <Person name={(r as OpportunityRow).owner_name} /> },
    { key: "close", header: "Expected close", sort: "close", width: "120px", cell: (r) => { const o = r as OpportunityRow; if (!o.expected_close_date) return <Muted>Not set</Muted>; const late = !["won", "lost"].includes(o.stage.toLowerCase()) && new Date(o.expected_close_date).getTime() < new Date().setUTCHours(0, 0, 0, 0); return <span className={late ? "crm-date crm-late" : "crm-date"}>{formatDate(o.expected_close_date)}{late ? " · past" : ""}</span>; } },
  ],
  Tasks: [
    { key: "title", header: "Task", sort: "title", width: "minmax(220px,1.7fr)", cell: (r, open) => { const t = r as TaskRow; const link = t.opportunity_title ?? t.lead_title ?? t.contact_name; return <Primary name={t.title} sub={link} onOpen={open} avatar={false} />; } },
    { key: "priority", header: "Priority", sort: "priority", width: "92px", cell: (r) => { const t = r as TaskRow; return <Badge tone={PRIORITY_TONE[t.priority] ?? "neutral"}>{humanize(t.priority)}</Badge>; } },
    { key: "status", header: "Status", sort: "status", width: "108px", cell: (r) => <span>{humanize((r as TaskRow).status)}</span> },
    { key: "due", header: "Due", sort: "due", width: "132px", cell: (r) => { const t = r as TaskRow; if (!t.due_at) return <Muted>No deadline</Muted>; return <span className={t.overdue ? "crm-date crm-late" : "crm-date"}>{formatDate(t.due_at)}{t.overdue ? ` · ${Math.max(1, daysFrom(t.due_at))}d overdue` : ""}</span>; } },
    { key: "assignee", header: "Assignee", width: "minmax(130px,0.9fr)", cell: (r) => <Person name={(r as TaskRow).assignee_name} /> },
  ],
  "Customer inquiries": [
    { key: "subject", header: "Inquiry", sort: "subject", width: "minmax(240px,2fr)", cell: (r, open) => { const i = r as InquiryRow; return <Primary name={i.subject} sub={i.body.length > 90 ? `${i.body.slice(0, 90)}…` : i.body} onOpen={open} avatar={false} />; } },
    { key: "company", header: "Company", sort: "company", width: "minmax(140px,1fr)", cell: (r) => { const i = r as InquiryRow; return i.company_name ? <span>{i.company_name}</span> : <Muted>No company</Muted>; } },
    { key: "lead", header: "Lead", width: "minmax(140px,1fr)", cell: (r) => { const i = r as InquiryRow; return i.lead_title ? <span>{i.lead_title}</span> : <Muted>Not linked</Muted>; } },
    { key: "created", header: "Received", sort: "created", width: "110px", cell: (r) => <span className="crm-date">{relativeTime((r as InquiryRow).created_at)}</span> },
  ],
  "Customer interactions": [
    { key: "kind", header: "Type", sort: "kind", width: "92px", cell: (r) => { const i = r as InteractionRow; return <Badge tone={i.kind === "call" ? "purple" : i.kind === "email" ? "blue" : "neutral"}>{humanize(i.kind)}</Badge>; } },
    { key: "body", header: "Summary", width: "minmax(240px,2fr)", cell: (r, open) => { const i = r as InteractionRow; return <Primary name={i.body.length > 110 ? `${i.body.slice(0, 110)}…` : i.body} onOpen={open} avatar={false} />; } },
    { key: "lead", header: "Lead", width: "minmax(140px,1fr)", cell: (r) => <span>{(r as InteractionRow).lead_title ?? ""}</span> },
    { key: "company", header: "Company", width: "minmax(130px,1fr)", hideBelow: "narrow", cell: (r) => { const i = r as InteractionRow; return i.company_name ? <span>{i.company_name}</span> : <Muted>No company</Muted>; } },
    { key: "author", header: "Recorded by", width: "minmax(120px,0.9fr)", hideBelow: "narrow", cell: (r) => <Person name={(r as InteractionRow).author_name} /> },
    { key: "created", header: "When", sort: "created", width: "100px", cell: (r) => <span className="crm-date">{relativeTime((r as InteractionRow).created_at)}</span> },
  ],
};

export type RowAction = { label: string; onSelect: () => void; disabled?: boolean; title?: string; danger?: boolean };

export function DataTable({
  section,
  rows,
  loading,
  sort,
  direction,
  onSort,
  openId,
  onOpen,
  selectable,
  selected,
  onSelect,
  actions,
  leading,
  label,
}: {
  section: CrmSection;
  rows: CrmRow[];
  loading: boolean;
  sort: string;
  direction: Direction;
  onSort: (key: string) => void;
  openId: string | null;
  onOpen: (row: CrmRow) => void;
  selectable: boolean;
  selected: string[];
  onSelect: (ids: string[]) => void;
  actions: (row: CrmRow) => RowAction[];
  leading?: (row: CrmRow) => ReactNode;
  label: string;
}) {
  const columns = COLUMNS[section];
  const [menuId, setMenuId] = useState<string | null>(null);
  useEffect(() => {
    if (!menuId) return;
    const close = () => setMenuId(null);
    const onKey = (event: KeyboardEvent) => { if (event.key === "Escape") close(); };
    window.addEventListener("pointerdown", close);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("pointerdown", close);
      window.removeEventListener("keydown", onKey);
    };
  }, [menuId]);
  const lead = selectable || leading ? "32px " : "";
  const template = `${lead}${columns.map((column) => column.width).join(" ")} 36px`;
  const sortLabel = (key?: string) => SORTS[section].find((item) => item.key === key)?.label ?? "";
  const allSelected = rows.length > 0 && rows.every((row) => selected.includes(row.id));
  return (
    <div className="crm-table-scroll">
      <div className="crm-table" role="table" aria-label={label} aria-busy={loading} aria-rowcount={rows.length}>
        <div className="crm-table-row crm-table-head" role="row" style={{ gridTemplateColumns: template }}>
          {selectable ? (
            <span role="columnheader"><input type="checkbox" aria-label="Select all rows on this page" checked={allSelected} onChange={(event) => onSelect(event.target.checked ? [...new Set([...selected, ...rows.map((row) => row.id)])] : selected.filter((id) => !rows.some((row) => row.id === id)))} /></span>
          ) : leading ? <span role="columnheader"><span className="sr-only">Done</span></span> : null}
          {columns.map((column) => {
            const active = column.sort !== undefined && column.sort === sort;
            return (
              <span key={column.key} role="columnheader" aria-sort={active ? (direction === "asc" ? "ascending" : "descending") : column.sort ? "none" : undefined} className={`${column.numeric ? "crm-right" : ""} ${column.hideBelow ?? ""}`}>
                {column.sort ? (
                  <button type="button" onClick={() => onSort(column.sort as string)} title={`Sort by ${sortLabel(column.sort).toLowerCase()}`}>
                    {column.header}
                    {active ? (direction === "asc" ? <ArrowUp size={12} /> : <ArrowDown size={12} />) : <ChevronsUpDown size={11} className="crm-sort-idle" />}
                  </button>
                ) : column.header}
              </span>
            );
          })}
          <span role="columnheader"><span className="sr-only">Actions</span></span>
        </div>
        {loading && rows.length === 0 ? (
          <div role="status" aria-label="Loading records">
            {[1, 2, 3, 4, 5, 6].map((item) => <div className="crm-table-row skeleton-row" key={item} style={{ gridTemplateColumns: template }}><i /><i /><i /><i /><i /></div>)}
          </div>
        ) : (
          rows.map((row) => {
            const open = () => onOpen(row);
            const menu = actions(row);
            return (
              <div className={`crm-table-row${row.id === openId ? " is-open" : ""}`} role="row" key={row.id} style={{ gridTemplateColumns: template }} onClick={(event) => { if (!(event.target as HTMLElement).closest("button, a, input, select, label, [role=menu]")) open(); }}>
                {selectable ? (
                  <span role="cell"><input type="checkbox" aria-label={`Select ${(row as { title?: string; name?: string; full_name?: string; subject?: string }).title ?? (row as { name?: string }).name ?? (row as { full_name?: string }).full_name ?? (row as { subject?: string }).subject ?? "row"}`} checked={selected.includes(row.id)} onChange={(event) => onSelect(event.target.checked ? [...selected, row.id] : selected.filter((id) => id !== row.id))} /></span>
                ) : leading ? <span role="cell">{leading(row)}</span> : null}
                {columns.map((column) => (
                  <span key={column.key} role="cell" className={`${column.numeric ? "crm-right" : ""} ${column.hideBelow ?? ""}`}>{column.cell(row, open)}</span>
                ))}
                <span role="cell" className="crm-row-actions" onPointerDown={(event) => event.stopPropagation()}>
                  <button type="button" className="crm-more" aria-label={`Actions for ${(row as { title?: string }).title ?? (row as { name?: string }).name ?? (row as { full_name?: string }).full_name ?? (row as { subject?: string }).subject ?? "record"}`} aria-haspopup="menu" aria-expanded={menuId === row.id} onClick={() => setMenuId((current) => (current === row.id ? null : row.id))}>
                    <MoreHorizontal size={16} />
                  </button>
                  {menuId === row.id ? (
                    <div className="menu crm-row-menu" role="menu">
                      {menu.map((item) => (
                        <button key={item.label} type="button" role="menuitem" disabled={item.disabled} title={item.title} className={item.danger ? "danger" : undefined} onClick={() => { setMenuId(null); item.onSelect(); }}>
                          <span>{item.label}</span>
                        </button>
                      ))}
                    </div>
                  ) : null}
                </span>
              </div>
            );
          })
        )}
      </div>
    </div>
  );
}
