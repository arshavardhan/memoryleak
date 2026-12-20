import { useEffect, useMemo, useState } from 'react';
import {
  Background,
  Handle,
  MarkerType,
  Position,
  ReactFlow,
  ReactFlowProvider,
  useReactFlow,
  type Edge,
  type Node,
  type NodeProps,
} from '@xyflow/react';
import dagre from '@dagrejs/dagre';
import { Minus, Plus } from 'lucide-react';
import type {
  GraphNode as ApiGraphNode,
  RunGraph,
} from '../../api/contract-types';

const NODE_WIDTH = 178;
const NODE_HEIGHT = 82;

interface CustomNodeData extends Record<string, unknown> {
  graphNode: ApiGraphNode;
  selected: boolean;
  replayActive: boolean;
}

function StatusChip({ status }: { status: ApiGraphNode['status'] }) {
  if (status === 'succeeded') {
    return (
      <span className="inline-block rounded bg-emerald-50 px-1.5 py-0.5 text-[10px] font-medium text-emerald-700">
        Succeeded
      </span>
    );
  }
  if (status === 'failed') {
    return (
      <span className="inline-block rounded bg-red-50 px-1.5 py-0.5 text-[10px] font-medium text-[#B43C28]">
        Failed
      </span>
    );
  }
  if (status === 'flagged') {
    return (
      <span className="inline-block rounded bg-amber-50 px-1.5 py-0.5 text-[10px] font-medium text-amber-800">
        Flagged
      </span>
    );
  }
  return (
    <span className="inline-block rounded bg-blue-50 px-1.5 py-0.5 text-[10px] font-medium text-blue-700">
      Running
    </span>
  );
}

function ExecutionNode({ data }: NodeProps<Node<CustomNodeData>>) {
  const { graphNode, selected, replayActive } = data;

  const borderClass = graphNode.is_root_cause
    ? 'border-2 border-[#C84B31] bg-red-50/20 shadow-[0_0_0_3px_rgba(200,75,49,0.10)]'
    : replayActive
      ? 'border-2 border-cyan-600 bg-cyan-50/20'
      : selected
        ? 'border-2 border-[#17202C] bg-white'
        : graphNode.status === 'failed'
          ? 'border border-red-200 bg-red-50/20'
          : 'border border-slate-200 bg-white';

  const subtitle =
    graphNode.kind === 'agent'
      ? `${graphNode.agent_name ?? 'agent'} agent`
      : graphNode.kind === 'validation'
        ? 'Validation agent'
        : graphNode.agent_name ?? graphNode.kind;

  return (
    <div
      className={`w-[178px] rounded-lg px-3 py-2.5 shadow-sm transition-all hover:shadow ${borderClass}`}
    >
      <Handle
        type="target"
        position={Position.Left}
        className="!h-1.5 !w-1.5 !border-slate-300 !bg-white"
      />

      <div className="truncate text-xs font-semibold text-[#17202C]">
        {graphNode.label}
      </div>

      <div className="mt-1.5 flex flex-wrap items-center gap-1">
        {graphNode.is_root_cause && (
          <span className="rounded bg-red-50 px-1.5 py-0.5 text-[10px] font-semibold text-[#B43C28]">
            Root cause
          </span>
        )}
        {graphNode.is_injected && (
          <span className="rounded bg-amber-50 px-1.5 py-0.5 text-[10px] font-semibold text-amber-800">
            Injected
          </span>
        )}
        {!graphNode.is_root_cause && <StatusChip status={graphNode.status} />}
      </div>

      <div className="mt-1 truncate text-[10px] text-slate-500">
        {subtitle}
      </div>

      <Handle
        type="source"
        position={Position.Right}
        className="!h-1.5 !w-1.5 !border-slate-300 !bg-white"
      />
    </div>
  );
}

const nodeTypes = {
  execution: ExecutionNode,
};

