import { useEffect, useState } from "react";
import { Filter, RotateCcw, Search, X } from "lucide-react";
import {
  activePreset,
  dateLabel,
  FILTERS_BY_SECTION,
  filterChips,
  humanize,
  INTERACTION_KINDS,
  LEAD_STATUSES,
  PRESETS,
  TASK_PRIORITIES,
  TASK_STATUSES,
  type ChipContext,
  type CrmFilters,
  type CrmSection,
  type EntityRef,
} from "@/data/crmQuery";
import type { PipelineStage } from "@/data/resources";
import { Button } from "./components";
import { EntityPicker, type MemberOption } from "./crmForms";

/** Debounced search box. The committed value is what drives the server query. */
export function SearchBox({ value, onCommit, label }: { value: string; onCommit: (next: string) => void; label: string }) {
  const [draft, setDraft] = useState(value);
  useEffect(() => setDraft(value), [value]);
  useEffect(() => {
    if (draft === value) return;
    const timer = window.setTimeout(() => onCommit(draft), 280);
    return () => window.clearTimeout(timer);
  }, [draft, value, onCommit]);
  return (
    <label className="crm-search">
      <Search size={15} aria-hidden="true" />
      <input value={draft} onChange={(event) => setDraft(event.target.value)} placeholder={label} aria-label={label} onKeyDown={(event) => { if (event.key === "Enter") onCommit(draft); }} />
      {draft ? <button type="button" aria-label="Clear search" onClick={() => { setDraft(""); onCommit(""); }}><X size={14} /></button> : null}
    </label>
  );
}

export function PresetTabs({ section, filters, onPick }: { section: CrmSection; filters: CrmFilters; onPick: (presetId: string) => void }) {
  const current = activePreset(section, filters);
  return (
    <div className="crm-presets" role="group" aria-label="Saved views">
      {PRESETS[section].map((preset) => (
        <button key={preset.id} type="button" aria-pressed={current === preset.id} className={current === preset.id ? "active" : ""} onClick={() => onPick(preset.id)}>{preset.label}</button>
      ))}
    </div>
  );
}

function Toggle({ id, label, checked, onChange }: { id: string; label: string; checked: boolean; onChange: (next: boolean) => void }) {
  return (
    <label className="crm-check" htmlFor={id}><input id={id} type="checkbox" checked={checked} onChange={(event) => onChange(event.target.checked)} /><span>{label}</span></label>
  );
}

