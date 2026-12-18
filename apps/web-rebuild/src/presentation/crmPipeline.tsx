import { useMemo, useState, type ReactNode } from "react";
import { AlertCircle, GripVertical } from "lucide-react";
import type { OpportunityRow, StageTotal } from "@/data/crmData";
import { humanize, TERMINAL_STAGES } from "@/data/crmQuery";
import type { PipelineStage } from "@/data/resources";
import { Avatar, Button, Modal } from "./components";
import { formatDate, formatMoney, initialsOf } from "./crmTable";

type Column = { key: string; label: string; configured: boolean; terminal: boolean };

/** Open stages in configured order, then any stored stage that is not configured, then won/lost. */
export function boardColumns(stages: PipelineStage[], present: string[], hideTerminal: boolean): Column[] {
  const configured = stages.filter((stage) => stage.active !== false).sort((a, b) => a.position - b.position);
  const known = new Set(configured.map((stage) => stage.key));
  const open: Column[] = configured
    .filter((stage) => !TERMINAL_STAGES.includes(stage.key))
    .map((stage) => ({ key: stage.key, label: stage.label, configured: true, terminal: false }));
  const extra: Column[] = [...new Set(present)]
    .filter((key) => !known.has(key) && !TERMINAL_STAGES.includes(key))
    .sort()
    .map((key) => ({ key, label: humanize(key), configured: false, terminal: false }));
  const terminal: Column[] = hideTerminal
    ? []
    : TERMINAL_STAGES.map((key) => ({ key, label: stages.find((stage) => stage.key === key)?.label ?? humanize(key), configured: known.has(key) || true, terminal: true }));
  return [...open, ...extra, ...terminal];
}

export type StageMover = {
  busyId: string | null;
  problem: string;
  request: (row: OpportunityRow, stage: string) => void;
  dialog: ReactNode;
};

/** Shared by the board and the detail drawer: one place for terminal confirmation and failure handling. */
export function useStageMover(stages: PipelineStage[], onMove: (row: OpportunityRow, stage: string, lossReason?: string | null) => Promise<void>): StageMover {
  const [busyId, setBusyId] = useState<string | null>(null);
  const [problem, setProblem] = useState("");
  const [pending, setPending] = useState<{ row: OpportunityRow; stage: string; label: string } | null>(null);
  const [lossReason, setLossReason] = useState("");
  async function run(row: OpportunityRow, stage: string, reason?: string | null) {
    setBusyId(row.id);
    setProblem("");
    try {
      await onMove(row, stage, reason);
    } catch (caught) {
      setProblem(`${row.title} was not moved: ${caught instanceof Error ? caught.message : "the request failed"}`);
    } finally {
      setBusyId(null);
    }
  }
  function request(row: OpportunityRow, stage: string) {
    if (stage === row.stage.toLowerCase() || busyId) return;
    const label = stages.find((item) => item.key === stage)?.label ?? humanize(stage);
    if (TERMINAL_STAGES.includes(stage)) {
      setLossReason(row.loss_reason ?? "");
      setPending({ row, stage, label });
      return;
    }
    void run(row, stage);
  }
  const dialog = (
    <Modal open={pending !== null} title={pending ? `Move to ${pending.label}?` : ""} description="Won and lost are final stages. The server checks the move before it is saved." onClose={() => setPending(null)}>
      <div className="dialog-body">
        <p className="detail-copy"><strong>{pending?.row.title}</strong> will be marked {pending?.label.toLowerCase()}.</p>
        {pending?.stage === "lost" ? (
          <div className="field"><label htmlFor="loss-reason"><span>Loss reason <em className="opt">Optional</em></span></label><input id="loss-reason" value={lossReason} maxLength={240} onChange={(event) => setLossReason(event.target.value)} /></div>
        ) : null}
      </div>
      <div className="dialog-footer">
        <Button onClick={() => setPending(null)}>Cancel</Button>
        <Button variant="primary" onClick={() => { const target = pending; setPending(null); if (target) void run(target.row, target.stage, target.stage === "lost" ? lossReason.trim() || null : undefined); }}>Move to {pending?.label}</Button>
      </div>
    </Modal>
  );
  return { busyId, problem, request, dialog };
}