function layoutGraph(
  graph: RunGraph,
  selectedEventId: string | null,
  replayActiveEventId: string | null,
  maxVisibleSequence: number | null,
): { nodes: Node<CustomNodeData>[]; edges: Edge[] } {
  const visibleNodes =
    maxVisibleSequence !== null
      ? graph.nodes.filter((n) => n.sequence <= maxVisibleSequence)
      : graph.nodes;

  const visibleIds = new Set(visibleNodes.map((n) => n.id));
  const visibleEdges = graph.edges.filter(
    (e) => visibleIds.has(e.source) && visibleIds.has(e.target),
  );

  const g = new dagre.graphlib.Graph();
  g.setDefaultEdgeLabel(() => ({}));
  g.setGraph({ rankdir: 'LR', nodesep: 34, ranksep: 58 });

  for (const n of visibleNodes) {
    g.setNode(n.id, { width: NODE_WIDTH, height: NODE_HEIGHT });
  }
  for (const e of visibleEdges) {
    g.setEdge(e.source, e.target);
  }
  dagre.layout(g);

  const nodes: Node<CustomNodeData>[] = visibleNodes.map((n) => {
    const pos = g.node(n.id);
    return {
      id: n.id,
      type: 'execution',
      position: {
        x: (pos?.x ?? 0) - NODE_WIDTH / 2,
        y: (pos?.y ?? 0) - NODE_HEIGHT / 2,
      },
      data: {
        graphNode: n,
        selected: selectedEventId === n.event_id,
        replayActive: replayActiveEventId === n.event_id,
      },
    };
  });

  const edges: Edge[] = visibleEdges.map((e) => {
    const isParent = e.kind === 'parent';
    const stroke = e.on_impact_path
      ? '#C84B31'
      : isParent
        ? '#CBD5E1'
        : '#64748B';

    return {
      id: e.id,
      source: e.source,
      target: e.target,
      animated: e.on_impact_path,
      label: e.on_impact_path ? 'Consumed' : undefined,
      labelStyle: { fontSize: 10, fill: '#B43C28', fontWeight: 500 },
      labelBgStyle: { fill: '#FFFFFF', fillOpacity: 0.9 },
      style: {
        stroke,
        strokeWidth: e.on_impact_path ? 1.8 : 1.3,
        strokeDasharray: isParent ? '4 4' : undefined,
      },
      markerEnd: {
        type: MarkerType.ArrowClosed,
        color: stroke,
      },
    };
  });

  return { nodes, edges };
}

function GraphCanvas({
  graph,
  selectedEventId,
  focusEventId,
  replayActiveEventId,
  maxVisibleSequence,
  onSelectEvent,
  onZoomChange,
  zoomAction,
}: {
  graph: RunGraph;
  selectedEventId: string | null;
  focusEventId: string | null;
  replayActiveEventId: string | null;
  maxVisibleSequence: number | null;
  onSelectEvent: (eventId: string) => void;
  onZoomChange: (pct: number) => void;
  zoomAction: { type: 'in' | 'out' | 'fit'; seq: number } | null;
}) {
  const { setCenter, zoomIn, zoomOut, fitView, getZoom } = useReactFlow();

  const { nodes, edges } = useMemo(
    () =>
      layoutGraph(
        graph,
        selectedEventId,
        replayActiveEventId,
        maxVisibleSequence,
      ),
    [graph, selectedEventId, replayActiveEventId, maxVisibleSequence],
  );

  useEffect(() => {
    if (!focusEventId) return;
    const target = nodes.find((n) => n.data.graphNode.event_id === focusEventId);
    if (target) {
      setCenter(
        target.position.x + NODE_WIDTH / 2,
        target.position.y + NODE_HEIGHT / 2,
        { zoom: 1, duration: 350 },
      );
      onZoomChange(100);
    }
  }, [focusEventId, nodes, setCenter, onZoomChange]);

  useEffect(() => {
    if (!zoomAction) return;
    if (zoomAction.type === 'in') zoomIn({ duration: 150 });
    if (zoomAction.type === 'out') zoomOut({ duration: 150 });
    if (zoomAction.type === 'fit') fitView({ padding: 0.2, duration: 200 });
    const t = setTimeout(() => {
      onZoomChange(Math.round(getZoom() * 100));
    }, 180);
    return () => clearTimeout(t);
  }, [zoomAction, zoomIn, zoomOut, fitView, getZoom, onZoomChange]);

  return (
    <ReactFlow
      nodes={nodes}
      edges={edges}
      nodeTypes={nodeTypes}
      fitView
      minZoom={0.3}
      maxZoom={1.75}
      onMoveEnd={(_, vp) => onZoomChange(Math.round(vp.zoom * 100))}
      onNodeClick={(_, node) => onSelectEvent(node.data.graphNode.event_id)}
      proOptions={{ hideAttribution: true }}
    >
      <Background color="#CBD5E1" gap={18} size={1} />
    </ReactFlow>
  );
}

