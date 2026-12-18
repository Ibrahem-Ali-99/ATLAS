import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import {
  AlertTriangle,
  BookOpen,
  Check,
  ChevronRight,
  CircleAlert,
  File,
  FileArchive,
  FileImage,
  FileSpreadsheet,
  FileText,
  FileType2,
  Filter,
  FolderOpen,
  LoaderCircle,
  Plus,
  RefreshCw,
  Search,
  ShieldCheck,
  Sparkles,
  Trash2,
  UploadCloud,
  X,
} from "lucide-react";
import { Badge, Button, Modal, type Tone } from "./components";
import {
  archiveKnowledge,
  chunksKnowledge,
  failureMessage,
  getKnowledge,
  jobKnowledge,
  listKnowledge,
  loadWorkspaceIndustry,
  previewKnowledge,
  reindexKnowledge,
  relativeTime,
  replaceKnowledge,
  restoreKnowledge,
  retryKnowledge,
  searchKnowledge,
  uploadKnowledge,
  uploadLimits,
  type KnowledgeDoc,
  type KnowledgeJob,
  type KnowledgePassage,
} from "@/data/resources";
import {
  checkFile,
  formatBytes,
  LIFECYCLE,
  lifecycleOf,
  PROCESSING_STEPS,
  processingStep,
  documentVisual,
  type DocumentVisual,
  type Lifecycle,
  type UploadRules,
} from "@/data/knowledgeModel";

export type KnowledgeFocus = { documentId: string; chunkId: string | null; nonce: number };

type Row = {
  doc: KnowledgeDoc;
  lifecycle: Lifecycle;
  type: string;
};

const POLL_MS = 2500;
const STATUS_FILTERS = [
  { value: "all", label: "All statuses" },
  { value: "searchable", label: "Indexed" },
  { value: "progress", label: "In progress" },
  { value: "attention", label: "Needs attention" },
];

function toRow(doc: KnowledgeDoc): Row {
  const extension = doc.filename.split(".").pop()?.toUpperCase() || "FILE";
  return { doc, lifecycle: lifecycleOf(doc), type: extension };
}

function DocumentTypeIcon({ visual, size = 16 }: { visual: DocumentVisual; size?: number }) {
  if (visual === "pdf") return <FileType2 size={size} aria-hidden="true" />;
  if (visual === "sheet") return <FileSpreadsheet size={size} aria-hidden="true" />;
  if (visual === "image") return <FileImage size={size} aria-hidden="true" />;
  if (visual === "archive") return <FileArchive size={size} aria-hidden="true" />;
  if (visual === "text") return <FileText size={size} aria-hidden="true" />;
  return <File size={size} aria-hidden="true" />;
}

const tone = (value: Lifecycle): Tone => LIFECYCLE[value].tone;

function stamp(value?: string): string {
  if (!value) return "Not recorded";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "Not recorded";
  return date.toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short" });
}

