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
import { ArrowLeft, Check, CircleAlert, GitBranch, Plus, Save, ShieldCheck, Sparkles, Workflow } from "lucide-react";
import {
  createAutomationStudioWorkflow,
  failureMessage,
  getAutomationStudioRegistry,
  listAutomationStudioWorkflows,
  publishAutomationStudioWorkflow,
  saveAutomationStudioDraft,
  type StudioGraph,
  type StudioIssue,
  type StudioRegistry,
  type StudioRegistryNode,
  type StudioTemplate,
  type StudioWorkflow,
} from "@/data/resources";
import { Badge, Button } from "./components";

type StudioNodeData = { label: string; type: string; config: Record<string, unknown>; support: StudioRegistryNode["execution_support"] };
type FlowNode = Node<StudioNodeData>;
const nodeTypes = { studio: StudioNode };

function StudioNode({ data, selected }: NodeProps<FlowNode>) {
  return (
    <div className={`studio-node ${selected ? "studio-node-selected" : ""}`}>
      <Handle type="target" position={Position.Left} className="studio-handle" />
      <div className="studio-node-kicker"><span><Workflow size={12} /></span>{data.type.replaceAll("_", " ")}</div>
      <strong>{data.label}</strong>
      <small>{data.support === "draft_only" ? "Design-only" : data.support === "unavailable" ? "Unavailable" : "Validated"}</small>
      <Handle type="source" position={Position.Right} className="studio-handle" />
    </div>
  );
}