function MultiCheck({ legend, options, selected, onChange }: { legend: string; options: readonly string[]; selected: string[]; onChange: (next: string[]) => void }) {
  return (
    <fieldset className="crm-fieldset">
      <legend>{legend}</legend>
      <div>
        {options.map((option) => (
          <label className="crm-check" key={option}>
            <input type="checkbox" checked={selected.includes(option)} onChange={(event) => onChange(event.target.checked ? [...selected, option] : selected.filter((item) => item !== option))} />
            <span>{humanize(option)}</span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}

export function FilterPanel({
  section,
  filters,
  onChange,
  members,
  stages,
  knownStages,
}: {
  section: CrmSection;
  filters: CrmFilters;
  onChange: (next: CrmFilters) => void;
  members: MemberOption[];
  stages: PipelineStage[];
  knownStages: string[];
}) {
  const has = (key: keyof CrmFilters) => FILTERS_BY_SECTION[section].includes(key);
  const patch = (next: Partial<CrmFilters>) => onChange({ ...filters, ...next });
  const stageKeys = [...new Set([...stages.map((stage) => stage.key), ...knownStages])];
  const ownerLabel = section === "Tasks" ? "Assignee" : "Owner";
  const entity = (key: "company" | "contact" | "lead", label: string, kind: "company" | "contact" | "lead") => has(key) && (
    <div className="field" key={key}>
      <label htmlFor={`f-${key}`}><span>{label}</span></label>
      <EntityPicker kind={kind} inputId={`f-${key}`} value={filters[key]} onChange={(next: EntityRef | null) => patch({ [key]: next } as Partial<CrmFilters>)} placeholder={`Any ${kind}`} />
    </div>
  );
  return (
    <div className="crm-filter-panel" role="region" aria-label={`${section} filters`}>
      {has("status") && section === "Leads" ? <MultiCheck legend="Status" options={LEAD_STATUSES} selected={filters.status} onChange={(status) => patch({ status })} /> : null}
      {has("status") && section === "Tasks" ? <MultiCheck legend="Status" options={TASK_STATUSES} selected={filters.status} onChange={(status) => patch({ status })} /> : null}
      {has("priority") ? <MultiCheck legend="Priority" options={TASK_PRIORITIES} selected={filters.priority} onChange={(priority) => patch({ priority })} /> : null}
      {has("kind") ? <MultiCheck legend="Type" options={INTERACTION_KINDS} selected={filters.kind} onChange={(kind) => patch({ kind })} /> : null}
      {has("stage") ? (
        <fieldset className="crm-fieldset">
          <legend>Stage</legend>
          <div>
            {stageKeys.map((key) => (
              <label className="crm-check" key={key}>
                <input type="checkbox" checked={filters.stage.includes(key)} onChange={(event) => patch({ stage: event.target.checked ? [...filters.stage, key] : filters.stage.filter((item) => item !== key) })} />
                <span>{stages.find((stage) => stage.key === key)?.label ?? humanize(key)}</span>
              </label>
            ))}
          </div>
        </fieldset>
      ) : null}
      {has("ownerId") ? (
        <div className="field">
          <label htmlFor="f-owner"><span>{ownerLabel}</span></label>
          <select id="f-owner" value={filters.ownerId ?? ""} disabled={filters.unassigned} onChange={(event) => patch({ ownerId: event.target.value || null })}>
            <option value="">Anyone</option>
            {members.map((member) => <option key={member.user_id} value={member.user_id}>{member.full_name}</option>)}
          </select>
        </div>
      ) : null}
      {entity("company", "Company", "company")}
      {entity("contact", "Contact", "contact")}
      {entity("lead", "Lead", "lead")}
      {has("currency") ? (
        <div className="field"><label htmlFor="f-currency"><span>Currency</span></label><input id="f-currency" maxLength={3} value={filters.currency ?? ""} placeholder="USD" onChange={(event) => patch({ currency: event.target.value.length === 3 ? event.target.value.toUpperCase() : event.target.value ? filters.currency : null })} /></div>
      ) : null}
      {has("industry") ? (
        <div className="field"><label htmlFor="f-industry"><span>Industry</span></label><input id="f-industry" value={filters.industry ?? ""} placeholder="Exact industry name" onChange={(event) => patch({ industry: event.target.value.trim() || null })} /></div>
      ) : null}
      {has("dateFrom") ? (
        <div className="field-range">
          <div className="field"><label htmlFor="f-from"><span>{dateLabel(section)} from</span></label><input id="f-from" type="date" value={filters.dateFrom ?? ""} max={filters.dateTo ?? undefined} onChange={(event) => patch({ dateFrom: event.target.value || null })} /></div>
          <div className="field"><label htmlFor="f-to"><span>{dateLabel(section)} to</span></label><input id="f-to" type="date" value={filters.dateTo ?? ""} min={filters.dateFrom ?? undefined} onChange={(event) => patch({ dateTo: event.target.value || null })} /></div>
        </div>
      ) : null}
      <div className="crm-toggles">
        {has("unassigned") ? <Toggle id="f-unassigned" label={section === "Tasks" ? "Unassigned only" : "No owner only"} checked={filters.unassigned} onChange={(unassigned) => patch({ unassigned, ownerId: unassigned ? null : filters.ownerId })} /> : null}
        {has("overdue") ? <Toggle id="f-overdue" label="Overdue only" checked={filters.overdue} onChange={(overdue) => patch({ overdue })} /> : null}
        {has("pastClose") ? <Toggle id="f-past" label="Past expected close date" checked={filters.pastClose} onChange={(pastClose) => patch({ pastClose })} /> : null}
        {has("archived") ? <Toggle id="f-archived" label="Show archived records only" checked={filters.archived === "only"} onChange={(checked) => patch({ archived: checked ? "only" : "exclude" })} /> : null}
      </div>
    </div>
  );
}

export function ActiveFilters({ section, filters, search, onChange, onClearSearch, onReset, context }: { section: CrmSection; filters: CrmFilters; search: string; onChange: (next: CrmFilters) => void; onClearSearch: () => void; onReset: () => void; context: ChipContext }) {
  const chips = filterChips(section, filters, context);
  if (!chips.length && !search.trim()) return null;
  return (
    <div className="crm-chips" role="group" aria-label="Active filters">
      {search.trim() ? <span className="crm-chip">Search: “{search.trim()}”<button type="button" aria-label="Remove search" onClick={onClearSearch}><X size={12} /></button></span> : null}
      {chips.map((chip) => (
        <span className="crm-chip" key={chip.id}>{chip.label}<button type="button" aria-label={`Remove filter ${chip.label}`} onClick={() => onChange(chip.clear(filters))}><X size={12} /></button></span>
      ))}
      <button type="button" className="crm-reset" onClick={onReset}><RotateCcw size={12} /> Reset all</button>
    </div>
  );
}

export function FilterToggle({ open, count, onClick }: { open: boolean; count: number; onClick: () => void }) {
  return (
    <Button size="sm" variant={count ? "primary" : "secondary"} aria-expanded={open} aria-controls="crm-filter-region" onClick={onClick}>
      <Filter size={14} /> Filters{count ? ` · ${count}` : ""}
    </Button>
  );
}
