"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  addEdge,
  Background,
  Controls,
  Handle,
  MiniMap,
  Position,
  ReactFlow,
  type Connection,
  type Edge,
  type Node,
  type NodeProps,
} from "@xyflow/react";
import { ArrowLeft, Check, CircleAlert, GitBranch, Pause, Play, Plus, RefreshCw, RotateCcw, Save, ShieldCheck, Sparkles, Workflow } from "lucide-react";
import {
  activateAutomationStudioWorkflow,
  cancelAutomationStudioRun,
  deactivateAutomationStudioWorkflow,
  failureMessage,
  getAutomationStudioRegistry,
  getAutomationStudioRun,
  instantiateAutomationStudioTemplate,
  listAutomationStudioWorkflows,
  listAutomationStudioRuns,
  publishAutomationStudioWorkflow,
  retryAutomationStudioRun,
  runAutomationStudioWorkflow,
  saveAutomationStudioDraft,
  type StudioGraph,
  type StudioIssue,
  type StudioRegistry,
  type StudioRegistryNode,
  type StudioRun,
  type StudioTemplate,
  type StudioWorkflow,
} from "@/data/resources";
import { Badge, Button } from "./components";

type StudioNodeData = { label: string; type: string; config: Record<string, unknown>; support: StudioRegistryNode["execution_support"]; sourceHandles?: string[]; state?: string };
type FlowNode = Node<StudioNodeData>;
const nodeTypes = { studio: StudioNode };

function StudioNode({ data, selected }: NodeProps<FlowNode>) {
  const sourceHandles = data.sourceHandles || ["default"];
  return (
    <div className={`studio-node ${selected ? "studio-node-selected" : ""} ${data.state ? `studio-node-${data.state}` : ""}`}>
      <Handle type="target" position={Position.Left} className="studio-handle" />
      <div className="studio-node-kicker"><span><Workflow size={12} /></span>{data.type.replaceAll("_", " ")}</div>
      <strong>{data.label}</strong>
      <small>{data.state || (data.support === "draft_only" ? "Design-only" : data.support === "unavailable" ? "Unavailable" : "Validated")}</small>
      {sourceHandles.map((handle, index) => <Handle key={handle} type="source" position={Position.Right} id={handle === "default" ? undefined : handle} className="studio-handle" style={{ top: `${((index + 1) / (sourceHandles.length + 1)) * 100}%` }} />)}
    </div>
  );
}

function toFlowNodes(graph: StudioGraph, registry: StudioRegistryNode[], stepStates: Record<string, string> = {}): FlowNode[] {
  const definitions = new Map(registry.map((item) => [item.type, item]));
  return graph.nodes.map((node, index) => {
    const definition = definitions.get(node.type);
    const x = typeof node.ui.x === "number" ? node.ui.x : 80 + (index % 4) * 260;
    const y = typeof node.ui.y === "number" ? node.ui.y : 120 + Math.floor(index / 4) * 160;
    return { id: node.id, type: "studio", position: { x, y }, data: { label: node.label || definition?.label || node.type, type: node.type, config: node.config || {}, support: definition?.execution_support || "unavailable", sourceHandles: definition?.source_handles || ["default"], state: stepStates[node.id] } };
  });
}
function toFlowEdges(graph: StudioGraph): Edge[] {
  return graph.edges.map((edge) => ({ id: edge.id, source: edge.source, target: edge.target, sourceHandle: edge.source_handle || undefined, targetHandle: edge.target_handle || undefined, label: edge.label || undefined, animated: false }));
}
function toGraph(nodes: FlowNode[], edges: Edge[]): StudioGraph {
  return {
    schema_version: 1,
    nodes: nodes.map((node) => ({ id: node.id, type: node.data.type, label: node.data.label, config: node.data.config, ui: { x: Math.round(node.position.x), y: Math.round(node.position.y) } })),
    edges: edges.map((edge) => ({ id: edge.id, source: edge.source, target: edge.target, source_handle: edge.sourceHandle || null, target_handle: edge.targetHandle || null, label: typeof edge.label === "string" ? edge.label : null })),
  };
}