function useKnowledgeModel(onToast: (message: string) => void, focus: KnowledgeFocus | null) {
  const [rows, setRows] = useState<Row[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [selectedId, setSelectedId] = useState("");
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("all");
  const [type, setType] = useState("All file types");
  const [showArchived, setShowArchived] = useState(false);
  const [busyId, setBusyId] = useState("");
  const seq = useRef(0);
  const alive = useRef(true);
  const toast = useRef(onToast);
  toast.current = onToast;
  useEffect(() => {
    alive.current = true;
    return () => { alive.current = false; seq.current += 1; };
  }, []);

  const refresh = useCallback(async (): Promise<Row[]> => {
    const ticket = ++seq.current;
    try {
      const docs = await listKnowledge(showArchived);
      if (!alive.current || ticket !== seq.current) return [];
      const next = docs.map(toRow);
      setRows(next);
      setLoadError("");
      setLoading(false);
      return next;
    } catch (error: unknown) {
      if (!alive.current || ticket !== seq.current) return [];
      setLoadError(failureMessage(error));
      setLoading(false);
      return [];
    }
  }, [showArchived]);

  useEffect(() => { setLoading(true); void refresh(); }, [refresh]);

  // Poll only while something is being processed. Nothing is polled once every document is settled.
  const working = rows.some((row) => LIFECYCLE[row.lifecycle].busy);
  useEffect(() => {
    if (!working) return;
    const timer = window.setInterval(() => { void refresh(); }, POLL_MS);
    return () => window.clearInterval(timer);
  }, [working, refresh]);

  // Land on the first document once, without overriding a choice or a citation focus.
  useEffect(() => {
    if (!selectedId && !focus && rows[0]) setSelectedId(rows[0].doc.id);
  }, [rows, selectedId, focus]);

  const filtered = useMemo(() => rows.filter((row) => {
    const name = (row.doc.title || row.doc.filename).toLowerCase();
    if (!name.includes(search.trim().toLowerCase())) return false;
    if (type !== "All file types" && row.type !== type) return false;
    if (showArchived ? row.lifecycle !== "archived" : row.lifecycle === "archived") return false;
    if (status === "searchable") return row.lifecycle === "searchable";
    if (status === "progress") return LIFECYCLE[row.lifecycle].busy;
    if (status === "attention") return row.lifecycle === "failed" || row.lifecycle === "replacement_failed";
    return true;
  }), [rows, search, status, type, showArchived]);

  const fileTypes = useMemo(() => [...new Set(rows.map((row) => row.type))].sort(), [rows]);
  const selected = rows.find((row) => row.doc.id === selectedId) ?? null;

  const act = (id: string, work: () => Promise<unknown>, done: string) => {
    if (busyId) return;
    setBusyId(id);
    void work()
      .then(() => { toast.current(done); return refresh(); })
      .catch((error: unknown) => toast.current(failureMessage(error)))
      .finally(() => { if (alive.current) setBusyId(""); });
  };

  const upload = (file: File): Promise<string> => uploadKnowledge(file).then(async (doc) => {
    await refresh();
    if (alive.current) setSelectedId(doc.id);
    toast.current(`${file.name} uploaded. Indexing has started.`);
    return doc.id;
  });

  return { rows, filtered, selected, selectedId, setSelectedId, loading, loadError, refresh, search, setSearch, status, setStatus, type, setType, fileTypes, showArchived, setShowArchived, busyId, act, upload, alive };
}

export function KnowledgeWorkspace({ onToast, focus = null }: { organizationId?: string; onToast: (message: string) => void; focus?: KnowledgeFocus | null }) {
  const model = useKnowledgeModel(onToast, focus);
  const { setSelectedId, setShowArchived } = model;
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [guidance, setGuidance] = useState<string[]>([]);
  const [mode, setMode] = useState<"library" | "search">("library");
  const [uploadOpen, setUploadOpen] = useState(false);
  const [removeTarget, setRemoveTarget] = useState<Row | null>(null);
  const [query, setQuery] = useState("");
  const [focusNote, setFocusNote] = useState("");

  useEffect(() => {
    let live = true;
    loadWorkspaceIndustry().then((state) => { if (live) setGuidance(state.pack.knowledge_guidance); }).catch(() => { if (live) setGuidance([]); });
    return () => { live = false; };
  }, []);

  // Open the document an Assistant citation points at, including an archived one.
  useEffect(() => {
    if (!focus) return;
    let live = true;
    setMode("library");
    setFocusNote("");
    getKnowledge(focus.documentId)
      .then((doc) => {
        if (!live) return;
        if (doc.archived_at) setShowArchived(true);
        setSelectedId(doc.id);
      })
      .catch(() => { if (live) setFocusNote("That document is no longer available in this workspace."); });
    return () => { live = false; };
  }, [focus, setSelectedId, setShowArchived]);

  const library = model.showArchived ? "archived documents" : "documents";
  const filtering = model.search.trim() !== "" || model.status !== "all" || model.type !== "All file types";

  return (
    <main className="module-main knowledge-main">
      <div className="module-heading">
        <div><div className="eyebrow"><span className="live-dot" /> Trusted workspace sources</div><h1>Knowledge</h1><p>Documents the Assistant can cite. Upload, replace or archive them and inspect exactly what was indexed.</p></div>
        <Button variant="primary" onClick={() => setUploadOpen(true)}><Plus size={15} /> Upload document</Button>
      </div>
      {guidance.length ? <p className="detail-copy">Suggested document types for this industry (not uploaded unless listed below): {guidance.join(" · ")}</p> : null}
      {focusNote ? <p className="answer-note" role="status">{focusNote}</p> : null}
      <div className="knowledge-view-switch" role="tablist" aria-label="Knowledge view">
        <button role="tab" aria-selected={mode === "library"} className={mode === "library" ? "active" : ""} onClick={() => setMode("library")}><FolderOpen size={15} /> Document library</button>
        <button role="tab" aria-selected={mode === "search"} className={mode === "search" ? "active" : ""} onClick={() => setMode("search")}><Sparkles size={15} /> Passage search</button>
      </div>
      {mode === "library" ? (
        <div className="knowledge-layout">
          <section className="panel knowledge-library" aria-label="Document library">
            <div className="knowledge-toolbar">
              <label className="module-search"><Search size={15} /><input value={model.search} onChange={(event) => model.setSearch(event.target.value)} placeholder="Search by document name" aria-label="Search knowledge documents" />{model.search && <button type="button" onClick={() => model.setSearch("")} aria-label="Clear search"><X size={14} /></button>}</label>
              <Button size="sm" variant={model.status !== "all" || model.type !== "All file types" || model.showArchived ? "primary" : "secondary"} aria-expanded={filtersOpen} onClick={() => setFiltersOpen(!filtersOpen)}><Filter size={14} /> Filters</Button>
            </div>
            {filtersOpen ? (
              <div className="knowledge-filters">
                <select value={model.status} onChange={(event) => model.setStatus(event.target.value)} aria-label="Filter by processing status">{STATUS_FILTERS.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}</select>
                <select value={model.type} onChange={(event) => model.setType(event.target.value)} aria-label="Filter by file type"><option>All file types</option>{model.fileTypes.map((item) => <option key={item}>{item}</option>)}</select>
                <label className="toggle-row"><span>Show archived</span><input type="checkbox" checked={model.showArchived} onChange={(event) => model.setShowArchived(event.target.checked)} /></label>
              </div>
            ) : null}
            <div className="knowledge-table" aria-label={`Knowledge ${library}`} aria-busy={model.loading}>
              <div className="knowledge-row head" aria-hidden="true"><span>Document</span><span>Status</span><span>Size</span><span>Updated</span><span /></div>
              {model.loading ? <div className="module-empty compact" role="status"><LoaderCircle className="spinning" size={22} /><strong>Loading documents</strong></div> : null}
              {!model.loading && model.loadError ? (
                <div className="module-empty" role="alert"><CircleAlert size={25} /><strong>Documents could not be loaded</strong><p>{model.loadError}</p><Button size="sm" onClick={() => { void model.refresh(); }}><RefreshCw size={13} /> Try again</Button></div>
              ) : null}
              {!model.loading && !model.loadError && model.filtered.map((row) => (
                <button type="button" className={`knowledge-row ${model.selectedId === row.doc.id ? "active" : ""}`} key={row.doc.id} aria-current={model.selectedId === row.doc.id} onClick={() => model.setSelectedId(row.doc.id)}>
                  <span className="document-cell">
                    <span className={`file-icon type-${documentVisual(row.doc.filename, row.doc.media_type)}`}>
                      <DocumentTypeIcon visual={documentVisual(row.doc.filename, row.doc.media_type)} />
                    </span>
                    <span>
                      <strong>{row.doc.title || row.doc.filename}</strong>
                      <small>
                        {row.type}
                        {row.doc.media_type ? ` · ${row.doc.media_type.split("/").pop()}` : ""}
                        {row.doc.version_number && row.doc.version_number > 1 ? ` · version ${row.doc.version_number}` : ""}
                      </small>
                    </span>
                  </span>
                  <span className="document-status"><Badge tone={tone(row.lifecycle)}>{LIFECYCLE[row.lifecycle].label}</Badge></span>
                  <span>{formatBytes(row.doc.byte_size)}</span>
                  <span title={stamp(row.doc.updated_at)}>{relativeTime(row.doc.updated_at) || "—"}</span>
                  <ChevronRight size={15} aria-hidden="true" />
                </button>
              ))}
              {!model.loading && !model.loadError && !model.filtered.length ? (
                <div className="module-empty"><BookOpen size={25} /><strong>{filtering ? "No matching documents" : model.showArchived ? "No archived documents" : "No knowledge files yet"}</strong><p>{filtering ? "Change your search or filters, or upload a new document." : model.showArchived ? "Archived documents appear here and can be restored." : "Upload a procedure, policy or FAQ so the Assistant can cite it. Recommended categories come from the workspace industry pack."}</p>{filtering ? <Button size="sm" onClick={() => { model.setSearch(""); model.setStatus("all"); model.setType("All file types"); }}>Clear filters</Button> : <Button size="sm" variant="primary" onClick={() => setUploadOpen(true)}><Plus size={13} /> Upload document</Button>}</div>
              ) : null}
            </div>
          </section>
          <DocumentInspector key={model.selected?.doc.id ?? "none"} row={model.selected} focus={focus} busy={model.busyId === model.selected?.doc.id} onAct={model.act} onRemove={setRemoveTarget} />
        </div>
      ) : <PassageSearch query={query} setQuery={setQuery} onOpen={(id) => { model.setSelectedId(id); setMode("library"); }} />}

      <UploadDialog open={uploadOpen} onClose={() => setUploadOpen(false)} onUpload={model.upload} />
      <Modal open={!!removeTarget} title="Archive document?" description="Archived documents are hidden from knowledge search and from Assistant answers." onClose={() => setRemoveTarget(null)}>
        <div className="confirm-content"><Trash2 size={20} /><p><strong>{removeTarget?.doc.title}</strong> stays in the library under Show archived. Restore it at any time.</p></div>
        <div className="dialog-footer"><Button onClick={() => setRemoveTarget(null)}>Cancel</Button><Button variant="danger" onClick={() => { const target = removeTarget; setRemoveTarget(null); if (target) model.act(target.doc.id, () => archiveKnowledge(target.doc.id), `${target.doc.title} archived`); }}><Trash2 size={14} /> Archive document</Button></div>
      </Modal>
    </main>
  );
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return <div><dt>{label}</dt><dd>{children}</dd></div>;
}

function DocumentInspector({ row, focus, busy, onAct, onRemove }: { row: Row | null; focus: KnowledgeFocus | null; busy: boolean; onAct: (id: string, work: () => Promise<unknown>, done: string) => void; onRemove: (row: Row) => void }) {
  const replaceRef = useRef<HTMLInputElement>(null);
  const [tab, setTab] = useState<"overview" | "passages" | "text">("overview");
  const [excerpt, setExcerpt] = useState<{ text: string; truncated: boolean } | null>(null);
  const [passages, setPassages] = useState<KnowledgePassage[] | null>(null);
  const [passageError, setPassageError] = useState("");
  const [job, setJob] = useState<KnowledgeJob | null>(null);
  const doc = row?.doc ?? null;
  const lifecycle = row?.lifecycle ?? "searchable";
  const focusedChunk = focus && doc && focus.documentId === doc.id ? focus.chunkId : null;
  const version = doc ? `${doc.id}|${doc.updated_at}|${doc.status}` : "";

  useEffect(() => {
    if (focus && doc && focus.documentId === doc.id) setTab("passages");
  }, [focus, doc]);

  useEffect(() => {
    if (!doc) return;
    let live = true;
    setJob(null);
    jobKnowledge(doc.id).then((next) => { if (live) setJob(next); }).catch(() => { if (live) setJob(null); });
    return () => { live = false; };
  }, [version, doc]);

  useEffect(() => {
    if (!doc || !(lifecycle === "searchable" || lifecycle === "replacement_failed" || lifecycle === "archived")) { setExcerpt(null); setPassages(null); return; }
    let live = true;
    setPassageError("");
    previewKnowledge(doc.id).then((preview) => { if (live) setExcerpt({ text: preview.excerpt, truncated: Boolean((preview as { truncated?: boolean }).truncated) }); }).catch(() => { if (live) setExcerpt(null); });
    chunksKnowledge(doc.id).then((page) => { if (live) setPassages(page.items); }).catch((error: unknown) => { if (live) { setPassages([]); setPassageError(failureMessage(error)); } });
    return () => { live = false; };
  }, [version, doc, lifecycle]);

  useEffect(() => {
    if (tab !== "passages" || !focusedChunk) return;
    document.getElementById(`passage-${focusedChunk}`)?.scrollIntoView({ block: "center" });
  }, [tab, focusedChunk, passages]);

  if (!row || !doc) return <aside className="panel document-inspector"><div className="module-empty"><File size={24} /><strong>Select a document</strong><p>Choose a document to see its status, metadata and indexed passages.</p></div></aside>;

  const step = processingStep(lifecycle);
  const models = [...new Set((passages ?? []).map((item) => item.embedding_model).filter((item): item is string => Boolean(item)))];
  const pages = [...new Set((passages ?? []).map((item) => item.page_number).filter((item): item is number => item !== null))];
  const settled = !LIFECYCLE[lifecycle].busy;
  const missingFocus = Boolean(focusedChunk && passages && !passages.some((item) => item.id === focusedChunk));
  const meta = doc.source_metadata ?? {};

  return (
    <aside className="panel document-inspector" aria-label={`${doc.title} details`}>
      <header>
        <div className={`file-icon large type-${documentVisual(doc.filename, doc.media_type)}`}>
          <DocumentTypeIcon visual={documentVisual(doc.filename, doc.media_type)} size={19} />
        </div>
        <div><h2 title={doc.title}>{doc.title}</h2><p>{row.type} · {formatBytes(doc.byte_size)}</p></div>
        <Badge tone={tone(lifecycle)}>{LIFECYCLE[lifecycle].label}</Badge>
      </header>

      {step !== null ? (
        <div className="indexing-card" role="status">
          <div><LoaderCircle size={16} /><span><strong>{lifecycle === "replacing" ? "Indexing the replacement file" : lifecycle === "queued" ? "Waiting to be indexed" : "Indexing document"}</strong><small>{lifecycle === "replacing" ? "If it fails, the previous version is restored and stays searchable." : "The document becomes searchable when indexing finishes."}</small></span></div>
          <ol className="processing-steps" aria-label="Processing steps">
            {PROCESSING_STEPS.map((label, index) => <li key={label} className={index < step ? "done" : index === step ? "current" : ""} aria-current={index === step ? "step" : undefined}>{index < step ? <Check size={11} /> : null}{label}</li>)}
          </ol>
        </div>
      ) : null}
      {lifecycle === "failed" ? (
        <div className="state-banner error" role="alert"><CircleAlert size={16} /><span><strong>Indexing failed. This document is not searchable.</strong><small>{doc.error_message || "Processing did not finish."}</small></span><Button size="sm" disabled={busy} onClick={() => onAct(doc.id, () => retryKnowledge(doc.id), "Indexing restarted")}><RefreshCw size={13} /> Retry</Button></div>
      ) : null}
      {lifecycle === "replacement_failed" ? (
        <div className="state-banner warning" role="alert"><ShieldCheck size={16} /><span><strong>The replacement file could not be indexed.</strong><small>{doc.error_message?.replace(/^Replacement not indexed:\s*/, "") ?? "Indexing did not finish."} The previous version is unchanged and still searchable.</small></span></div>
      ) : null}
      {lifecycle === "archived" ? (
        <div className="state-banner"><CircleAlert size={16} /><span><strong>Archived</strong><small>Hidden from search and Assistant answers. Restore it to use it again.</small></span></div>
      ) : null}

      <div className="inspector-tabs" role="tablist" aria-label="Document sections">
        {([["overview", "Overview"], ["passages", `Passages${passages ? ` (${passages.length})` : ""}`], ["text", "Extracted text"]] as const).map(([value, label]) => (
          <button key={value} role="tab" aria-selected={tab === value} className={tab === value ? "active" : ""} onClick={() => setTab(value)}>{label}</button>
        ))}
      </div>
      <div className="inspector-content">
        {tab === "overview" ? (
          <dl className="document-facts">
            <Fact label="File name">{doc.filename}</Fact>
            <Fact label="Type">{doc.media_type}</Fact>
            <Fact label="Size">{formatBytes(doc.byte_size)}</Fact>
            <Fact label="Version">{doc.version_number ?? 1}{doc.version_label ? ` · ${doc.version_label}` : ""}</Fact>
            <Fact label="Uploaded">{stamp(doc.created_at)}</Fact>
            <Fact label="Last updated">{stamp(doc.updated_at)}</Fact>
            <Fact label="Indexed passages">{passages ? passages.length : settled && lifecycle !== "failed" ? "Loading…" : "None yet"}</Fact>
            {pages.length ? <Fact label="Pages">{Math.min(...pages)}–{Math.max(...pages)}</Fact> : null}
            <Fact label="Embedding model">{models.length ? models.join(", ") : passages ? "Not recorded" : "—"}</Fact>
            {typeof meta.parser_version === "string" ? <Fact label="Parser">{meta.parser_version}</Fact> : null}
            <Fact label="Latest indexing job">{job ? (job.status === "unavailable" ? "No job recorded" : `${job.status}${job.attempts !== undefined ? ` · attempt ${job.attempts} of ${job.max_attempts ?? "?"}` : ""}`) : "Loading…"}</Fact>
            {job?.error_message ? <Fact label="Job error">{job.error_message}</Fact> : null}
          </dl>
        ) : null}
        {tab === "passages" ? (
          !(lifecycle === "searchable" || lifecycle === "replacement_failed" || lifecycle === "archived") ? <div className="module-empty compact"><AlertTriangle size={22} /><strong>No indexed passages</strong><p>Passages appear after indexing succeeds.</p></div>
          : passageError ? <div className="module-empty compact" role="alert"><CircleAlert size={22} /><strong>Passages could not be loaded</strong><p>{passageError}</p></div>
          : passages === null ? <p className="history-status">Loading passages…</p>
          : <div className="passage-list">
              {missingFocus ? <p className="answer-note" role="status">The cited passage is no longer in the index. The document was re-indexed after that answer was written, so the passages below may differ.</p> : null}
              {focusedChunk && !missingFocus ? <p className="answer-note" role="status">Showing the passage this answer cited, highlighted below. The original file is not rendered here.</p> : null}
              {passages.length ? passages.map((passage) => (
                <article id={`passage-${passage.id}`} key={passage.id} className={passage.id === focusedChunk ? "cited" : ""}>
                  <span>Passage {passage.chunk_index + 1}{passage.page_number ? ` · Page ${passage.page_number}` : ""}{passage.section_path ? ` · ${passage.section_path}` : ""}</span>
                  <p>{passage.content}</p>
                </article>
              )) : <p className="history-status">No passages are indexed for this document.</p>}
            </div>
        ) : null}
        {tab === "text" ? (
          excerpt ? <article><p className="prewrap">{excerpt.text || "No text was extracted."}</p>{excerpt.truncated ? <small className="inspection-note">Showing the start of the extracted text.</small> : null}</article>
          : <div className="module-empty compact"><AlertTriangle size={22} /><strong>Extracted text unavailable</strong><p>Extracted text appears after indexing succeeds.</p></div>
        ) : null}
      </div>
      <footer>
        {lifecycle === "archived" ? (
          <Button size="sm" disabled={busy} onClick={() => onAct(doc.id, () => restoreKnowledge(doc.id), "Document restored")}><RefreshCw size={13} /> Restore</Button>
        ) : (
          <>
            <input ref={replaceRef} className="sr-only" type="file" accept=".pdf,.txt,.md,.markdown,.csv,.docx" aria-label={`Replace ${doc.title} with a new file`} onChange={(event) => { const next = event.target.files?.[0]; event.target.value = ""; if (next) onAct(doc.id, () => replaceKnowledge(doc.id, next), `${next.name} queued as the replacement`); }} />
            <Button size="sm" disabled={busy || LIFECYCLE[lifecycle].busy} title="Upload a new file for this document. The old version is kept if the new one cannot be indexed." onClick={() => replaceRef.current?.click()}>Replace file</Button>
            <Button size="sm" disabled={busy || LIFECYCLE[lifecycle].busy} onClick={() => onAct(doc.id, () => reindexKnowledge(doc.id), "Reindex queued")}>Reindex</Button>
            <Button size="sm" variant="ghost" disabled={busy || LIFECYCLE[lifecycle].busy} onClick={() => onRemove(row)}><Trash2 size={13} /> Archive</Button>
          </>
        )}
      </footer>
    </aside>
  );
}

type Phase = "idle" | "uploading";

function UploadDialog({ open, onClose, onUpload }: { open: boolean; onClose: () => void; onUpload: (file: File) => Promise<string> }) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [dragging, setDragging] = useState(false);
  const [rules, setRules] = useState<UploadRules | null>(null);
  const [problem, setProblem] = useState("");
  const [phase, setPhase] = useState<Phase>("idle");

  useEffect(() => {
    if (!open) return;
    let live = true;
    setFile(null);
    setProblem("");
    setPhase("idle");
    uploadLimits().then((next) => { if (live) setRules(next); }).catch(() => { if (live) setRules(null); });
    return () => { live = false; };
  }, [open]);

  const choose = (next: File | null) => {
    setFile(next);
    setProblem(next ? checkFile(next, rules) ?? "" : "");
  };
  const submit = () => {
    if (!file || problem || phase === "uploading") return;
    setPhase("uploading");
    setProblem("");
    onUpload(file).then(() => onClose()).catch((error: unknown) => { setProblem(failureMessage(error)); setPhase("idle"); });
  };

  return (
    <Modal open={open} title="Upload document" description="Add a trusted source for knowledge search and Assistant citations." onClose={phase === "uploading" ? () => undefined : onClose}>
      <div className="dialog-body">
        <button type="button" className={`drop-zone ${dragging ? "dragging" : ""}`} disabled={phase === "uploading"} onClick={() => inputRef.current?.click()} onDragOver={(event) => { event.preventDefault(); setDragging(true); }} onDragLeave={() => setDragging(false)} onDrop={(event) => { event.preventDefault(); setDragging(false); choose(event.dataTransfer.files[0] || null); }}>
          <UploadCloud size={25} /><strong>{file ? file.name : "Drop a file here or choose a file"}</strong>
          <span>{file ? formatBytes(file.size) : rules ? `${rules.extensions.join(" ")} · up to ${formatBytes(rules.max_bytes)}` : "PDF, TXT, Markdown, CSV or DOCX"}</span>
        </button>
        <input ref={inputRef} className="sr-only" type="file" accept=".pdf,.txt,.md,.markdown,.csv,.docx" aria-label="Choose a knowledge document" onChange={(event) => { choose(event.target.files?.[0] || null); event.target.value = ""; }} />
        {problem ? <div className="auth-error" role="alert"><CircleAlert size={15} />{problem}</div> : null}
        {phase === "uploading" ? <p className="history-status" role="status"><LoaderCircle className="spinning" size={13} /> Uploading. Indexing starts as soon as the file is stored.</p> : null}
        <div className="permission-state"><ShieldCheck size={17} /><span><strong>Private to this workspace</strong><small>Identical files are rejected as duplicates. Indexing runs after upload and its state is shown in the library.</small></span></div>
      </div>
      <div className="dialog-footer"><Button onClick={onClose} disabled={phase === "uploading"}>Cancel</Button><Button variant="primary" disabled={!file || Boolean(problem) || phase === "uploading"} onClick={submit}><UploadCloud size={14} /> {phase === "uploading" ? "Uploading…" : "Upload and index"}</Button></div>
    </Modal>
  );
}

