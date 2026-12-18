"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  addEdge,
  applyEdgeChanges,
  applyNodeChanges,
  Background,
  Controls,
  ReactFlow,
  type Connection,
  type Edge,
  type EdgeChange,
  type NodeChange,
  type ReactFlowInstance,
} from "@xyflow/react";
import { ArrowLeft, CircleAlert, History, Pause, Play, Plus, Save, Search, ShieldCheck, Sparkles, Trash2 } from "lucide-react";
import {
  activateAutomationStudioWorkflow,
  deactivateAutomationStudioWorkflow,
  failureMessage,
  getAutomationStudioRegistry,
  instantiateAutomationStudioTemplate,
  listAutomationStudioWorkflows,
  loadTeam,
  publishAutomationStudioWorkflow,
  runAutomationStudioWorkflow,
  saveAutomationStudioDraft,
  type StudioIssue,
  type StudioRegistry,
  type StudioRegistryNode,
  type StudioTemplate,
  type StudioWorkflow,
} from "@/data/resources";
import { stateLabel, stateTone } from "@/data/executions";
import { showcaseEnabled } from "@/showcase/config.ts";
import { loadShowcaseSnapshot } from "@/showcase/loader.ts";
import { Badge, Button, Modal, ModuleHeading } from "./components";
import { ExecutionsWorkspace, type ExecutionLinks } from "./executions";
import { humanize, studioNodeTypes, toFlowEdges, toFlowNodes, toGraph, type FlowNode } from "./studioGraph";
import { confirmLeaveStudio, setStudioDirty } from "./studioGuard";

type View = "directory" | "templates" | "editor" | "history";
type Member = Awaited<ReturnType<typeof loadTeam>>[number];
type Option = [value: string, label: string];

const STATUS_TEXT: Record<string, string> = { draft: "Draft", published: "Published, not active", active: "Active", disabled: "Deactivated" };

function statusTone(status: string): "green" | "amber" | "neutral" {
  return status === "active" ? "green" : status === "published" ? "amber" : "neutral";
}

function triggerName(workflow: StudioWorkflow, registry: StudioRegistry | null): string {
  const types = new Set(registry?.node_types.filter((item) => item.category.toLowerCase().startsWith("trigger")).map((item) => item.type));
  const node = workflow.draft.graph.nodes.find((item) => types.has(item.type));
  if (!node) return "No trigger";
  return registry?.node_types.find((item) => item.type === node.type)?.label ?? humanize(node.type);
}

const errorCount = (issues: StudioIssue[] | undefined) => (issues ?? []).filter((issue) => issue.severity === "error").length;

function allIssues(workflow: StudioWorkflow): StudioIssue[] {
  const found = new Map<string, StudioIssue>();
  for (const issue of [...(workflow.draft.validation.issues ?? []), ...(workflow.draft.activation_issues ?? [])]) {
    found.set(`${issue.code}|${issue.node_id ?? ""}|${issue.edge_id ?? ""}`, issue);
  }
  return [...found.values()];
}

