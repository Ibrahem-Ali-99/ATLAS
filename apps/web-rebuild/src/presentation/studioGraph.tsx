"use client";

import { Handle, Position, type Edge, type Node, type NodeProps } from "@xyflow/react";
import { CircleCheck, CircleDot, Flag, GitBranch, PenLine, ShieldCheck, Zap, type LucideIcon } from "lucide-react";
import type { StudioGraph, StudioRegistryNode } from "@/data/resources";

export type StudioNodeData = {
  label: string;
  type: string;
  kind: string;
  config: Record<string, unknown>;
  support: StudioRegistryNode["execution_support"];
  sourceHandles: string[];
  state?: string;
  issues?: number;
};
export type FlowNode = Node<StudioNodeData>;

const CATEGORY_ICONS: [RegExp, LucideIcon][] = [
  [/trigger|new_|scheduled|lead_state|intelligence/, Zap],
  [/condition|branch/, GitBranch],
  [/approval/, ShieldCheck],
  [/draft/, PenLine],
  [/^end$|^stop$|failure/, Flag],
];

export function humanize(value: string): string {
  const text = value.replaceAll("_", " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}

function StudioNode({ data, selected }: NodeProps<FlowNode>) {
  const Icon = CATEGORY_ICONS.find(([pattern]) => pattern.test(data.type))?.[1] ?? CircleDot;
  const note = data.state
    ? humanize(data.state)
    : data.issues
      ? `${data.issues} ${data.issues === 1 ? "issue" : "issues"}`
      : data.support === "draft_only"
        ? "Design-only"
        : data.support === "unavailable"
          ? "Unavailable"
          : "";
  const tone = data.state ?? (data.issues ? "failed" : data.support === "supported" ? "" : "draft");
  return (
    <div className={`studio-node ${selected ? "studio-node-selected" : ""} ${tone ? `studio-node-${tone}` : ""}`}>
      <Handle type="target" position={Position.Left} className="studio-handle" />
      <span className="studio-node-icon" aria-hidden="true"><Icon size={15} /></span>
      <span className="studio-node-copy">
        <small>{data.kind}</small>
        <strong>{data.label}</strong>
        {note ? <em>{data.state === "succeeded" ? <CircleCheck size={11} aria-hidden="true" /> : null}{note}</em> : null}
      </span>
      {data.sourceHandles.map((handle, index) => (
        <Handle
          key={handle}
          type="source"
          position={Position.Right}
          id={handle === "default" ? undefined : handle}
          className="studio-handle"
          style={{ top: `${((index + 1) / (data.sourceHandles.length + 1)) * 100}%` }}
        />
      ))}
    </div>
  );
}

export const studioNodeTypes = { studio: StudioNode };

export function toFlowNodes(
  graph: StudioGraph,
  registry: StudioRegistryNode[],
  stepStates: Record<string, string> = {},
): FlowNode[] {
  const definitions = new Map(registry.map((item) => [item.type, item]));
  return graph.nodes.map((node, index) => {
    const definition = definitions.get(node.type);
    return {
      id: node.id,
      type: "studio",
      position: {
        x: typeof node.ui.x === "number" ? node.ui.x : 80 + (index % 4) * 290,
        y: typeof node.ui.y === "number" ? node.ui.y : 100 + Math.floor(index / 4) * 150,
      },
      data: {
        label: node.label || definition?.label || humanize(node.type),
        type: node.type,
        kind: definition?.label || humanize(node.type),
        config: node.config || {},
        support: definition?.execution_support || (registry.length ? "unavailable" : "supported"),
        sourceHandles: definition?.source_handles?.length ? definition.source_handles : node.type === "end" || node.type === "stop" ? [] : ["default"],
        state: stepStates[node.id],
      },
    };
  });
}

const HANDLE_LABELS: Record<string, string> = { true: "Yes", false: "No", yes: "Yes", no: "No" };

export function toFlowEdges(graph: StudioGraph): Edge[] {
  return graph.edges.map((edge) => ({
    id: edge.id,
    source: edge.source,
    target: edge.target,
    sourceHandle: edge.source_handle || undefined,
    targetHandle: edge.target_handle || undefined,
    label: edge.label || (edge.source_handle ? HANDLE_LABELS[edge.source_handle] : undefined),
  }));
}

export function toGraph(nodes: FlowNode[], edges: Edge[]): StudioGraph {
  return {
    schema_version: 1,
    nodes: nodes.map((node) => ({
      id: node.id,
      type: node.data.type,
      label: node.data.label,
      config: node.data.config,
      ui: { x: Math.round(node.position.x), y: Math.round(node.position.y) },
    })),
    edges: edges.map((edge) => ({
      id: edge.id,
      source: edge.source,
      target: edge.target,
      source_handle: edge.sourceHandle || null,
      target_handle: edge.targetHandle || null,
      label: typeof edge.label === "string" ? edge.label : null,
    })),
  };
}