export function OpportunityBoard({
  rows,
  summary,
  stages,
  hideTerminal,
  mover,
  onOpen,
}: {
  rows: OpportunityRow[];
  summary: StageTotal[];
  stages: PipelineStage[];
  hideTerminal: boolean;
  mover: StageMover;
  onOpen: (row: OpportunityRow) => void;
}) {
  const columns = useMemo(() => boardColumns(stages, [...rows.map((row) => row.stage.toLowerCase()), ...summary.map((item) => item.stage)], hideTerminal), [stages, rows, summary, hideTerminal]);
  const [dragging, setDragging] = useState<OpportunityRow | null>(null);
  const [over, setOver] = useState<string | null>(null);
  const { busyId, problem, request } = mover;
  const movable = stages.filter((stage) => stage.active !== false);
  const canDropOn = (column: Column) => movable.some((stage) => stage.key === column.key);

  return (
    <div className="board-wrap">
      {problem ? <div className="auth-error board-error" role="alert"><AlertCircle size={15} />{problem}</div> : null}
      <div className="kanban-board" role="group" aria-label="Opportunity pipeline board" style={{ gridTemplateColumns: `repeat(${columns.length}, minmax(240px, 1fr))` }}>
        {columns.map((column) => {
          const cards = rows.filter((row) => row.stage.toLowerCase() === column.key);
          const totals = summary.filter((item) => item.stage === column.key);
          const count = totals.reduce((sum, item) => sum + item.count, 0);
          const droppable = canDropOn(column);
          return (
            <section
              className={`kanban-column${over === column.key && droppable ? " drop-over" : ""}${column.terminal ? " terminal" : ""}`}
              key={column.key}
              aria-label={`${column.label}, ${count} ${count === 1 ? "deal" : "deals"}`}
              onDragOver={(event) => { if (dragging && droppable) { event.preventDefault(); setOver(column.key); } }}
              onDragLeave={() => setOver((current) => (current === column.key ? null : current))}
              onDrop={(event) => { event.preventDefault(); setOver(null); if (dragging && droppable) request(dragging, column.key); setDragging(null); }}
            >
              <header>
                <strong>{column.label}</strong>
                <span className="kanban-count">{count}</span>
              </header>
              <p className="kanban-total">
                {column.terminal ? "Counted, not valued" : totals.filter((item) => item.valued > 0).length ? totals.filter((item) => item.valued > 0).map((item) => formatMoney(item.value, item.currency)).join(" · ") : "No value recorded"}
              </p>
              {!column.configured ? <p className="kanban-note">Not a configured stage. Deals can move out of it, not into it.</p> : null}
              <div className="kanban-stack">
                {cards.map((row) => (
                  <article className={`kanban-card${busyId === row.id ? " is-busy" : ""}`} key={row.id} draggable={!busyId} onDragStart={(event) => { setDragging(row); event.dataTransfer.effectAllowed = "move"; event.dataTransfer.setData("text/plain", row.id); }} onDragEnd={() => { setDragging(null); setOver(null); }}>
                    <div className="kanban-card-head">
                      <button type="button" className="kanban-card-title" onClick={() => onOpen(row)}><strong>{row.title}</strong></button>
                      <GripVertical size={14} className="kanban-grip" aria-hidden="true" />
                    </div>
                    <p>{[row.company_name, row.contact_name].filter(Boolean).join(" · ") || "No company"}</p>
                    <div className="kanban-meta">
                      <strong className="crm-num">{row.value == null ? "No value" : formatMoney(row.value, row.currency)}</strong>
                      <span>{row.expected_close_date ? formatDate(row.expected_close_date) : "No close date"}</span>
                    </div>
                    <div className="kanban-foot">
                      <span className="crm-owner"><Avatar initials={initialsOf(row.owner_name ?? "?")} size="sm" />{row.owner_name ?? "Unassigned"}</span>
                      <select aria-label={`Move ${row.title} to another stage`} value={row.stage.toLowerCase()} disabled={busyId !== null} onChange={(event) => request(row, event.target.value)}>
                        {!movable.some((stage) => stage.key === row.stage.toLowerCase()) ? <option value={row.stage.toLowerCase()} disabled>{humanize(row.stage)}</option> : null}
                        {movable.map((stage) => <option key={stage.key} value={stage.key}>{stage.label}</option>)}
                      </select>
                    </div>
                    {busyId === row.id ? <span className="kanban-saving" role="status">Saving…</span> : null}
                  </article>
                ))}
                {cards.length === 0 ? <div className="kanban-empty">{count > 0 ? "Not in the loaded page" : "No deals"}</div> : null}
                {count > cards.length && cards.length > 0 ? <p className="kanban-note">Showing {cards.length} of {count}. Narrow the filters or use the table for the rest.</p> : null}
              </div>
            </section>
          );
        })}
      </div>
    </div>
  );
}
