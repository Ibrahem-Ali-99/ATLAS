/** Pure presentation rules for the Analytics workspace. */

export const MAX_RANGE_DAYS = 365;

export function rangeError(start: string, end: string): string {
  if (!start || !end) return "Choose a start and an end date.";
  const days = (Date.parse(end) - Date.parse(start)) / 86_400_000;
  if (days < 0) return "The end date is before the start date.";
  if (days > MAX_RANGE_DAYS) return "Choose a range of one year or less.";
  return "";
}

/** Every UTC day from start to end inclusive, so quiet days show as zero. */
export function daysBetween(start: string, end: string): string[] {
  const days: string[] = [];
  for (let at = Date.parse(start); at <= Date.parse(end); at += 86_400_000) days.push(new Date(at).toISOString().slice(0, 10));
  return days;
}

/** Half-open UTC instants for a range of whole days. */
export function rangeInstants(start: string, end: string): { startedAfter: string; startedBefore: string } {
  return {
    startedAfter: `${start}T00:00:00.000Z`,
    startedBefore: new Date(Date.parse(end) + 86_400_000).toISOString(),
  };
}

export function money(value: number | null, currency: string): string {
  if (value === null) return "No amount";
  try {
    return new Intl.NumberFormat("en-US", { style: "currency", currency, maximumFractionDigits: 0 }).format(value);
  } catch {
    return `${currency} ${Math.round(value).toLocaleString("en-US")}`;
  }
}

export function percent(rate: number | null): string {
  return rate === null ? "Unavailable" : `${Math.round(rate * 1000) / 10}%`;
}

const STAGE_ORDER = ["new", "new_inquiry", "contacted", "qualified", "proposal", "proposal_sent", "negotiation", "unqualified", "won", "lost"];

export type StageRow = { stage: string; terminal: boolean; count: number; amounts: { currency: string; value: number | null }[] };

/** One row per stage, counts summed, amounts kept separate by currency. */
export function stageRows(rows: { stage: string; currency: string; count: number; value: number | null; terminal: boolean }[]): StageRow[] {
  const stages = new Map<string, StageRow>();
  for (const row of rows) {
    const current = stages.get(row.stage) ?? { stage: row.stage, terminal: row.terminal, count: 0, amounts: [] };
    current.count += row.count;
    current.amounts.push({ currency: row.currency, value: row.value });
    stages.set(row.stage, current);
  }
  const rank = (row: StageRow) => {
    const index = STAGE_ORDER.indexOf(row.stage);
    return (row.terminal ? 1000 : 0) + (index < 0 ? STAGE_ORDER.length : index);
  };
  return [...stages.values()].sort((a, b) => rank(a) - rank(b) || a.stage.localeCompare(b.stage));
}