export function AutomationStudioWorkspace({ onClose, ...links }: ExecutionLinks & { onClose?: () => void }) {
  const { onToast } = links;
  const [view, setView] = useState<View>("directory");
  const [registry, setRegistry] = useState<StudioRegistry | null>(null);
  const [workflows, setWorkflows] = useState<StudioWorkflow[] | null>(null);
  const [members, setMembers] = useState<Member[]>([]);
  const [loadError, setLoadError] = useState("");
  const [selectedId, setSelectedId] = useState("");
  const [focusRunId, setFocusRunId] = useState("");
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const opened = useRef(false);
  // Bumped by every load and local change, so an older response never replaces newer state.
  const listVersion = useRef(0);

  const load = useCallback(async () => {
    const version = ++listVersion.current;
    try {
      const [nextRegistry, nextWorkflows] = await Promise.all([getAutomationStudioRegistry(), listAutomationStudioWorkflows()]);
      if (version !== listVersion.current) return;
      setRegistry(nextRegistry);
      setWorkflows(nextWorkflows);
      setLoadError("");
      // With nothing to list, start at the templates.
      if (!opened.current && !nextWorkflows.length) {
        opened.current = true;
        setView("templates");
      }
      // The recorded showcase opens on its flagship workflow.
      if (showcaseEnabled() && !opened.current) {
        opened.current = true;
        const snapshot = await loadShowcaseSnapshot().catch(() => null);
        const preferred = snapshot?.scenarios.studio_success_workflow_id || snapshot?.scenarios.studio_workflow_id;
        const target = nextWorkflows.find((item) => item.id === preferred) ?? nextWorkflows[0];
        if (target) {
          setSelectedId(target.id);
          setView("editor");
        }
      }
    } catch (error) {
      setLoadError(failureMessage(error));
    }
  }, []);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => { void loadTeam().then(setMembers).catch(() => setMembers([])); }, []);

  const selected = workflows?.find((workflow) => workflow.id === selectedId) ?? null;
  const replace = useCallback((updated: StudioWorkflow) => {
    listVersion.current += 1;
    setWorkflows((current) => (current ?? []).map((item) => (item.id === updated.id ? { ...updated, last_run: updated.last_run ?? item.last_run } : item)));
  }, []);
  const go = (next: View) => {
    if (view === "editor" && next !== "editor" && !confirmLeaveStudio()) return;
    setView(next);
    if (next === "directory") void load();
  };
  const open = (id: string, next: View = "editor") => {
    setSelectedId(id);
    setFocusRunId("");
    setView(next);
  };

  const visible = (workflows ?? []).filter((workflow) =>
    (!statusFilter || workflow.status === statusFilter) &&
    (!search.trim() || `${workflow.name} ${workflow.description ?? ""}`.toLowerCase().includes(search.trim().toLowerCase())));

  const headingActions = (
    <>
      {view !== "directory" ? <Button onClick={() => go("directory")}><ArrowLeft size={14} /> All workflows</Button> : onClose ? <Button onClick={onClose}><ArrowLeft size={14} /> Back to workflows</Button> : null}
      {view === "directory" ? <Button onClick={() => go("history")}><History size={14} /> Run history</Button> : null}
      {view !== "history" ? <Button variant={view === "directory" ? "primary" : "secondary"} onClick={() => go("templates")}><Plus size={14} /> New from template</Button> : null}
    </>
  );

  return (
    <main className={`module-main automation-studio-main module-recovery studio-view-${view}${view === "editor" ? " studio-editor-mode" : ""}`}>
      {view === "editor" ? (
        <div className="module-heading studio-heading-compact">
          <div>
            <div className="kicker">Automation Studio</div>
            <h1>{selected?.name ?? "Workflow editor"}</h1>
          </div>
          <div className="page-actions">{headingActions}</div>
        </div>
      ) : (
        <ModuleHeading
          kicker="Automation Studio"
          title={view === "history" ? "Run history" : view === "templates" ? "Governed templates" : "Visual workflow builder"}
          description={
            showcaseEnabled()
              ? "Recorded workflows, sandbox runs and approval steps. Changes stay in this browser session."
              : "Design, validate and activate workflows with explicit triggers, approval gates and stored execution history."
          }
        >
          {headingActions}
        </ModuleHeading>
      )}

      {loadError ? <div className="panel ex-empty" role="alert"><CircleAlert size={16} /> {loadError} <Button onClick={() => void load()}>Try again</Button></div> : null}

      {view === "directory" ? (
        <section className="panel studio-directory" aria-label="Workflows">
          <div className="ex-filters">
            <label className="module-search"><Search size={15} /><input aria-label="Search studio workflows" placeholder="Search by name or description" value={search} onChange={(event) => setSearch(event.target.value)} /></label>
            <select aria-label="Filter by status" value={statusFilter} onChange={(event) => setStatusFilter(event.target.value)}>
              <option value="">All statuses</option>
              {Object.entries(STATUS_TEXT).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select>
          </div>
          {workflows === null ? <p className="ex-status" role="status">Loading workflows…</p> : visible.length === 0 ? (
            <div className="ex-empty">
              {workflows.length ? "No workflows match these filters." : "No workflows yet. Start from a governed template."}
              {workflows.length ? null : <Button variant="primary" onClick={() => go("templates")}><Plus size={14} /> Browse templates</Button>}
            </div>
          ) : (
            <ul className="studio-directory-list">
              {visible.map((workflow) => (
                <li key={workflow.id}>
                  <button type="button" className="studio-directory-open" onClick={() => open(workflow.id)}>
                    <strong>{workflow.name}</strong>
                    <small>{workflow.description || "No description"}</small>
                  </button>
                  <dl>
                    <div><dt>Trigger</dt><dd>{triggerName(workflow, registry)}</dd></div>
                    <div><dt>Status</dt><dd><Badge tone={statusTone(workflow.status)}>{STATUS_TEXT[workflow.status] ?? workflow.status}</Badge></dd></div>
                    <div><dt>Versions</dt><dd>{workflow.published_version ? `v${workflow.published_version} published${workflow.draft_version > workflow.published_version ? `, v${workflow.draft_version} draft` : ""}` : `v${workflow.draft_version} draft`}</dd></div>
                    <div><dt>Modified</dt><dd>{workflow.updated_at ? new Date(workflow.updated_at).toLocaleDateString() : "—"}</dd></div>
                    <div><dt>Last run</dt><dd>{workflow.last_run ? <Badge tone={stateTone(workflow.last_run.state)}>{stateLabel(workflow.last_run.state)}</Badge> : "Never run"}</dd></div>
                  </dl>
                  <Button size="sm" onClick={() => open(workflow.id, "history")} aria-label={`Runs of ${workflow.name}`}><History size={13} /> Runs</Button>
                </li>
              ))}
            </ul>
          )}
        </section>
      ) : null}

      {view === "templates" ? (
        <TemplateGallery
          registry={registry}
          onToast={onToast}
          onCreated={(created) => {
            listVersion.current += 1;
            setWorkflows((current) => [created, ...(current ?? [])]);
            open(created.id);
          }}
        />
      ) : null}

      {view === "editor" ? (
        selected && registry ? (
          <Editor
            key={selected.id}
            workflow={selected}
            workflows={workflows ?? []}
            registry={registry}
            members={members}
            onSwitch={(id) => { if (confirmLeaveStudio()) open(id); }}
            onUpdated={replace}
            onToast={onToast}
            onHistory={(runId) => { setFocusRunId(runId ?? ""); go("history"); }}
          />
        ) : <p className="ex-status" role="status">Loading workflow…</p>
      ) : null}

      {view === "history" ? (
        <div className="studio-history">
          <div className="studio-history-head">
            <h2>{selected ? `Runs of ${selected.name}` : "Studio and agent run history"}</h2>
            {selected ? <Button size="sm" onClick={() => setView("editor")}>Open editor</Button> : null}
          </div>
          <ExecutionsWorkspace embedded {...links} workflowId={selected?.id} focusRunId={focusRunId || undefined} />
        </div>
      ) : null}
    </main>
  );
}

