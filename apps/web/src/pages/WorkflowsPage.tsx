import { ArrowRight, Bot, Database, ShieldCheck, Wrench } from 'lucide-react';
import { useRuns } from '../hooks/useRuns';

const WORKFLOW_NODES = [
  {
    name: 'planner',
    title: 'Planner Agent',
    role: 'Decomposes user task into structured research & validation subtasks.',
    icon: Bot,
  },
  {
    name: 'research',
    title: 'Research Agent',
    role: 'Calls local dataset tools and writes scoped facts to Memory.',
    icon: Wrench,
  },
  {
    name: 'analysis',
    title: 'Analysis Agent',
    role: 'Queries hybrid memory (vector + FTS5) and synthesizes recommendation.',
    icon: Database,
  },
  {
    name: 'validator',
    title: 'Validator Agent',
    role: 'Deterministically verifies every numeric claim against ground truth.',
    icon: ShieldCheck,
  },
];

export function WorkflowsPage() {
  const { data: runs = [] } = useRuns();

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div>
        <h1 className="font-display text-2xl font-bold text-slate-900">
          Agent Workflows
        </h1>
        <p className="mt-0.5 text-sm text-slate-500">
          Instrumented 4-agent LangGraph orchestration pipeline with automatic provenance tracking.
        </p>
      </div>

      {/* Pipeline topology */}
      <div className="rounded-lg border border-slate-200 bg-white p-6">
        <h2 className="font-display text-sm font-semibold text-slate-900">
          LangGraph Topology
        </h2>
        <div className="mt-5 grid grid-cols-1 gap-4 md:grid-cols-4">
          {WORKFLOW_NODES.map((node, idx) => {
            const Icon = node.icon;
            const faultCount = runs.filter((r) =>
              r.faults.some((f) => f.target_agent === node.name),
            ).length;

            return (
              <div key={node.name} className="relative flex items-stretch">
                <div className="flex-1 rounded-lg border border-slate-200 bg-slate-50/50 p-4">
                  <div className="flex items-center justify-between">
                    <span className="inline-flex h-7 w-7 items-center justify-center rounded-md border border-slate-200 bg-white text-slate-700">
                      <Icon className="h-4 w-4" />
                    </span>
                    <span className="font-mono text-[11px] text-slate-400">
                      Step {idx + 1}
                    </span>
                  </div>
                  <div className="mt-3 font-display text-sm font-semibold text-slate-900">
                    {node.title}
                  </div>
                  <p className="mt-1 text-xs text-slate-600">{node.role}</p>
                  <div className="mt-3 border-t border-slate-200 pt-2 text-[11px] text-slate-500">
                    Targeted by faults:{' '}
                    <span className="font-mono font-semibold text-slate-900">
                      {faultCount}
                    </span>
                  </div>
                </div>
                {idx < WORKFLOW_NODES.length - 1 && (
                  <div className="hidden items-center px-1 text-slate-300 md:flex">
                    <ArrowRight className="h-4 w-4" />
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
