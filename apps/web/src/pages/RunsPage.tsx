import { useMemo, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { ArrowRight, Play, Search, Syringe, X } from 'lucide-react';
import { useRuns, useStartRun } from '../hooks/useRuns';
import { StatusPill } from '../components/StatusPill';
import { Unavailable } from '../components/Unavailable';
import { Skeleton } from '../components/Skeleton';
import { EmptyState } from '../components/EmptyState';
import { useToast } from '../components/Toast';
import { FaultInjectionDialog } from '../features/fault-injection/FaultInjectionDialog';
import { formatCost, formatDuration, formatTime, formatTokens } from '../utils/format';
import type { FaultSpec } from '../api/contract-types';

export function RunsPage() {
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const { notify } = useToast();
  const { data: runs = [], isLoading } = useRuns();
  const startRun = useStartRun();

  const initialStatus = searchParams.get('status') ?? 'all';
  const categoryFilter = searchParams.get('category') ?? '';

  const [query, setQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState<string>(initialStatus);
  const [scopeFilter, setScopeFilter] = useState<string>('all');
  const [injectOpen, setInjectOpen] = useState(false);

  const filtered = useMemo(() => {
    return runs.filter((r) => {
      if (statusFilter !== 'all' && r.status !== statusFilter) return false;
      if (scopeFilter === 'sandbox' && !r.is_sandbox) return false;
      if (scopeFilter === 'baseline' && r.is_sandbox) return false;
      if (categoryFilter) {
        const matchesFault = r.faults.some((f) => f.kind === categoryFilter);
        if (!matchesFault) return false;
      }
      if (query.trim()) {
        const q = query.toLowerCase();
        if (
          !r.task.toLowerCase().includes(q) &&
          !r.run_id.toLowerCase().includes(q)
        ) {
          return false;
        }
      }
      return true;
    });
  }, [runs, query, statusFilter, scopeFilter, categoryFilter]);

  const handleRunDemo = async () => {
    const res = await startRun.mutateAsync({
      task: 'Which electric scooter under ₹1.5 lakh should a Bengaluru commuter buy?',
    });
    notify('Started new demo run', 'success');
    navigate(`/runs/${res.run_id}`);
  };

  const handleInject = async (faults: FaultSpec[], task?: string) => {
    const res = await startRun.mutateAsync({ task, faults });
    setInjectOpen(false);
    notify(`Started sandbox run with ${faults[0]?.kind ?? 'fault'}`, 'info');
    navigate(`/runs/${res.run_id}`);
  };

  return (
    <div className="mx-auto max-w-7xl space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="font-display text-2xl font-bold text-slate-900">Runs</h1>
          <p className="mt-0.5 text-sm text-slate-500">
            Search, filter, and inspect all recorded agent executions.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setInjectOpen(true)}
            className="inline-flex items-center gap-1.5 rounded-md border border-slate-200 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            <Syringe className="h-3.5 w-3.5 text-[#A8402A]" />
            <span>Inject failure</span>
          </button>
          <button
            type="button"
            onClick={handleRunDemo}
            disabled={startRun.isPending}
            className="inline-flex items-center gap-1.5 rounded-md bg-slate-900 px-4 py-2 text-xs font-medium text-white hover:bg-slate-800"
          >
            <Play className="h-3.5 w-3.5" />
            <span>Run demo</span>
          </button>
        </div>
      </div>

      {/* Filters */}
      <div className="flex flex-wrap items-center gap-3 rounded-lg border border-slate-200 bg-slate-50/70 p-3">
        <div className="relative flex-1 min-w-[220px]">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search by run ID or task…"
            className="h-8 w-full rounded-md border border-slate-200 bg-white pl-8 pr-3 text-xs text-slate-900 focus:border-blue-600 focus:outline-none"
          />
        </div>

        <select
          aria-label="Filter by status"
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="h-8 rounded-md border border-slate-200 bg-white px-2.5 text-xs text-slate-700"
        >
          <option value="all">All statuses</option>
          <option value="running">Running</option>
          <option value="succeeded">Succeeded</option>
          <option value="failed">Failed</option>
        </select>

        <select
          aria-label="Filter by scope"
          value={scopeFilter}
          onChange={(e) => setScopeFilter(e.target.value)}
          className="h-8 rounded-md border border-slate-200 bg-white px-2.5 text-xs text-slate-700"
        >
          <option value="all">All scopes</option>
          <option value="baseline">Baseline</option>
          <option value="sandbox">Sandbox</option>
        </select>

        {categoryFilter && (
          <button
            type="button"
            onClick={() => {
              searchParams.delete('category');
              setSearchParams(searchParams);
            }}
            className="inline-flex items-center gap-1 rounded border border-red-200 bg-red-50 px-2.5 py-1 font-mono text-xs text-[#A8402A]"
          >
            <span>Category: {categoryFilter}</span>
            <X className="h-3 w-3" />
          </button>
        )}
      </div>

      {/* Table */}
      <div className="overflow-hidden rounded-lg border border-slate-200 bg-white">
        {isLoading ? (
          <div className="space-y-3 p-5">
            <Skeleton className="h-10 w-full" />
            <Skeleton className="h-10 w-full" />
          </div>
        ) : filtered.length === 0 ? (
          <div className="p-6">
            <EmptyState
              title="No matching runs"
              description="Try clearing your filters or run a new demo execution."
            />
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-slate-200 bg-slate-50 font-medium text-slate-500">
                  <th className="px-5 py-3">Run ID</th>
                  <th className="px-4 py-3">Task</th>
                  <th className="px-4 py-3">Scope</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3">Duration</th>
                  <th className="px-4 py-3">Tokens</th>
                  <th className="px-4 py-3">Cost</th>
                  <th className="px-4 py-3">Started</th>
                  <th className="px-4 py-3" aria-label="Open" />
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200">
                {filtered.map((run) => (
                  <tr
                    key={run.run_id}
                    onClick={() => navigate(`/runs/${run.run_id}`)}
                    className="cursor-pointer hover:bg-slate-50"
                  >
                    <td className="px-5 py-3.5 font-mono text-slate-600">
                      {run.run_id.slice(0, 8)}
                    </td>
                    <td className="max-w-sm px-4 py-3.5 font-medium text-slate-900 truncate">
                      {run.task}
                    </td>
                    <td className="px-4 py-3.5">
                      <span
                        className={`rounded border px-2 py-0.5 text-[11px] font-medium ${
                          run.is_sandbox
                            ? 'border-amber-200 bg-amber-50 text-amber-800'
                            : 'border-slate-200 bg-slate-50 text-slate-600'
                        }`}
                      >
                        {run.is_sandbox ? 'Sandbox' : 'Baseline'}
                      </span>
                    </td>
                    <td className="px-4 py-3.5">
                      <StatusPill status={run.status} />
                    </td>
                    <td className="px-4 py-3.5 font-mono text-slate-700">
                      {formatDuration(run.duration_ms) ?? <Unavailable />}
                    </td>
                    <td className="px-4 py-3.5 font-mono text-slate-700">
                      {formatTokens(run.total_tokens) ?? <Unavailable />}
                    </td>
                    <td className="px-4 py-3.5 font-mono text-slate-700">
                      {formatCost(run.estimated_cost_usd) ?? <Unavailable />}
                    </td>
                    <td className="px-4 py-3.5 font-mono text-slate-500">
                      {formatTime(run.started_at)}
                    </td>
                    <td className="px-4 py-3.5 text-right">
                      <ArrowRight className="inline h-4 w-4 text-slate-400" />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <FaultInjectionDialog
        open={injectOpen}
        onClose={() => setInjectOpen(false)}
        onSubmit={handleInject}
        isSubmitting={startRun.isPending}
        showTaskInput
      />
    </div>
  );
}
