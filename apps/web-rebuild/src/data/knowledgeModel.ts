// Pure model for the Knowledge workspace: how a stored document maps to the lifecycle the
// interface shows, and the client-side file checks. Everything is derived from fields the API
// returns; nothing here estimates progress.

export type DocumentRecord = {
  status: string;
  error_message: string | null;
  archived_at?: string | null;
  source_metadata?: Record<string, unknown>;
};

export type Lifecycle = "searchable" | "queued" | "indexing" | "replacing" | "failed" | "replacement_failed" | "archived";

export type StatusTone = "green" | "blue" | "red" | "amber" | "neutral";

export const LIFECYCLE: Record<Lifecycle, { label: string; tone: StatusTone; busy: boolean }> = {
  searchable: { label: "Indexed", tone: "green", busy: false },
  queued: { label: "Queued", tone: "blue", busy: true },
  indexing: { label: "Indexing", tone: "blue", busy: true },
  replacing: { label: "Replacing file", tone: "blue", busy: true },
  failed: { label: "Indexing failed", tone: "red", busy: false },
  replacement_failed: { label: "Replacement failed", tone: "amber", busy: false },
  archived: { label: "Archived", tone: "neutral", busy: false },
};

export const REPLACEMENT_FAILED_PREFIX = "Replacement not indexed";

export function hasPendingReplacement(record: DocumentRecord): boolean {
  const pending = record.source_metadata?.pending_replacement;
  return typeof pending === "object" && pending !== null;
}

export function lifecycleOf(record: DocumentRecord): Lifecycle {
  if (record.archived_at) return "archived";
  const replacing = hasPendingReplacement(record);
  if (record.status === "pending") return replacing ? "replacing" : "queued";
  if (record.status === "processing") return replacing ? "replacing" : "indexing";
  if (record.status === "failed") return "failed";
  if (record.error_message?.startsWith(REPLACEMENT_FAILED_PREFIX)) return "replacement_failed";
  return "searchable";
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(bytes < 10 * 1024 ? 1 : 0)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export type UploadRules = { max_bytes: number; extensions: string[] };

/** Returns a message when the file cannot be accepted, otherwise null. The server decides finally. */
export function checkFile(file: { name: string; size: number }, rules: UploadRules | null): string | null {
  const lower = file.name.toLowerCase();
  if (rules && !rules.extensions.some((extension) => lower.endsWith(extension))) {
    return `${file.name} is not a supported type. Use ${rules.extensions.join(", ")}.`;
  }
  if (file.size === 0) return `${file.name} is empty.`;
  if (rules && file.size > rules.max_bytes) {
    return `${file.name} is ${formatBytes(file.size)}. The limit is ${formatBytes(rules.max_bytes)}.`;
  }
  return null;
}

export const PROCESSING_STEPS = ["Uploaded", "Queued", "Indexing", "Searchable"] as const;

/** Index of the step in progress (0-based), or null when no processing is under way. */
export function processingStep(lifecycle: Lifecycle): number | null {
  if (lifecycle === "queued") return 1;
  if (lifecycle === "indexing" || lifecycle === "replacing") return 2;
  return null;
}

export type DocumentVisual = "pdf" | "text" | "sheet" | "image" | "archive" | "generic";

export function documentVisual(filename: string, mediaType?: string | null): DocumentVisual {
  const lower = filename.toLowerCase();
  const type = (mediaType ?? "").toLowerCase();
  if (lower.endsWith(".pdf") || type.includes("pdf")) return "pdf";
  if (/\.(xlsx?|csv)$/i.test(lower) || type.includes("spreadsheet") || type.includes("csv"))
    return "sheet";
  if (/\.(png|jpe?g|gif|webp)$/i.test(lower) || type.startsWith("image/")) return "image";
  if (/\.(zip|tar|gz)$/i.test(lower)) return "archive";
  if (/\.(txt|md|rtf)$/i.test(lower) || type.startsWith("text/")) return "text";
  return "generic";
}
