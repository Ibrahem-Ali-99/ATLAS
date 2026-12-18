import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  Archive,
  Building2,
  CalendarCheck,
  ChevronLeft,
  ChevronRight,
  Columns3,
  Contact,
  Inbox,
  LayoutList,
  MessageSquareText,
  Plus,
  RefreshCw,
  Target,
  type LucideIcon,
} from "lucide-react";
import { archiveCrm, restoreCrm, convertLead, failureMessage, loadTeam, listPipelineStages, createFollowUp, type PipelineStage } from "@/data/resources";
import {
  fetchCrmPage,
  fetchRecord,
  moveOpportunity,
  setTaskState,
  type CrmPage,
  type CrmRow,
  type InquiryRow,
  type LeadRow,
  type OpportunityRow,
  type StageTotal,
  type TaskRow,
} from "@/data/crmData";
import {
  createRequestGate,
  crmTargets,
  defaultQuery,
  filterChips,
  hasActiveFilters,
  PAGE_SIZES,
  PRESETS,
  queryFromTarget,
  SORTS,
  toSearchParams,
  type CrmFilters,
  type CrmQuery,
  type CrmSection,
  type CrmTarget,
} from "@/data/crmQuery";
import { Button, Modal } from "./components";
import { appConfig } from "./appConfig";
import type { ContextKind } from "@/data/assistantContext";
import { RecordDrawer, recordName } from "./crmDetail";
import { ActiveFilters, FilterPanel, FilterToggle, PresetTabs, SearchBox } from "./crmFilters";
import { RecordForm, type MemberOption } from "./crmForms";
import { OpportunityBoard, useStageMover } from "./crmPipeline";
import { DataTable, type RowAction } from "./crmTable";

export type { CrmSection as CRMSection, CrmTarget };

/** What the workspace remembers per section so returning to the CRM restores the same view. */
export type CrmViewState = { query: CrmQuery; view: "table" | "board" };
export type CrmEntry = { section: CrmSection; target: CrmTarget | null; nonce: number };

const SECTIONS: { label: CrmSection; short: string; icon: LucideIcon; singular: string; blurb: string }[] = [
  { label: "Companies", short: "Companies", icon: Building2, singular: "company", blurb: "Accounts, their people, and the work in progress." },
  { label: "Contacts", short: "Contacts", icon: Contact, singular: "contact", blurb: "People, roles, and how the team reaches them." },
  { label: "Leads", short: "Leads", icon: Target, singular: "lead", blurb: "Open prospects, owners, and the next commercial step." },
  { label: "Opportunities", short: "Opportunities", icon: Columns3, singular: "opportunity", blurb: "Deals by stage, value, and expected close." },
  { label: "Tasks", short: "Tasks", icon: CalendarCheck, singular: "task", blurb: "Follow-ups with owners and due dates." },
  { label: "Customer inquiries", short: "Inquiries", icon: Inbox, singular: "inquiry", blurb: "Questions received from customers." },
  { label: "Customer interactions", short: "Interactions", icon: MessageSquareText, singular: "interaction", blurb: "Calls, emails, and notes recorded against leads." },
];

const ARCHIVABLE: CrmSection[] = ["Companies", "Contacts", "Leads", "Opportunities", "Customer inquiries"];

type Opened = { section: CrmSection; row: CrmRow };
type FormState = { section: CrmSection; record: CrmRow | null; defaults: Record<string, unknown> };