export function ExecutionGraph(props: {
  graph: RunGraph;
  selectedEventId: string | null;
  focusEventId: string | null;
  replayActiveEventId: string | null;
  maxVisibleSequence: number | null;
  onSelectEvent: (eventId: string) => void;
}) {
  const [zoomPct, setZoomPct] = useState(100);
  const [zoomAction, setZoomAction] = useState<{
    type: 'in' | 'out' | 'fit';
    seq: number;
  } | null>(null);

  return (
    <div className="flex h-[480px] flex-col overflow-hidden rounded-xl border border-slate-200 bg-white">
      {/* Card Header */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-4 py-2.5">
        <h2 className="font-display text-sm font-semibold text-[#17202C]">
          Execution graph
        </h2>

        <div className="flex flex-wrap items-center gap-3 text-[11px] text-slate-500">
          <span className="inline-flex items-center gap-1.5">
            <span className="h-0.5 w-4 border-t border-dashed border-slate-400" />
            Parent relationship
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-0.5 w-4 bg-[#C84B31]" />
            Consumed memory
          </span>

          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={() => setZoomAction((p) => ({ type: 'fit', seq: (p?.seq ?? 0) + 1 }))}
              className="rounded border border-slate-200 bg-white px-2 py-0.5 font-mono text-[11px] text-slate-700 hover:bg-slate-50"
            >
              {zoomPct}%
            </button>
            <button
              type="button"
              aria-label="Zoom in"
              onClick={() => setZoomAction((p) => ({ type: 'in', seq: (p?.seq ?? 0) + 1 }))}
              className="rounded border border-slate-200 bg-white p-1 text-slate-700 hover:bg-slate-50"
            >
              <Plus className="h-3 w-3" />
            </button>
            <button
              type="button"
              aria-label="Zoom out"
              onClick={() => setZoomAction((p) => ({ type: 'out', seq: (p?.seq ?? 0) + 1 }))}
              className="rounded border border-slate-200 bg-white p-1 text-slate-700 hover:bg-slate-50"
            >
              <Minus className="h-3 w-3" />
            </button>
          </div>
        </div>
      </div>

      {/* Canvas */}
      <div className="relative flex-1 bg-white">
        <ReactFlowProvider>
          <GraphCanvas
            {...props}
            onZoomChange={setZoomPct}
            zoomAction={zoomAction}
          />
        </ReactFlowProvider>

        {/* Bottom-left Legend */}
        <div className="pointer-events-none absolute bottom-3 left-3 z-10 rounded-lg border border-slate-200 bg-white/95 px-3 py-2 text-[11px] text-slate-600 shadow-sm space-y-1">
          <div className="flex items-center gap-2">
            <span className="h-0.5 w-4 border-t border-dashed border-slate-400" />
            <span>Parent</span>
          </div>
          <div className="flex items-center gap-2">
            <span className="h-0.5 w-4 bg-[#C84B31]" />
            <span>Consumed</span>
          </div>
        </div>
      </div>
    </div>
  );
}