type Hit = { document_id: string; document_title: string; page_number: number | null; content: string; score: number };

function PassageSearch({ query, setQuery, onOpen }: { query: string; setQuery: (query: string) => void; onOpen: (id: string) => void }) {
  const [searched, setSearched] = useState(false);
  const [pending, setPending] = useState(false);
  const [results, setResults] = useState<Hit[]>([]);
  const [error, setError] = useState("");
  const seq = useRef(0);
  useEffect(() => () => { seq.current += 1; }, []);
  const run = () => {
    const ticket = ++seq.current;
    setSearched(true);
    setPending(true);
    setError("");
    searchKnowledge(query)
      .then((page) => { if (ticket === seq.current) setResults(page.items); })
      .catch((reason: unknown) => { if (ticket === seq.current) setError(failureMessage(reason)); })
      .finally(() => { if (ticket === seq.current) setPending(false); });
  };
  return (
    <section className="panel semantic-search" aria-label="Passage search">
      <div className="semantic-search-head">
        <span className="assistant-logo"><Sparkles size={20} /></span>
        <h2>Passage search</h2>
        <p>Find indexed passages in this workspace. Results are passages to read, not verified answers.</p>
        <form className="semantic-query" onSubmit={(event) => { event.preventDefault(); if (query.trim().length >= 2 && !pending) run(); }}>
          <Search size={16} />
          <input value={query} onChange={(event) => { setQuery(event.target.value); setSearched(false); }} placeholder="Describe what you are looking for" aria-label="Search knowledge passages" />
          <Button variant="primary" type="submit" disabled={query.trim().length < 2 || pending}>Search</Button>
        </form>
      </div>
      <div className="semantic-results" aria-live="polite">
        {error ? <div className="module-empty" role="alert"><Search size={24} /><strong>Search failed</strong><p>{error}</p></div>
        : pending || !searched ? <div className="module-empty"><Search size={24} /><strong>{pending ? "Searching" : "Ready to search"}</strong><p>{pending ? "Looking through indexed passages." : "Enter at least two characters and search."}</p></div>
        : results.length ? <>
          <div className="results-summary"><strong>{results.length} {results.length === 1 ? "passage" : "passages"}</strong><span>Listed in the order the search index returned them</span></div>
          {results.map((result, index) => (
            <article key={`${result.document_id}-${index}`}>
              <div className="rank">{index + 1}</div>
              <div>
                <div className="result-source"><FileText size={14} /><strong>{result.document_title}</strong><span>{result.page_number ? `Page ${result.page_number}` : "Passage"}</span></div>
                <p>{result.content}</p>
                <button type="button" onClick={() => onOpen(result.document_id)}>Open document <ChevronRight size={13} /></button>
              </div>
            </article>
          ))}
        </> : <div className="module-empty"><Search size={24} /><strong>No passages found</strong><p>Try different wording or add more knowledge documents.</p></div>}
      </div>
    </section>
  );
}