export function CRMWorkspace({
  organizationId,
  entry,
  views,
  onViewChange,
  onSectionChange,
  onToast,
  onAskAssistant,
}: {
  onAskAssistant?: (kind: ContextKind, id: string, label: string, section: CrmSection) => void;
  organizationId: string;
  entry: CrmEntry;
  views: Partial<Record<CrmSection, CrmViewState>>;
  onViewChange: (section: CrmSection, state: CrmViewState) => void;
  onSectionChange: (section: CrmSection) => void;
  onToast: (message: string) => void;
  onOpenInbox?: () => void; // kept for the workspace contract; inquiries open in the CRM drawer
}) {
  const initial = (): CrmViewState => {
    if (entry.target && entry.target.section === entry.section) return { query: queryFromTarget(entry.target), view: "table" };
    return views[entry.section] ?? { query: defaultQuery(entry.section), view: "table" };
  };
  const [state, setState] = useState<CrmViewState>(initial);
  const { query, view } = state;
  const section = query.section;
  const meta = SECTIONS.find((item) => item.label === section) ?? SECTIONS[0];
  const [result, setResult] = useState<{ key: string; section: CrmSection; page: CrmPage } | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [selected, setSelected] = useState<string[]>([]);
  const [stack, setStack] = useState<Opened[]>([]);
  const [form, setForm] = useState<FormState | null>(null);
  const [confirmArchive, setConfirmArchive] = useState<{ section: CrmSection; row: CrmRow } | null>(null);
  const [confirmConvert, setConfirmConvert] = useState<LeadRow | null>(null);
  const [members, setMembers] = useState<MemberOption[]>([]);
  const [stages, setStages] = useState<PipelineStage[]>([]);
  const [refresh, setRefresh] = useState(0);
  const [busyTask, setBusyTask] = useState<string | null>(null);
  const gate = useRef(createRequestGate());
  const appliedEntry = useRef("");

  const effectiveQuery = useMemo<CrmQuery>(() => (view === "board" && section === "Opportunities" ? { ...query, page: 1, pageSize: 100 } : query), [query, view, section]);

  // Reference data for owners and stages. Scoped to this mount, which is scoped to one workspace.
  useEffect(() => {
    let cancelled = false;
    loadTeam().then((rows) => { if (!cancelled) setMembers(rows.map((row) => ({ user_id: row.user_id, full_name: row.full_name, email: row.email }))); }).catch(() => undefined);
    listPipelineStages().then((rows) => { if (!cancelled) setStages(rows); }).catch(() => undefined);
    return () => { cancelled = true; };
  }, [organizationId]);
  const currentUserId = members.find((member) => member.email?.toLowerCase() === appConfig.user.email.toLowerCase())?.user_id ?? null;

  // Apply a new deep link or a section change coming from the workspace.
  useEffect(() => {
    const key = `${entry.section}:${entry.nonce}`;
    if (appliedEntry.current === key) return;
    appliedEntry.current = key;
    const next = entry.target && entry.target.section === entry.section ? { query: queryFromTarget(entry.target), view: "table" as const } : (views[entry.section] ?? { query: defaultQuery(entry.section), view: "table" as const });
    setState(next);
    setSelected([]);
    setStack([]);
    setFiltersOpen(false);
    if (entry.target?.recordId) void openRecord(entry.target.section, entry.target.recordId, true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [entry]);
  useEffect(() => {
    if (entry.target?.recordId && stack.length === 0 && appliedEntry.current === `${entry.section}:${entry.nonce}`) return;
  }, [entry, stack.length]);

  // Remember the view so the CRM reopens as the user left it.
  useEffect(() => { onViewChange(section, state); }, [state, section, onViewChange]);

  // Fetch. Only the newest request for this workspace and query may update the screen.
  useEffect(() => {
    const scope = `${organizationId}|${effectiveQuery.section}|${toSearchParams(effectiveQuery).toString()}|${refresh}`;
    const ticket = gate.current.begin(scope);
    setLoading(true);
    setLoadError(null);
    fetchCrmPage(effectiveQuery)
      .then((page) => {
        if (!gate.current.accepts(ticket, scope)) return;
        setResult({ key: scope, section: effectiveQuery.section, page });
        // A page past the end (rows were archived or filters changed elsewhere) falls back to the last page.
        const lastPage = Math.max(1, Math.ceil(page.total / effectiveQuery.pageSize));
        if (effectiveQuery.page > lastPage) setState((current) => ({ ...current, query: { ...current.query, page: lastPage } }));
      })
      .catch((caught: unknown) => { if (gate.current.accepts(ticket, scope)) setLoadError(failureMessage(caught)); })
      .finally(() => { if (gate.current.accepts(ticket, scope)) setLoading(false); });
  }, [organizationId, effectiveQuery, refresh]);
  useEffect(() => () => gate.current.invalidate(), []);

  const page = result && result.section === section ? result.page : null;
  const rows = page?.items ?? [];
  const total = page?.total ?? 0;
  const pageCount = Math.max(1, Math.ceil(total / query.pageSize));

  const update = useCallback((patch: Partial<CrmQuery>, resetPage = true) => {
    setSelected([]);
    setState((current) => ({ ...current, query: { ...current.query, ...patch, page: resetPage ? 1 : (patch.page ?? current.query.page) } }));
  }, []);
  const setFilters = (filters: CrmFilters) => update({ filters });
  const reset = () => update({ search: "", filters: defaultQuery(section).filters });
  const onSort = (key: string) => {
    const base = SORTS[section].find((item) => item.key === key);
    if (query.sort === key) update({ direction: query.direction === "asc" ? "desc" : "asc" });
    else update({ sort: key, direction: base?.defaultDirection ?? "asc" });
  };
  const pickPreset = (id: string) => {
    const preset = PRESETS[section].find((item) => item.id === id);
    if (preset) update({ filters: { ...defaultQuery(section).filters, ...preset.filters } });
  };
  const memberName = (id: string) => members.find((member) => member.user_id === id)?.full_name;
  const stageLabel = (key: string) => stages.find((stage) => stage.key === key)?.label;
  const chipCount = filterChips(section, query.filters).length;
  const filtered = hasActiveFilters(query);

  // --- Records and the detail drawer ------------------------------------------------------

  const current = stack[stack.length - 1] ?? null;
  async function openRecord(target: CrmSection, id: string, replace = false) {
    try {
      const row = await fetchRecord(target, id);
      if (!row) { onToast("That record no longer exists."); return; }
      setStack((existing) => (replace ? [{ section: target, row }] : [...existing, { section: target, row }]));
    } catch (caught) {
      onToast(failureMessage(caught));
    }
  }
  const refreshAll = useCallback(async () => {
    setRefresh((value) => value + 1);
    setStack((existing) => existing);
    const top = stack[stack.length - 1];
    if (top) {
      try {
        const fresh = await fetchRecord(top.section, top.row.id);
        setStack((existing) => existing.map((item, index) => (index === existing.length - 1 ? (fresh ? { ...item, row: fresh } : item) : item)));
      } catch {
        /* the list refresh already reports failures */
      }
    }
  }, [stack]);

  const openFromList = (row: CrmRow) => setStack([{ section, row }]);
  const viewAll = (target: CrmTarget) => {
    setStack([]);
    setState({ query: queryFromTarget(target), view: "table" });
    setSelected([]);
    onSectionChange(target.section);
  };

  const mover = useStageMover(stages, async (row, stageKey, lossReason) => {
    try {
      await moveOpportunity(row.id, stageKey, lossReason);
    } catch (caught) {
      throw new Error(failureMessage(caught));
    }
    onToast(`${row.title} moved to ${stages.find((stage) => stage.key === stageKey)?.label ?? stageKey}`);
    await refreshAll();
  });

  const openForm = (target: CrmSection, record: CrmRow | null) => {
    const defaults: Record<string, unknown> = {};
    if (!record) {
      if (query.filters.company) defaults.company = query.filters.company;
      if (query.filters.contact) defaults.contact = query.filters.contact;
      if (query.filters.lead) defaults.lead = query.filters.lead;
    }
    setForm({ section: target, record, defaults });
  };

  async function archive(target: CrmSection, row: CrmRow) {
    try {
      await archiveCrm(target, row.id);
      setConfirmArchive(null);
      setStack([]);
      onToast(`${recordName(target, row)} was archived`);
      setRefresh((value) => value + 1);
    } catch (caught) {
      setConfirmArchive(null);
      onToast(failureMessage(caught));
    }
  }
  async function restore(target: CrmSection, row: CrmRow) {
    try {
      await restoreCrm(target, row.id);
      onToast(`${recordName(target, row)} was restored`);
      setStack([]);
      setRefresh((value) => value + 1);
    } catch (caught) {
      onToast(failureMessage(caught));
    }
  }
  async function convert(lead: LeadRow) {
    try {
      const outcome = await convertLead(lead.id);
      setConfirmConvert(null);
      onToast(outcome.created ? `${lead.title} was converted to an opportunity` : `${lead.title} already has an opportunity`);
      await refreshAll();
    } catch (caught) {
      setConfirmConvert(null);
      onToast(failureMessage(caught));
    }
  }
  async function archiveSelected() {
    const ids = [...selected];
    const outcomes = await Promise.allSettled(ids.map((id) => archiveCrm(section, id)));
    const failed = outcomes.filter((outcome) => outcome.status === "rejected").length;
    setSelected([]);
    onToast(failed ? `${ids.length - failed} archived, ${failed} could not be archived` : `${ids.length} ${ids.length === 1 ? "record" : "records"} archived`);
    setRefresh((value) => value + 1);
  }
  async function toggleTask(task: TaskRow) {
    if (busyTask) return;
    setBusyTask(task.id);
    try {
      await setTaskState(task.id, { status: task.status === "completed" ? "open" : "completed" });
      setRefresh((value) => value + 1);
    } catch (caught) {
      onToast(failureMessage(caught));
    } finally {
      setBusyTask(null);
    }
  }

  const convertBlocked = (lead: LeadRow): string | null =>
    lead.archived_at ? "Restore this lead before converting it"
      : ["lost", "unqualified"].includes(lead.status) ? "Qualify this lead before converting it"
      : !lead.owner_user_id ? "Assign the lead before converting it" : null;

  const actionsFor = (row: CrmRow): RowAction[] => {
    const archived = Boolean((row as { archived_at?: string | null }).archived_at);
    const items: RowAction[] = [{ label: "Open details", onSelect: () => openFromList(row) }];
    if (section !== "Customer interactions" && !archived) items.push({ label: "Edit", onSelect: () => openForm(section, row) });
    if (section === "Leads") {
      const blocked = convertBlocked(row as LeadRow);
      items.push({ label: "Convert to opportunity", disabled: Boolean(blocked), title: blocked ?? undefined, onSelect: () => setConfirmConvert(row as LeadRow) });
    }
    if (section === "Tasks") items.push({ label: (row as TaskRow).status === "completed" ? "Reopen" : "Mark complete", onSelect: () => void toggleTask(row as TaskRow) });
    if (section === "Customer inquiries" && !archived) {
      items.push({ label: "Create follow-up task", onSelect: () => { void createFollowUp(`Follow up: ${(row as InquiryRow).subject}`, (row as InquiryRow).body).then(() => { onToast("Follow-up task created"); setRefresh((value) => value + 1); }).catch((error: unknown) => onToast(failureMessage(error))); } });
    }
    if (ARCHIVABLE.includes(section)) items.push(archived ? { label: "Restore", onSelect: () => void restore(section, row) } : { label: "Archive", danger: true, onSelect: () => setConfirmArchive({ section, row }) });
    return items;
  };

  const overdue = page?.summary?.overdue ?? 0;
  const boardTotals: StageTotal[] = page?.summary?.by_stage ?? [];
  const showBoard = section === "Opportunities" && view === "board";
  const from = total === 0 ? 0 : (query.page - 1) * query.pageSize + 1;
  const to = Math.min(query.page * query.pageSize, total);
  const noRecordsAtAll = !loading && !loadError && total === 0 && !filtered && !(query.filters.archived !== "exclude");

  return (
    <main className="crm-main">
      <div className="page-heading crm-heading">
        <div>
          <div className="eyebrow"><span className="live-dot" /> {appConfig.organization.name} · CRM</div>
          <h1>{section === "Customer inquiries" ? "Inquiries" : section === "Customer interactions" ? "Interactions" : section}</h1>
          <p>{meta.blurb}</p>
        </div>
        <div className="page-actions">
          {section === "Opportunities" ? (
            <div className="view-switch" role="group" aria-label="Opportunity view">
              <button type="button" className={view === "table" ? "active" : ""} aria-pressed={view === "table"} onClick={() => setState((c) => ({ ...c, view: "table" }))}><LayoutList size={15} aria-hidden="true" /> Table</button>
              <button type="button" className={view === "board" ? "active" : ""} aria-pressed={view === "board"} onClick={() => setState((c) => ({ ...c, view: "board" }))}><Columns3 size={15} aria-hidden="true" /> Board</button>
            </div>
          ) : null}
          <Button variant="primary" onClick={() => openForm(section, null)}><Plus size={16} /> New {meta.singular}</Button>
        </div>
      </div>

      <nav className="crm-tabs" aria-label="CRM sections">
        {SECTIONS.map(({ label, short, icon: Icon }) => (
          <button type="button" className={section === label ? "active" : ""} aria-current={section === label ? "page" : undefined} key={label} onClick={() => {
            if (label === section) return;
            setStack([]);
            setSelected([]);
            setFiltersOpen(false);
            setState(views[label] ?? { query: defaultQuery(label), view: "table" });
            onSectionChange(label);
          }}>
            <Icon size={15} aria-hidden="true" /><span>{short}</span>
          </button>
        ))}
      </nav>

      <section className="panel crm-table-panel" aria-label={`${meta.short} list`}>
        <div className="crm-toolbar">
          <PresetTabs section={section} filters={query.filters} onPick={pickPreset} />
          <div className="crm-toolbar-actions">
            <SearchBox value={query.search} onCommit={(search) => update({ search })} label={`Search ${meta.short.toLowerCase()}`} />
            <FilterToggle open={filtersOpen} count={chipCount} onClick={() => setFiltersOpen((open) => !open)} />
            {selected.length > 0 && ARCHIVABLE.includes(section) ? <Button size="sm" variant="secondary" onClick={() => void archiveSelected()}><Archive size={14} /> Archive {selected.length}</Button> : null}
          </div>
        </div>
        {filtersOpen ? (
          <div id="crm-filter-region">
            <FilterPanel section={section} filters={query.filters} onChange={setFilters} members={members} stages={stages} knownStages={boardTotals.map((item) => item.stage)} />
          </div>
        ) : null}
        <ActiveFilters section={section} filters={query.filters} search={query.search} onChange={setFilters} onClearSearch={() => update({ search: "" })} onReset={reset} context={{ memberName, stageLabel }} />
        {section === "Tasks" && overdue > 0 && !query.filters.overdue ? (
          <div className="crm-note-bar"><AlertCircle size={14} aria-hidden="true" /> {overdue} {overdue === 1 ? "task is" : "tasks are"} overdue in this view. <button type="button" className="text-button" onClick={() => update({ filters: { ...query.filters, overdue: true } })}>Show only overdue</button></div>
        ) : null}

        {loadError ? (
          <div className="crm-empty" role="alert">
            <AlertCircle size={24} />
            <strong>These records could not be loaded</strong>
            <p>{loadError}</p>
            <Button size="sm" onClick={() => setRefresh((value) => value + 1)}><RefreshCw size={14} /> Try again</Button>
          </div>
        ) : showBoard ? (
          loading && !page ? <div className="crm-empty" role="status"><strong>Loading the pipeline…</strong></div> : (
            <OpportunityBoard rows={rows as OpportunityRow[]} summary={boardTotals} stages={stages} hideTerminal={query.filters.open === true} mover={mover} onOpen={(row) => openFromList(row)} />
          )
        ) : (
          <>
            {total === 0 && !loading ? (
              <div className="crm-empty">
                <meta.icon size={24} />
                <strong>{noRecordsAtAll ? `No ${meta.short.toLowerCase()} yet` : "Nothing matches these filters"}</strong>
                <p>{noRecordsAtAll ? `Records you add appear here. Nothing is pre-filled with sample customers.` : "Remove a filter or change the search to see more records."}</p>
                {noRecordsAtAll ? <Button size="sm" variant="primary" onClick={() => openForm(section, null)}><Plus size={14} /> New {meta.singular}</Button> : <Button size="sm" onClick={reset}>Reset filters</Button>}
              </div>
            ) : (
              <DataTable
                section={section}
                rows={rows}
                loading={loading}
                sort={query.sort}
                direction={query.direction}
                onSort={onSort}
                openId={current?.section === section ? current.row.id : null}
                onOpen={openFromList}
                selectable={ARCHIVABLE.includes(section)}
                selected={selected}
                onSelect={setSelected}
                actions={actionsFor}
                label={`${meta.short} records`}
                leading={section === "Tasks" ? (row) => (
                  <input type="checkbox" aria-label={`${(row as TaskRow).status === "completed" ? "Reopen" : "Complete"} ${(row as TaskRow).title}`} checked={(row as TaskRow).status === "completed"} disabled={busyTask === row.id} onChange={() => void toggleTask(row as TaskRow)} />
                ) : undefined}
              />
            )}
            <div className="crm-pagination">
              <span aria-live="polite">{total ? `${from.toLocaleString("en-US")}–${to.toLocaleString("en-US")} of ${total.toLocaleString("en-US")}` : "0 records"}{loading && page ? " · updating" : ""}</span>
              <div>
                <label className="crm-pagesize"><span className="sr-only">Rows per page</span><select value={query.pageSize} onChange={(event) => update({ pageSize: Number(event.target.value) })}>{PAGE_SIZES.map((size) => <option key={size} value={size}>{size} per page</option>)}</select></label>
                <Button size="icon" variant="ghost" disabled={query.page <= 1} aria-label="Previous page" onClick={() => update({ page: query.page - 1 }, false)}><ChevronLeft size={15} /></Button>
                <span>Page {query.page} of {pageCount}</span>
                <Button size="icon" variant="ghost" disabled={query.page >= pageCount} aria-label="Next page" onClick={() => update({ page: query.page + 1 }, false)}><ChevronRight size={15} /></Button>
              </div>
            </div>
          </>
        )}
      </section>

      {current ? (
        <RecordDrawer
          section={current.section}
          row={current.row}
          canGoBack={stack.length > 1}
          stages={stages}
          mover={mover}
          onBack={() => setStack((existing) => existing.slice(0, -1))}
          onClose={() => setStack([])}
          onOpenRelated={(target, id) => void openRecord(target, id)}
          onViewAll={viewAll}
          onEdit={() => openForm(current.section, current.row)}
          onArchive={() => setConfirmArchive({ section: current.section, row: current.row })}
          onRestore={() => void restore(current.section, current.row)}
          onConvert={() => setConfirmConvert(current.row as LeadRow)}
          onChanged={() => setRefresh((value) => value + 1)}
          onToast={onToast}
          onAskAssistant={onAskAssistant ? (kind, id, label) => onAskAssistant(kind, id, label, current.section) : undefined}
        />
      ) : null}
      {mover.dialog}

      {form ? (
        <RecordForm
          key={`${form.section}:${form.record?.id ?? "new"}`}
          section={form.section}
          record={form.record}
          defaults={form.defaults}
          members={members}
          stages={stages}
          currentUserId={currentUserId}
          singular={SECTIONS.find((item) => item.label === form.section)?.singular ?? "record"}
          onClose={() => setForm(null)}
          onSaved={(message) => { setForm(null); onToast(message); void refreshAll(); }}
        />
      ) : null}

      <Modal open={confirmArchive !== null} title="Archive this record?" description="Archived records leave active views and can be restored later." onClose={() => setConfirmArchive(null)}>
        <div className="confirm-content"><Archive size={20} /><p><strong>{confirmArchive ? recordName(confirmArchive.section, confirmArchive.row) : ""}</strong> and its history stay available under archived records.</p></div>
        <div className="dialog-footer"><Button onClick={() => setConfirmArchive(null)}>Cancel</Button><Button variant="danger" onClick={() => confirmArchive && void archive(confirmArchive.section, confirmArchive.row)}>Archive</Button></div>
      </Modal>
      <Modal open={confirmConvert !== null} title="Convert this lead?" description="Creates an opportunity from the lead. Its company and contact stay attached." onClose={() => setConfirmConvert(null)}>
        <div className="confirm-content"><Columns3 size={20} /><p><strong>{confirmConvert?.title}</strong> becomes a pipeline opportunity. If one already exists, it is reused.</p></div>
        <div className="dialog-footer"><Button onClick={() => setConfirmConvert(null)}>Cancel</Button><Button variant="primary" onClick={() => confirmConvert && void convert(confirmConvert)}>Convert</Button></div>
      </Modal>
    </main>
  );
}

export { crmTargets };