function toFlowNodes(graph: StudioGraph, registry: StudioRegistryNode[]): FlowNode[] {
  const definitions = new Map(registry.map((item) => [item.type, item]));
  return graph.nodes.map((node, index) => {
    const definition = definitions.get(node.type);
    const x = typeof node.ui.x === "number" ? node.ui.x : 80 + (index % 4) * 260;
    const y = typeof node.ui.y === "number" ? node.ui.y : 120 + Math.floor(index / 4) * 160;
    return { id: node.id, type: "studio", position: { x, y }, data: { label: node.label || definition?.label || node.type, type: node.type, config: node.config || {}, support: definition?.execution_support || "unavailable" } };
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
  const [saving, setSaving] = useState(false);
  const slugCounter = useRef(0);
  const edgeCounter = useRef(0);

  const selectedWorkflow = workflows.find((workflow) => workflow.id === selectedId) || null;
  const selectedNode = nodes.find((node) => node.id === selectedNodeId) || null;
  const selectedDefinition = registry?.node_types.find((item) => item.type === selectedNode?.data.type);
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
      if (nextWorkflows.length) setSelectedId((current) => nextWorkflows.some((item) => item.id === current) ? current : nextWorkflows[0].id);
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

  const createFromTemplate = async (template: StudioTemplate) => {
    try {
      slugCounter.current += 1;
      const slug = `${template.id}-${slugCounter.current}`.slice(0, 80);
      const created = await createAutomationStudioWorkflow({ name: template.name, slug, description: template.description, graph: template.graph });
      setWorkflows((current) => [created, ...current]);
      setSelectedId(created.id);
      onToast("Automation Studio draft created.");
    } catch (error) { onToast(failureMessage(error)); }
  };
  const addNode = (definition: StudioRegistryNode) => {
    const id = `${definition.type}-${nodes.length + 1}`;
    setNodes((current) => [...current, { id, type: "studio", position: { x: 120 + (current.length % 3) * 260, y: 100 + Math.floor(current.length / 3) * 170 }, data: { label: definition.label, type: definition.type, config: {}, support: definition.execution_support } }]);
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
      onToast("Design version published; runtime execution remains disabled.");
    } catch (error) { onToast(failureMessage(error)); }
  };

  return (
    <main className="module-main automation-studio-main">
      <div className="module-heading"><div><div className="eyebrow"><span className="live-dot" /> Automation Studio</div><h1>Visual workflow builder</h1><p>Design governed automations with server validation and versioned drafts.</p></div><div className="page-actions"><Button onClick={onClose}><ArrowLeft size={14} /> Back to workflows</Button>{selectedWorkflow && <><Button onClick={() => void save()} disabled={saving}><Save size={14} /> {saving ? "Saving…" : "Save draft"}</Button><Button variant="primary" onClick={() => void publish()} disabled={saving || issues.some((issue) => issue.severity === "error")}><ShieldCheck size={14} /> Publish design</Button></>}</div></div>
      {!selectedWorkflow ? <section className="panel studio-templates"><div className="panel-header"><div><h2>Start from a governed template</h2><p>Templates are real persisted graphs, not previews. You can edit before saving.</p></div></div><div className="studio-template-grid">{(registry?.templates || []).map((template) => <button className="studio-template" key={template.id} onClick={() => void createFromTemplate(template)}><span className="studio-template-icon"><Sparkles size={17} /></span><strong>{template.name}</strong><p>{template.description}</p><span className="text-button">Use template <Plus size={13} /></span></button>)}</div></section> : <>
        <div className="studio-toolbar panel"><label className="field"><span>Workflow</span><select aria-label="Automation Studio workflow" value={selectedId} onChange={(event) => setSelectedId(event.target.value)}>{workflows.map((workflow) => <option key={workflow.id} value={workflow.id}>{workflow.name} · v{workflow.draft_version}</option>)}</select></label><div className="studio-toolbar-status"><Badge tone={selectedWorkflow.status === "published" ? "green" : "amber"}>{selectedWorkflow.status}</Badge><span>Optimistic version {selectedWorkflow.optimistic_version}</span><span>Design-only runtime boundary</span></div></div>
        <div className="studio-layout"><aside className="panel studio-palette"><div className="panel-header"><div><h2>Node registry</h2><p>Server-owned types and capabilities.</p></div></div>{grouped.map(([category, definitions]) => <section className="studio-palette-group" key={category}><h3>{category}</h3>{definitions.map((definition) => <button key={definition.type} onClick={() => addNode(definition)} title={definition.description}><span><GitBranch size={13} /></span><strong>{definition.label}</strong><small>{definition.execution_support === "draft_only" ? "Design-only" : definition.execution_support}</small></button>)}</section>)}</aside><section className="panel studio-canvas" aria-label="Automation Studio canvas"><ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes} onNodesChange={(changes) => setNodes((current) => current.map((node) => { const change = changes.find((item) => "id" in item && item.id === node.id); if (!change || change.type !== "position" || !change.position) return node; return { ...node, position: change.position }; }))} onEdgesChange={(changes) => setEdges((current) => current.filter((edge) => !changes.some((change) => "id" in change && change.id === edge.id && change.type === "remove")))} onConnect={connect} onNodeClick={(_event, node) => setSelectedNodeId(node.id)} fitView><Background gap={20} size={1} /><Controls /><MiniMap pannable zoomable /></ReactFlow><div className="studio-canvas-help">Drag from a node handle to connect. Use the inspector for keyboard-accessible connections.</div></section><aside className="panel studio-inspector"><div className="panel-header"><div><h2>Inspector</h2><p>{selectedNode ? selectedNode.data.label : "Select a node"}</p></div></div>{selectedNode && selectedDefinition ? <div className="studio-inspector-body"><label className="field"><span>Node label</span><input value={selectedNode.data.label} onChange={(event) => setNodes((current) => current.map((node) => node.id === selectedNode.id ? { ...node, data: { ...node.data, label: event.target.value } } : node))} /></label>{selectedDefinition.config_fields.map((field) => <label className="field" key={field}><span>{field.replaceAll("_", " ")}</span><input value={String(selectedNode.data.config[field] ?? "")} onChange={(event) => updateNodeConfig(field, event.target.value)} /></label>)}<label className="field"><span>Connect to</span><select aria-label="Connect selected node to" defaultValue="" onChange={(event) => connectSelected(event.target.value)}><option value="">Choose a node…</option>{nodes.filter((node) => node.id !== selectedNode.id).map((node) => <option key={node.id} value={node.id}>{node.data.label}</option>)}</select></label><Badge tone={selectedNode.data.support === "unavailable" ? "red" : selectedNode.data.support === "draft_only" ? "amber" : "green"}>{selectedNode.data.support === "draft_only" ? "Design-only" : selectedNode.data.support}</Badge></div> : <div className="module-empty compact"><CircleAlert size={20} /><strong>No node selected</strong><p>Choose a node on the canvas or add one from the registry.</p></div>}</aside></div>
        <section className="panel studio-validation"><div className="panel-header"><div><h2>Validation and safety</h2><p>Every save is checked server-side. Warnings do not enable runtime execution.</p></div><span className="validation-count"><Check size={14} /> {issues.filter((issue) => issue.severity === "error").length} errors · {issues.filter((issue) => issue.severity === "warning").length} warnings</span></div>{issues.length ? <div className="studio-issues">{issues.map((issue, index) => <div className={issue.severity === "error" ? "studio-issue error" : "studio-issue"} key={`${issue.code}-${issue.node_id || index}`}><CircleAlert size={14} /><span><strong>{issue.code.replaceAll("_", " ")}</strong><small>{issue.message}</small></span></div>)}</div> : <div className="studio-valid"><Check size={15} /> Graph structure is valid for this editor version.</div>}</section>
      </>}
    </main>
  );
}