function TemplateGallery({ registry, onCreated, onToast }: { registry: StudioRegistry | null; onCreated: (workflow: StudioWorkflow) => void; onToast: (message: string) => void }) {
  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("all");
  const [pending, setPending] = useState<StudioTemplate | null>(null);
  const [values, setValues] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const query = search.trim().toLowerCase();
  const templates = (registry?.templates ?? []).filter((template) =>
    (category === "all" || template.business_category === category) &&
    (!query || `${template.name} ${template.description} ${template.intended_outcome}`.toLowerCase().includes(query)));
  const categories = [...new Set((registry?.templates ?? []).map((template) => template.business_category))];

  const create = async (template: StudioTemplate) => {
    setBusy(true);
    try {
      const slug = `${template.id}-${Date.now().toString(36)}`.slice(0, 80);
      const configuration = Object.fromEntries(
        Object.entries(values).filter(([, value]) => value.trim()).map(([key, value]) => [key, key === "interval_seconds" ? Number(value) : value]));
      onCreated(await instantiateAutomationStudioTemplate(template.id, { name: template.name, slug, description: template.description, configuration }));
      onToast("Automation Studio draft created.");
    } catch (error) {
      onToast(failureMessage(error));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="panel studio-templates">
      <div className="panel-header">
        <div>
          <h2>Start from a governed template</h2>
          <p>{registry ? "New workflows stay inactive until you publish and activate them." : "Loading governed templates…"}</p>
        </div>
      </div>
      <div className="studio-template-filters">
        <label className="field"><span>Search templates</span><input aria-label="Search templates" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search outcomes or capabilities" /></label>
        <label className="field"><span>Business category</span>
          <select aria-label="Template category" value={category} onChange={(event) => setCategory(event.target.value)}>
            <option value="all">All categories</option>
            {categories.map((item) => <option key={item} value={item}>{item}</option>)}
          </select>
        </label>
      </div>
      {pending ? (
        <div className="studio-template-config">
          <div><strong>Configure {pending.name}</strong><p>Only the fields this template declares are sent.</p></div>
          <div className="studio-template-config-fields">
            {pending.required_user_configuration.map((field) => (
              <label className="field" key={field}><span>{humanize(field)}</span><input aria-label={field} value={values[field] || ""} onChange={(event) => setValues((current) => ({ ...current, [field]: event.target.value }))} /></label>
            ))}
          </div>
          <div className="page-actions">
            <Button onClick={() => setPending(null)}>Cancel</Button>
            <Button variant="primary" disabled={busy} onClick={() => void create(pending)}>Create workflow</Button>
          </div>
        </div>
      ) : null}
      <div className="studio-template-grid">
        {templates.map((template) => (
          <button className="studio-template" key={template.id} onClick={() => { setPending(template); setValues({}); }}>
            <span className="studio-template-icon"><Sparkles size={17} /></span>
            <span className="studio-template-meta">{template.business_category} · {humanize(template.supported_trigger)}</span>
            <strong>{template.name}</strong>
            <p>{template.description}</p>
            <small>{template.intended_outcome}</small>
            <span className="studio-template-compat">{template.runtime_compatibility === "supported" ? "Executable" : "Design-only"} · {template.required_user_configuration.length} setup fields</span>
            <span className="text-button">Configure template <Plus size={13} /></span>
          </button>
        ))}
      </div>
    </section>
  );
}

function Editor({ workflow, workflows, registry, members, onSwitch, onUpdated, onToast, onHistory }: {
  workflow: StudioWorkflow;
  workflows: StudioWorkflow[];
  registry: StudioRegistry;
  members: Member[];
  onSwitch: (id: string) => void;
  onUpdated: (workflow: StudioWorkflow) => void;
  onToast: (message: string) => void;
  onHistory: (runId?: string) => void;
}) {
  const [nodes, setNodes] = useState<FlowNode[]>(() => toFlowNodes(workflow.draft.graph, registry.node_types));
  const [edges, setEdges] = useState<Edge[]>(() => toFlowEdges(workflow.draft.graph));
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [busy, setBusy] = useState("");
  const [runOpen, setRunOpen] = useState(false);
  const [runInput, setRunInput] = useState("{}");
  const [runError, setRunError] = useState("");
  const flow = useRef<ReactFlowInstance<FlowNode, Edge> | null>(null);
  const canvas = useRef<HTMLElement>(null);

  const baseline = useMemo(
    () => JSON.stringify(toGraph(toFlowNodes(workflow.draft.graph, registry.node_types), toFlowEdges(workflow.draft.graph))),
    [registry, workflow.draft]);
  const dirty = JSON.stringify(toGraph(nodes, edges)) !== baseline;

  useEffect(() => {
    setStudioDirty(dirty);
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);
  useEffect(() => () => setStudioDirty(false), []);

  const issues = dirty ? [] : allIssues(workflow);
  const errors = errorCount(issues);
  const unpublished = workflow.draft_version !== workflow.published_version;
  const selected = nodes.find((node) => node.selected) ?? null;
  const shownNodes: FlowNode[] = nodes.map((node) => ({ ...node, data: { ...node.data, issues: issues.filter((issue) => issue.node_id === node.id && issue.severity === "error").length } }));

  const select = (id: string) => setNodes((current) => current.map((node) => ({ ...node, selected: node.id === id })));
  const onNodesChange = (changes: NodeChange<FlowNode>[]) => setNodes((current) => applyNodeChanges(changes, current));
  const onEdgesChange = (changes: EdgeChange[]) => setEdges((current) => applyEdgeChanges(changes, current));
  const connect = (connection: Connection) => setEdges((current) => addEdge({ ...connection, id: `edge-${crypto.randomUUID().slice(0, 8)}` }, current));

  const addNode = (definition: StudioRegistryNode) => {
    const id = `${definition.type}-${crypto.randomUUID().slice(0, 6)}`;
    const rightmost = nodes.reduce((edge, node) => Math.max(edge, node.position.x), -210);
    const [next] = toFlowNodes({ schema_version: 1, nodes: [{ id, type: definition.type, label: definition.label, config: {}, ui: { x: rightmost + 290, y: nodes.at(-1)?.position.y ?? 140 } }], edges: [] }, registry.node_types);
    setNodes((current) => [...current.map((node) => ({ ...node, selected: false })), { ...next, selected: true }]);
    setPaletteOpen(false);
  };
  const removeNode = (id: string) => {
    setNodes((current) => current.filter((node) => node.id !== id));
    setEdges((current) => current.filter((edge) => edge.source !== id && edge.target !== id));
  };
  const patchData = (id: string, patch: Partial<FlowNode["data"]>) => setNodes((current) => current.map((node) => (node.id === id ? { ...node, data: { ...node.data, ...patch } } : node)));

  const run = async (action: string, call: () => Promise<StudioWorkflow>, message: string) => {
    setBusy(action);
    try {
      const updated = await call();
      onUpdated(updated);
      if (action === "save") {
        setNodes(toFlowNodes(updated.draft.graph, registry.node_types));
        setEdges(toFlowEdges(updated.draft.graph));
      }
      onToast(message);
    } catch (error) {
      onToast(failureMessage(error));
    } finally {
      setBusy("");
    }
  };

  const start = async () => {
    let input: unknown;
    try {
      input = JSON.parse(runInput);
    } catch {
      input = null;
    }
    if (!input || typeof input !== "object" || Array.isArray(input)) {
      setRunError("Run input must be a JSON object, for example {}.");
      return;
    }
    setBusy("run");
    try {
      // A fresh key per deliberate start; the button is disabled while this one is in flight.
      const next = await runAutomationStudioWorkflow(workflow.id, input as Record<string, unknown>, crypto.randomUUID());
      setRunOpen(false);
      onUpdated({ ...workflow, last_run: { id: next.id, state: next.state, created_at: next.created_at } });
      onToast(`Run ${stateLabel(next.state).toLowerCase()}.`);
      onHistory(next.id);
    } catch (error) {
      setRunError(failureMessage(error));
    } finally {
      setBusy("");
    }
  };

  // A wide graph opens at its first step at a readable size instead of being shrunk to fit.
  const openReadable = async (instance: ReactFlowInstance<FlowNode, Edge>) => {
    flow.current = instance;
    await instance.fitView({ padding: 0.15, maxZoom: 1 });
    const readable = 0.8;
    if (instance.getZoom() >= readable) return;
    const bounds = instance.getNodesBounds(instance.getNodes());
    const height = canvas.current?.clientHeight ?? 480;
    void instance.setViewport({ x: 24 - bounds.x * readable, y: height / 2 - (bounds.y + bounds.height / 2) * readable, zoom: readable });
  };

  const groups = new Map<string, StudioRegistryNode[]>();
  for (const node of registry.node_types) groups.set(node.category, [...(groups.get(node.category) || []), node]);

  return (
    <div className="studio-editor-shell">
      <div className="studio-toolbar panel">
        <select aria-label="Automation Studio workflow" value={workflow.id} onChange={(event) => onSwitch(event.target.value)}>
          {workflows.map((item) => <option key={item.id} value={item.id}>{item.name} · v{item.draft_version}</option>)}
        </select>
        <div className="studio-toolbar-status">
          <Badge tone={statusTone(workflow.status)}>{STATUS_TEXT[workflow.status] ?? workflow.status}</Badge>
          {workflow.published_version ? <span>v{workflow.published_version} published</span> : <span>Never published</span>}
          <span role="status" className={dirty ? "studio-dirty" : ""}>{dirty ? "Unsaved changes" : unpublished && workflow.published_version ? `Draft v${workflow.draft_version} not published` : "Saved"}</span>
        </div>
        <div className="page-actions">
          <Button onClick={() => setPaletteOpen((value) => !value)} aria-pressed={paletteOpen}>Nodes</Button>
          <Button onClick={() => void flow.current?.fitView({ padding: 0.15, maxZoom: 1, duration: 160 })}>Fit view</Button>
          <Button onClick={() => void run("save", () => saveAutomationStudioDraft(workflow.id, { graph: toGraph(nodes, edges), expected_version: workflow.optimistic_version }), "Automation Studio draft saved.")} disabled={!dirty || busy !== ""}><Save size={14} /> {busy === "save" ? "Saving…" : "Save draft"}</Button>
          <Button onClick={() => void run("publish", () => publishAutomationStudioWorkflow(workflow.id), "Immutable version published. Activate it when ready to execute.")} disabled={dirty || !unpublished || errorCount(workflow.draft.validation.issues) > 0 || busy !== ""}><ShieldCheck size={14} /> Publish</Button>
          {workflow.status === "active"
            ? <Button onClick={() => void run("deactivate", () => deactivateAutomationStudioWorkflow(workflow.id), "Workflow deactivated. Existing runs are preserved.")} disabled={busy !== ""}><Pause size={14} /> Deactivate</Button>
            : <Button onClick={() => void run("activate", () => activateAutomationStudioWorkflow(workflow.id), "Workflow activated. New events can now create durable runs.")} disabled={!workflow.published_version || dirty || (!unpublished && errors > 0) || busy !== ""}><Play size={14} /> Activate</Button>}
          <Button variant="primary" onClick={() => { setRunError(""); setRunOpen(true); }} disabled={workflow.status !== "active" || busy !== ""}><Play size={14} /> Run now</Button>
          <Button onClick={() => onHistory()}><History size={14} /> Runs</Button>
        </div>
      </div>

      <div className={`studio-editor-row${paletteOpen ? " palette-open" : ""}${selected ? " inspector-open" : ""}`}>
        {paletteOpen ? (
          <aside className="panel studio-palette" aria-label="Node registry">
            <div className="panel-header"><div><h2>Node registry</h2><p>Add a step, then connect it.</p></div></div>
            {[...groups.entries()].map(([category, definitions]) => (
              <section className="studio-palette-group" key={category}>
                <h3>{category}</h3>
                {definitions.map((definition) => (
                  <button key={definition.type} onClick={() => addNode(definition)} disabled={definition.execution_support === "unavailable"} title={definition.description}>
                    <strong>{definition.label}</strong>
                    <small>{definition.execution_support === "supported" ? (definition.approval_required ? "Needs approval" : "") : definition.execution_support === "draft_only" ? "Design-only" : "Unavailable"}</small>
                  </button>
                ))}
              </section>
            ))}
          </aside>
        ) : null}
        <section ref={canvas} className="panel studio-canvas" aria-label="Automation Studio canvas">
          <ReactFlow
            nodes={shownNodes}
            edges={edges}
            nodeTypes={studioNodeTypes}
            onInit={(instance) => { window.setTimeout(() => void openReadable(instance), 60); }}
            minZoom={0.3}
            maxZoom={1.4}
            onNodesChange={onNodesChange}
            onEdgesChange={onEdgesChange}
            onConnect={connect}
            deleteKeyCode={["Backspace", "Delete"]}
          >
            <Background gap={20} size={1} />
            <Controls showInteractive={false} position="bottom-right" />
          </ReactFlow>
        </section>
        {selected ? (
          <Inspector
            key={selected.id}
            node={selected}
            nodes={nodes}
            edges={edges}
            definition={registry.node_types.find((item) => item.type === selected.data.type)}
            members={members}
            issues={issues.filter((issue) => issue.node_id === selected.id)}
            onLabel={(label) => patchData(selected.id, { label })}
            onConfig={(config) => patchData(selected.id, { config })}
            onConnect={(target, handle) => connect({ source: selected.id, target, sourceHandle: handle === "default" ? null : handle, targetHandle: null })}
            onDisconnect={(id) => setEdges((current) => current.filter((edge) => edge.id !== id))}
            onRemove={() => removeNode(selected.id)}
            onClose={() => select("")}
          />
        ) : null}
      </div>

      <details className="panel studio-validation" open={errors > 0}>
        <summary>
          {dirty ? "Validation · save the draft to check these changes" : `Validation · ${errors} ${errors === 1 ? "error" : "errors"} · ${issues.length - errors} warnings`}
        </summary>
        {issues.length ? (
          <div className="studio-issues">
            {issues.map((issue) => (
              <button type="button" className={`studio-issue ${issue.severity}`} key={`${issue.code}-${issue.node_id ?? ""}-${issue.message}`} onClick={() => issue.node_id && select(issue.node_id)}>
                <CircleAlert size={14} aria-hidden="true" />
                <span><strong>{nodes.find((node) => node.id === issue.node_id)?.data.label ?? "Workflow"}</strong><small>{issue.message}</small></span>
              </button>
            ))}
          </div>
        ) : dirty ? null : <p className="ex-note">No problems found. This version can be activated.</p>}
      </details>

      <Modal open={runOpen} title="Run workflow" description={`Starts published version ${workflow.published_version ?? ""} with the input below.`} onClose={() => setRunOpen(false)}>
        <div className="studio-run-dialog">
          <label className="field">
            <span>Manual JSON input</span>
            <textarea aria-label="Manual workflow input" rows={6} value={runInput} onChange={(event) => { setRunInput(event.target.value); setRunError(""); }} />
          </label>
          <p className="ex-note">Values are read by steps as $input.name. Use {"{}"} when no input is needed.</p>
          {runError ? <p className="ex-step-error" role="alert">{runError}</p> : null}
          <div className="page-actions">
            <Button onClick={() => setRunOpen(false)}>Cancel</Button>
            <Button variant="primary" disabled={busy !== ""} onClick={() => void start()}><Play size={13} /> {busy === "run" ? "Running…" : "Start run"}</Button>
          </div>
        </div>
      </Modal>
    </div>
  );
}

type FieldSpec = { label: string; kind: "text" | "textarea" | "number" | "select" | "member"; help?: string; options?: Option[] };

const LEAD_STATUSES: Option[] = ["new", "contacted", "qualified", "unqualified", "won", "lost"].map((value) => [value, humanize(value)]);
const LEAD_FIELDS: Option[] = [["status", "Status"], ["title", "Title"], ["source", "Source"], ["owner_user_id", "Owner"], ["notes", "Notes"]];
const CONDITION_FIELDS: Option[] = [
  ...LEAD_FIELDS.map(([value, label]): Option => [`lead.${value}`, `Lead ${label.toLowerCase()}`]),
  ["inquiry.subject", "Inquiry subject"],
  ["inquiry.body", "Inquiry message"],
];
const OPERATORS: Option[] = [["equals", "equals"], ["not_equals", "does not equal"], ["greater_than", "is greater than"], ["less_than", "is less than"], ["contains", "contains"], ["exists", "has a value"]];
/** Applied by the runtime although the registry does not list them. */
const EXTRA_FIELDS: Record<string, string[]> = { create_task: ["description", "lead_id", "assignee_user_id", "due_in_seconds"], update_lead: ["lead_id"], assign_owner: ["lead_id"] };
const OUTPUTS: Record<string, string> = {
  create_task: "The created task and its linked lead.",
  update_lead: "The updated lead and the new value.",
  assign_owner: "The lead and its new owner.",
  condition: "Whether the comparison passed, which chooses the Yes or No path.",
  branch: "Whether the comparison passed, which chooses the Yes or No path.",
  classify_inquiry: "A rule-based category for the inquiry.",
  score_lead: "A score from deterministic record rules.",
  draft_follow_up: "A draft that is stored and never sent.",
  draft_email: "A draft that is stored and never sent.",
  draft_notification: "A draft that is stored and never sent.",
  human_approval: "The approval decision and the operation it authorized.",
};

function fieldSpec(type: string, key: string, config: Record<string, unknown>): FieldSpec {
  const specs: Record<string, FieldSpec> = {
    title: { label: "Task title", kind: "text" },
    description: { label: "Task description", kind: "textarea", help: "Saved on the created task." },
    priority: { label: "Priority", kind: "select", options: [["low", "Low"], ["normal", "Normal"], ["high", "High"], ["urgent", "Urgent"]] },
    lead_id: { label: "Lead", kind: "text", help: type === "create_task" ? "Use $trigger.lead_id to link the lead that started the run, or leave empty." : "Leave empty to use the lead that started the run." },
    assignee_user_id: { label: "Assignee", kind: "member" },
    owner_id: { label: "New owner", kind: "member" },
    due_in_seconds: { label: "Due after (seconds)", kind: "number", help: "86400 is one day. Leave empty for no due date." },
    interval_seconds: { label: "Run every (seconds)", kind: "number", help: "Between 60 and 31536000. 86400 is daily." },
    operator: { label: "Comparison", kind: "select", options: OPERATORS },
    note: { label: "Note for the approver", kind: "textarea" },
    subject: { label: "Subject", kind: "text" },
    body: { label: "Message", kind: "textarea" },
    message: { label: "Message", kind: "textarea" },
    to: { label: "Recipient", kind: "text", help: "Drafts are never sent." },
    from_state: { label: "From status", kind: "select", options: LEAD_STATUSES },
    to_state: { label: "To status", kind: "select", options: LEAD_STATUSES },
    field: { label: "Field", kind: "select", options: type === "update_lead" ? LEAD_FIELDS : CONDITION_FIELDS },
  };
  if (key === "value") {
    const field = String(config.field ?? "");
    if (field === "status" || field === "lead.status") return { label: "Value", kind: "select", options: LEAD_STATUSES };
    if (field === "owner_user_id" || field === "lead.owner_user_id") return { label: "Value", kind: "member" };
    return { label: "Value", kind: "text" };
  }
  return specs[key] ?? { label: humanize(key), kind: "text" };
}

function Inspector({ node, nodes, edges, definition, members, issues, onLabel, onConfig, onConnect, onDisconnect, onRemove, onClose }: {
  node: FlowNode;
  nodes: FlowNode[];
  edges: Edge[];
  definition?: StudioRegistryNode;
  members: Member[];
  issues: StudioIssue[];
  onLabel: (label: string) => void;
  onConfig: (config: Record<string, unknown>) => void;
  onConnect: (target: string, handle: string) => void;
  onDisconnect: (id: string) => void;
  onRemove: () => void;
  onClose: () => void;
}) {
  const config = node.data.config;
  const fields = [...new Set([...(definition?.config_fields ?? []), ...(EXTRA_FIELDS[node.data.type] ?? [])])];
  const handles = node.data.sourceHandles;
  const outgoing = edges.filter((edge) => edge.source === node.id);
  const name = (id: string) => nodes.find((item) => item.id === id)?.data.label ?? id;
  const branchName = (handle: string) => (handle === "true" || handle === "yes" ? "Yes" : handle === "false" || handle === "no" ? "No" : "Next");

  const set = (key: string, raw: string, numeric: boolean) => {
    const next = { ...config };
    if (raw === "") delete next[key];
    else next[key] = numeric && !Number.isNaN(Number(raw)) ? Number(raw) : raw;
    onConfig(next);
  };

  return (
    <aside className="panel studio-inspector" aria-label="Step settings">
      <div className="panel-header">
        <div><h2>Inspector</h2><p>{definition?.label ?? humanize(node.data.type)}</p></div>
        <Button size="sm" variant="ghost" onClick={onClose}>Close</Button>
      </div>
      <div className="studio-inspector-body">
        {definition?.description ? <p className="ex-note">{definition.description}</p> : null}
        <label className="field"><span>Step name</span><input value={node.data.label} maxLength={120} onChange={(event) => onLabel(event.target.value)} /></label>

        {fields.length ? <h3>Inputs</h3> : null}
        {fields.map((key) => {
          const spec = fieldSpec(node.data.type, key, config);
          const current = String(config[key] ?? "");
          const numeric = spec.kind === "number" || (key === "value" && ["greater_than", "less_than"].includes(String(config.operator)));
          const options: Option[] | undefined = spec.kind === "member" ? members.map((member) => [member.user_id, member.full_name || member.email]) : spec.options;
          return (
            <label className="field" key={key}>
              <span>{spec.label}</span>
              {options ? (
                <select aria-label={key} value={current} onChange={(event) => set(key, event.target.value, false)}>
                  <option value="">Not set</option>
                  {spec.kind === "member" ? <option value="$input.owner_id">From run input (owner_id)</option> : null}
                  {current && current !== "$input.owner_id" && !options.some(([value]) => value === current) ? <option value={current}>{current}</option> : null}
                  {options.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                </select>
              ) : spec.kind === "textarea" ? (
                <textarea aria-label={key} rows={3} value={current} onChange={(event) => set(key, event.target.value, false)} />
              ) : (
                <input aria-label={key} inputMode={numeric ? "numeric" : undefined} value={current} onChange={(event) => set(key, event.target.value, numeric)} />
              )}
              {spec.help ? <small>{spec.help}</small> : null}
            </label>
          );
        })}

        {node.data.type === "human_approval" ? <p className="ex-note">The run pauses here. Approving performs the next step and resumes automatically; rejecting ends the run.</p> : null}
        {definition?.approval_required ? <p className="ex-note">This operation must come directly after a Human approval step.</p> : null}

        {handles.length ? (
          <>
            <h3>Connections</h3>
            {outgoing.map((edge) => (
              <div className="studio-connection" key={edge.id}>
                <span>{branchName(edge.sourceHandle ?? "default")} → {name(edge.target)}</span>
                <Button size="sm" variant="ghost" aria-label={`Remove connection to ${name(edge.target)}`} onClick={() => onDisconnect(edge.id)}>Remove</Button>
              </div>
            ))}
            {handles.filter((handle) => !outgoing.some((edge) => (edge.sourceHandle ?? "default") === handle)).map((handle) => (
              <label className="field" key={handle}>
                <span>{handles.length > 1 ? `${branchName(handle)} path goes to` : "Next step"}</span>
                <select aria-label={handles.length > 1 ? `Connect ${branchName(handle)} path to` : "Connect selected node to"} value="" onChange={(event) => { if (event.target.value) onConnect(event.target.value, handle); }}>
                  <option value="">Choose a step…</option>
                  {nodes.filter((item) => item.id !== node.id && !edges.some((edge) => edge.target === item.id)).map((item) => <option key={item.id} value={item.id}>{item.data.label}</option>)}
                </select>
              </label>
            ))}
          </>
        ) : null}

        {OUTPUTS[node.data.type] ? <><h3>Output</h3><p className="ex-note">{OUTPUTS[node.data.type]}</p></> : null}
        {issues.length ? <><h3>Problems</h3>{issues.map((issue) => <p className="ex-step-error" key={issue.code}>{issue.message}</p>)}</> : null}
        <Button onClick={onRemove}><Trash2 size={13} /> Delete step</Button>
      </div>
    </aside>
  );
}