export function AutomationStudioWorkspace({ onClose, onToast }: { onClose: () => void; onToast: (message: string) => void }) {
  const [registry, setRegistry] = useState<StudioRegistry | null>(null);
  const [workflows, setWorkflows] = useState<StudioWorkflow[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [nodes, setNodes] = useState<FlowNode[]>([]);
  const [edges, setEdges] = useState<Edge[]>([]);
  const [selectedNodeId, setSelectedNodeId] = useState("");
  const [issues, setIssues] = useState<StudioIssue[]>([]);
  const [runs, setRuns] = useState<StudioRun[]>([]);
  const [selectedRun, setSelectedRun] = useState<StudioRun | null>(null);
  const [runInput, setRunInput] = useState("{}");
  const [runBusy, setRunBusy] = useState(false);
  const [saving, setSaving] = useState(false);
  const [templateSearch, setTemplateSearch] = useState("");
  const [templateCategory, setTemplateCategory] = useState("all");
  const [runStateFilter, setRunStateFilter] = useState("");
  const [runTriggerFilter, setRunTriggerFilter] = useState("");
  const [selectedStepId, setSelectedStepId] = useState("");
  const [pendingTemplate, setPendingTemplate] = useState<StudioTemplate | null>(null);
  const [templateConfig, setTemplateConfig] = useState<Record<string, string>>({});
  const [canvasReady, setCanvasReady] = useState(false);
  const slugCounter = useRef(0);
  const edgeCounter = useRef(0);
  const pollCount = useRef(0);
  const canvasRef = useRef<HTMLElement | null>(null);
  const galleryIntent = useRef(false);

  const selectedWorkflow = workflows.find((workflow) => workflow.id === selectedId) || null;
  const selectedNode = nodes.find((node) => node.id === selectedNodeId) || null;
  const selectedDefinition = registry?.node_types.find((item) => item.type === selectedNode?.data.type);
  const selectedStep = selectedRun?.steps.find((step) => step.id === selectedStepId) || selectedRun?.steps[0] || null;
  const filteredTemplates = useMemo(() => {
    const query = templateSearch.trim().toLowerCase();
    return (registry?.templates || []).filter((template) =>
      (templateCategory === "all" || template.business_category === templateCategory) &&
      (!query || `${template.name} ${template.description} ${template.intended_outcome}`.toLowerCase().includes(query))
    );
  }, [registry, templateCategory, templateSearch]);
  const templateCategories = useMemo(() => [...new Set((registry?.templates || []).map((template) => template.business_category))], [registry]);
  const grouped = useMemo(() => {
    const groups = new Map<string, StudioRegistryNode[]>();
    for (const node of registry?.node_types || []) groups.set(node.category, [...(groups.get(node.category) || []), node]);
    return [...groups.entries()];
  }, [registry]);

  const load = useCallback(async () => {
    try {
      const [nextRegistry, nextWorkflows] = await Promise.all([getAutomationStudioRegistry(), listAutomationStudioWorkflows()]);
      setRegistry(nextRegistry);
      setWorkflows(nextWorkflows);
      if (nextWorkflows.length) setSelectedId((current) => {
        if (galleryIntent.current) return "";
        return nextWorkflows.some((item) => item.id === current) ? current : nextWorkflows[0].id;
      });
    } catch (error) { onToast(failureMessage(error)); }
  }, [onToast]);
  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    if (!selectedWorkflow || !registry) return;
    setNodes(toFlowNodes(selectedWorkflow.draft.graph, registry.node_types));
    setEdges(toFlowEdges(selectedWorkflow.draft.graph));
    setIssues(selectedWorkflow.draft.validation.issues || []);
    setSelectedNodeId("");
  }, [registry, selectedWorkflow]);
  useEffect(() => {
    const workflowId = selectedWorkflow?.id;
    if (!workflowId) {
      setCanvasReady(false);
      return;
    }
    const element = canvasRef.current;
    if (!element) return;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const update = () => {
      if (timer) clearTimeout(timer);
      timer = setTimeout(() => setCanvasReady(element.clientWidth > 0 && element.clientHeight > 0), 50);
    };
    update();
    const observer = new ResizeObserver(update);
    observer.observe(element);
    return () => {
      observer.disconnect();
      if (timer) clearTimeout(timer);
    };
  }, [selectedWorkflow?.id]);
  const refreshRuns = useCallback(async () => {
    if (!selectedWorkflow) return;
    try {
      const result = await listAutomationStudioRuns(selectedWorkflow.id, { state: runStateFilter || undefined, trigger_type: runTriggerFilter || undefined });
      setRuns(result.items);
      setSelectedRun((current) => current ? result.items.find((item) => item.id === current.id) || current : result.items[0] || null);
    } catch (error) { onToast(failureMessage(error)); }
  }, [onToast, runStateFilter, runTriggerFilter, selectedWorkflow]);
  useEffect(() => { void refreshRuns(); }, [refreshRuns]);
  useEffect(() => {
    const workflowId = selectedWorkflow?.id;
    const runId = selectedRun?.id;
    const runState = selectedRun?.state;
    if (!workflowId || !runId || !["queued", "running", "retry_scheduled"].includes(runState || "")) return;
    pollCount.current = 0;
    const timer = window.setInterval(() => {
      pollCount.current += 1;
      if (pollCount.current > 40) { window.clearInterval(timer); return; }
      void getAutomationStudioRun(workflowId, runId).then((next) => {
        setSelectedRun(next);
        setRuns((current) => current.map((item) => item.id === next.id ? next : item));
      }).catch(() => undefined);
    }, 1500);
    return () => window.clearInterval(timer);
  }, [selectedRun?.id, selectedRun?.state, selectedWorkflow?.id]);
  const stepStates = useMemo(() => Object.fromEntries((selectedRun?.steps || []).map((step) => [step.node_id, step.state])), [selectedRun]);
  useEffect(() => {
    if (!selectedWorkflow || !registry) return;
    setNodes(toFlowNodes(selectedRun?.graph || selectedWorkflow.draft.graph, registry.node_types, stepStates));
  }, [registry, selectedRun?.graph, selectedWorkflow, stepStates]);

  const beginTemplate = (template: StudioTemplate) => {
    setPendingTemplate(template);
    setTemplateConfig({});
  };
  const createFromTemplate = async (template: StudioTemplate, configuration: Record<string, string>) => {
    try {
      slugCounter.current += 1;
      const slug = `${template.id}-${Date.now().toString(36)}-${slugCounter.current}`.slice(0, 80);
      const normalized = Object.fromEntries(Object.entries(configuration).filter(([, value]) => value.trim()).map(([key, value]) => [key, key === "interval_seconds" ? Number(value) : value]));
      const created = await instantiateAutomationStudioTemplate(template.id, { name: template.name, slug, description: template.description, configuration: normalized });
      setWorkflows((current) => [created, ...current]);
      galleryIntent.current = false;
      setSelectedId(created.id);
      setPendingTemplate(null);
      onToast("Automation Studio draft created.");
    } catch (error) { onToast(failureMessage(error)); }
  };
  const addNode = (definition: StudioRegistryNode) => {
    const id = `${definition.type}-${nodes.length + 1}`;
    setNodes((current) => [...current, { id, type: "studio", position: { x: 120 + (current.length % 3) * 260, y: 100 + Math.floor(current.length / 3) * 170 }, data: { label: definition.label, type: definition.type, config: {}, support: definition.execution_support, sourceHandles: definition.source_handles } }]);
    setSelectedNodeId(id);
  };
  const connect = useCallback((connection: Connection) => {
    edgeCounter.current += 1;
    setEdges((current) => addEdge({ ...connection, id: `edge-${edgeCounter.current}` }, current));
  }, []);
  const connectSelected = (target: string) => {
    if (!selectedNodeId || !target || selectedNodeId === target) return;
    connect({ source: selectedNodeId, target, sourceHandle: null, targetHandle: null });
  };
  const updateNodeConfig = (field: string, value: string) => {
    if (!selectedNodeId) return;
    setNodes((current) => current.map((node) => node.id === selectedNodeId ? { ...node, data: { ...node.data, config: { ...node.data.config, [field]: value } } } : node));
  };
  const save = async () => {
    if (!selectedWorkflow) return;
    setSaving(true);
    try {
      const updated = await saveAutomationStudioDraft(selectedWorkflow.id, { graph: toGraph(nodes, edges), expected_version: selectedWorkflow.optimistic_version });
      setWorkflows((current) => current.map((item) => item.id === updated.id ? updated : item));
      setIssues(updated.draft.validation.issues || []);
      onToast("Automation Studio draft saved.");
    } catch (error) { onToast(failureMessage(error)); }
    finally { setSaving(false); }
  };
  const publish = async () => {
    if (!selectedWorkflow || issues.some((issue) => issue.severity === "error")) return;
    try {
      const updated = await publishAutomationStudioWorkflow(selectedWorkflow.id);
      setWorkflows((current) => current.map((item) => item.id === updated.id ? updated : item));
      onToast("Immutable version published. Activate it when ready to execute.");
    } catch (error) { onToast(failureMessage(error)); }
  };
  const activate = async () => {
    if (!selectedWorkflow) return;
    try {
      const updated = await activateAutomationStudioWorkflow(selectedWorkflow.id);
      setWorkflows((current) => current.map((item) => item.id === updated.id ? updated : item));
      onToast("Workflow activated. New events can now create durable runs.");
    } catch (error) { onToast(failureMessage(error)); }
  };
  const deactivate = async () => {
    if (!selectedWorkflow) return;
    try {
      const updated = await deactivateAutomationStudioWorkflow(selectedWorkflow.id);
      setWorkflows((current) => current.map((item) => item.id === updated.id ? updated : item));
      onToast("Workflow deactivated. Existing runs are preserved.");
    } catch (error) { onToast(failureMessage(error)); }
  };
  const runNow = async () => {
    if (!selectedWorkflow) return;
    setRunBusy(true);
    try {
      const input = JSON.parse(runInput) as Record<string, unknown>;
      if (!input || Array.isArray(input)) throw new Error("Input must be a JSON object");
      const next = await runAutomationStudioWorkflow(selectedWorkflow.id, input);
      setSelectedRun(next);
      setRuns((current) => [next, ...current.filter((item) => item.id !== next.id)]);
      onToast(`Run ${next.state}. Persistent step history is available below.`);
    } catch (error) { onToast(error instanceof SyntaxError ? "Run input must be valid JSON." : failureMessage(error)); }
    finally { setRunBusy(false); }
  };
  const cancelSelected = async () => {
    if (!selectedWorkflow || !selectedRun) return;
    try { const next = await cancelAutomationStudioRun(selectedWorkflow.id, selectedRun.id); setSelectedRun(next); setRuns((current) => current.map((item) => item.id === next.id ? next : item)); } catch (error) { onToast(failureMessage(error)); }
  };
  const retrySelected = async () => {
    if (!selectedWorkflow || !selectedRun) return;
    try { const next = await retryAutomationStudioRun(selectedWorkflow.id, selectedRun.id); setSelectedRun(next); setRuns((current) => [next, ...current.filter((item) => item.id !== next.id)]); } catch (error) { onToast(failureMessage(error)); }
  };

  return (
    <main className="module-main automation-studio-main">
      <div className="module-heading"><div><div className="eyebrow"><span className="live-dot" /> Automation Studio</div><h1>Visual workflow builder</h1><p>Design, activate, and observe durable workflow runs with server-owned execution controls.</p></div><div className="page-actions"><Button onClick={onClose}><ArrowLeft size={14} /> Back to workflows</Button>{selectedWorkflow && <><Button onClick={() => { galleryIntent.current = true; setSelectedId(""); }}><Plus size={14} /> New from template</Button><Button onClick={() => void save()} disabled={saving}><Save size={14} /> {saving ? "Saving…" : "Save draft"}</Button><Button variant="primary" onClick={() => void publish()} disabled={saving || issues.some((issue) => issue.severity === "error")}><ShieldCheck size={14} /> Publish</Button>{selectedWorkflow.status === "active" ? <Button onClick={() => void deactivate()}><Pause size={14} /> Deactivate</Button> : <Button onClick={() => void activate()} disabled={!selectedWorkflow.published_version || issues.some((issue) => issue.severity === "error")}><Play size={14} /> Activate</Button>}</>}</div></div>
      {!selectedWorkflow ? <section className="panel studio-templates"><div className="panel-header"><div><h2>Start from a governed template</h2><p>{registry ? `${registry.templates.length} executable starting points with setup, permission, approval, and limitation metadata. Recommended templates stay inactive until you create, publish, and activate them.` : "Loading governed templates…"}</p></div></div><div className="studio-template-filters"><label className="field"><span>Search templates</span><input aria-label="Search templates" value={templateSearch} onChange={(event) => setTemplateSearch(event.target.value)} placeholder="Search outcomes or capabilities" /></label><label className="field"><span>Business category</span><select aria-label="Template category" value={templateCategory} onChange={(event) => setTemplateCategory(event.target.value)}><option value="all">All categories</option>{templateCategories.map((category) => <option key={category} value={category}>{category}</option>)}</select></label></div>{pendingTemplate && <div className="studio-template-config"><div><strong>Configure {pendingTemplate.name}</strong><p>Only the fields declared by this template are sent to the server.</p></div><div className="studio-template-config-fields">{pendingTemplate.required_user_configuration.map((field) => <label className="field" key={field}><span>{field.replaceAll("_", " ")}</span><input aria-label={field} value={templateConfig[field] || ""} onChange={(event) => setTemplateConfig((current) => ({ ...current, [field]: event.target.value }))} /></label>)}</div><div className="page-actions"><Button onClick={() => setPendingTemplate(null)}>Cancel</Button><Button variant="primary" onClick={() => void createFromTemplate(pendingTemplate, templateConfig)}>Create workflow</Button></div></div>}<div className="studio-template-grid">{filteredTemplates.map((template) => <button className="studio-template" key={template.id} onClick={() => beginTemplate(template)}><span className="studio-template-icon"><Sparkles size={17} /></span><span className="studio-template-meta">{template.business_category} · {template.supported_trigger.replaceAll("_", " ")}</span><strong>{template.name}</strong><p>{template.description}</p><small>{template.intended_outcome}</small><span className="studio-template-compat">{template.runtime_compatibility === "supported" ? "Executable" : "Design-only"} · {template.required_user_configuration.length} setup fields</span><span className="text-button">Configure template <Plus size={13} /></span></button>)}</div></section> : <>
        <div className="studio-toolbar panel"><label className="field"><span>Workflow</span><select aria-label="Automation Studio workflow" value={selectedId} onChange={(event) => { galleryIntent.current = false; setSelectedId(event.target.value); }}>{workflows.map((workflow) => <option key={workflow.id} value={workflow.id}>{workflow.name} · v{workflow.draft_version}</option>)}</select></label><div className="studio-toolbar-status"><Badge tone={selectedWorkflow.status === "active" ? "green" : selectedWorkflow.status === "disabled" ? "red" : "amber"}>{selectedWorkflow.status}</Badge><span>Optimistic version {selectedWorkflow.optimistic_version}</span><span>{selectedWorkflow.status === "active" ? "Durable execution enabled" : "Runtime paused until activation"}</span></div></div>
        <div className="studio-layout"><aside className="panel studio-palette"><div className="panel-header"><div><h2>Node registry</h2><p>Server-owned types and capabilities.</p></div></div>{grouped.map(([category, definitions]) => <section className="studio-palette-group" key={category}><h3>{category}</h3>{definitions.map((definition) => <button key={definition.type} onClick={() => addNode(definition)} title={definition.description}><span><GitBranch size={13} /></span><strong>{definition.label}</strong><small>{definition.execution_support === "draft_only" ? "Design-only" : definition.execution_support}</small></button>)}</section>)}</aside><section ref={canvasRef} className="panel studio-canvas" aria-label="Automation Studio canvas">{canvasReady ? <ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes} style={{ width: "100%", height: "100%" }} onNodesChange={(changes) => setNodes((current) => current.map((node) => { const change = changes.find((item) => "id" in item && item.id === node.id); if (!change || change.type !== "position" || !change.position) return node; return { ...node, position: change.position }; }))} onEdgesChange={(changes) => setEdges((current) => current.filter((edge) => !changes.some((change) => "id" in change && change.id === edge.id && change.type === "remove")))} onConnect={connect} onNodeClick={(_event, node) => setSelectedNodeId(node.id)} fitView><Background gap={20} size={1} /><Controls /><MiniMap pannable zoomable /></ReactFlow> : <div className="studio-canvas-loading">Preparing canvas…</div>}<div className="studio-canvas-help">Drag from a node handle to connect. Use the inspector for keyboard-accessible connections. The editor is designed for laptop and desktop widths; a phone-width canvas is not a supported editing workflow.</div></section><aside className="panel studio-inspector"><div className="panel-header"><div><h2>Inspector</h2><p>{selectedNode ? selectedNode.data.label : "Select a node"}</p></div></div>{selectedNode && selectedDefinition ? <div className="studio-inspector-body"><label className="field"><span>Node label</span><input value={selectedNode.data.label} onChange={(event) => setNodes((current) => current.map((node) => node.id === selectedNode.id ? { ...node, data: { ...node.data, label: event.target.value } } : node))} /></label>{selectedDefinition.config_fields.map((field) => <label className="field" key={field}><span>{field.replaceAll("_", " ")}</span><input value={String(selectedNode.data.config[field] ?? "")} onChange={(event) => updateNodeConfig(field, event.target.value)} /></label>)}<label className="field"><span>Connect to</span><select aria-label="Connect selected node to" defaultValue="" onChange={(event) => connectSelected(event.target.value)}><option value="">Choose a node…</option>{nodes.filter((node) => node.id !== selectedNode.id).map((node) => <option key={node.id} value={node.id}>{node.data.label}</option>)}</select></label><Badge tone={selectedNode.data.support === "unavailable" ? "red" : selectedNode.data.support === "draft_only" ? "amber" : "green"}>{selectedNode.data.support === "draft_only" ? "Design-only" : selectedNode.data.support}</Badge></div> : <div className="module-empty compact"><CircleAlert size={20} /><strong>No node selected</strong><p>Choose a node on the canvas or add one from the registry.</p></div>}</aside></div>
        <section className="panel studio-runtime"><div className="panel-header"><div><h2>Run monitor</h2><p>Manual runs execute the pinned published version and persist every step; polling stops after a bounded window.</p></div><Button onClick={() => void refreshRuns()}><RefreshCw size={13} /> Refresh</Button></div><div className="studio-run-controls"><label className="field"><span>Manual JSON input</span><input aria-label="Manual workflow input" value={runInput} onChange={(event) => setRunInput(event.target.value)} placeholder='{"lead_id":"…"}' /></label><label className="field"><span>State</span><select aria-label="Run state filter" value={runStateFilter} onChange={(event) => setRunStateFilter(event.target.value)}><option value="">All states</option><option value="succeeded">Succeeded</option><option value="failed">Failed</option><option value="awaiting_approval">Awaiting approval</option><option value="cancelled">Cancelled</option></select></label><label className="field"><span>Trigger</span><select aria-label="Run trigger filter" value={runTriggerFilter} onChange={(event) => setRunTriggerFilter(event.target.value)}><option value="">All triggers</option><option value="manual_trigger">Manual</option><option value="new_inquiry">New inquiry</option><option value="new_lead">New lead</option><option value="scheduled">Scheduled</option><option value="intelligence_insight">Insight</option></select></label><Button variant="primary" onClick={() => void runNow()} disabled={runBusy || selectedWorkflow.status !== "active"}><Play size={13} /> {runBusy ? "Running…" : "Run now"}</Button></div>{runs.length ? <div className="studio-run-list">{runs.map((run) => <button className={`studio-run-row ${selectedRun?.id === run.id ? "selected" : ""}`} key={run.id} onClick={() => setSelectedRun(run)}><span><strong>{run.state}</strong><small>{new Date(run.created_at).toLocaleString()} · v{run.version ?? "?"}</small></span><span>{run.steps.length} steps · {run.trigger_type.replaceAll("_", " ")}</span></button>)}</div> : <div className="studio-valid">No runs recorded for this filter.</div>}{selectedRun && <div className="studio-run-detail"><div className="studio-run-summary"><div><span>Selected run · immutable version {selectedRun.version ?? "unknown"}</span><strong>{selectedRun.state}</strong><small>{selectedRun.id}</small></div><div className="page-actions">{["queued", "running", "retry_scheduled"].includes(selectedRun.state) && <Button onClick={() => void cancelSelected()}><Pause size={13} /> Cancel</Button>}{selectedRun.state === "failed" && <Button onClick={() => void retrySelected()}><RotateCcw size={13} /> Retry</Button>}</div></div>{selectedRun.approval_id && <div className="studio-approval-callout"><ShieldCheck size={14} /> Awaiting approval <code>{selectedRun.approval_id}</code>; the exact consequential operation is bound to this run.</div>}<div className="studio-step-list">{selectedRun.steps.map((step) => <button className={`studio-step-row ${selectedStep?.id === step.id ? "selected" : ""}`} key={step.id} onClick={() => setSelectedStepId(step.id)}><span className={`studio-step-dot ${step.state}`} /><span><strong>{step.node_type}</strong><small>{step.node_id} · attempt {step.attempts}</small></span><Badge tone={step.state === "succeeded" ? "green" : step.state === "failed" ? "red" : step.state === "awaiting_approval" ? "amber" : "neutral"}>{step.state}</Badge></button>)}</div>{selectedStep && <div className="studio-step-inspector"><div><strong>Step inspector</strong><span>{selectedStep.node_id} · {selectedStep.state} · {selectedStep.attempts} attempt(s)</span></div><label><span>Input</span><pre>{JSON.stringify(selectedStep.input, null, 2)}</pre></label><label><span>Output</span><pre>{JSON.stringify(selectedStep.output || {}, null, 2)}</pre></label>{selectedStep.error_message && <div className="studio-step-error"><CircleAlert size={14} /> {selectedStep.error_code}: {selectedStep.error_message}</div>}{selectedStep.approval_id && <div className="studio-approval-callout"><ShieldCheck size={14} /> Approval reference <code>{selectedStep.approval_id}</code></div>}</div>}</div>}</section>
        <section className="panel studio-validation"><div className="panel-header"><div><h2>Validation and safety</h2><p>Every save is checked server-side. Executable validation gates activation.</p></div><span className="validation-count"><Check size={14} /> {issues.filter((issue) => issue.severity === "error").length} errors · {issues.filter((issue) => issue.severity === "warning").length} warnings</span></div>{issues.length ? <div className="studio-issues">{issues.map((issue, index) => <div className={issue.severity === "error" ? "studio-issue error" : "studio-issue"} key={`${issue.code}-${issue.node_id || index}`}><CircleAlert size={14} /><span><strong>{issue.code.replaceAll("_", " ")}</strong><small>{issue.message}</small></span></div>)}</div> : <div className="studio-valid"><Check size={15} /> Graph is structurally valid; activation performs executable validation again.</div>}</section>
      </>}
    </main>
  );
}
