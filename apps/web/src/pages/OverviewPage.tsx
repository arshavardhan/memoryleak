import { useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import {
  AlertTriangle,
  ArrowRight,
  Play,
  Search,
} from 'lucide-react';
import { useRuns, useStartRun } from '../hooks/useRuns';
import { useOverview } from '../hooks/useOverview';
import { StatusPill } from '../components/StatusPill';
import { Unavailable } from '../components/Unavailable';
import { Skeleton } from '../components/Skeleton';
import { ErrorState } from '../components/ErrorState';
import { EmptyState } from '../components/EmptyState';
import { useToast } from '../components/Toast';
import { FaultInjectionDialog } from '../features/fault-injection/FaultInjectionDialog';
import {
  formatCost,
  formatDuration,
  formatRelativeTime,
  formatTokens,
} from '../utils/format';
import type { FaultKind, FaultSpec, RunSummary } from '../api/contract-types';

type UsageWindow = '7d' | '30d' | '90d';
type StatusFilter = 'all' | 'failed' | 'succeeded' | 'running';

const FAULT_LABELS: Record<FaultKind, string> = {
  memory_poison: 'Poisoned memory fact',
  tool_error: 'Tool execution error',
  wrong_output: 'Wrong agent output',
  corrupt_state: 'Corrupted state update',
  validation_failure: 'Validation failure',
};

function formatShortDate(iso: string): string {
  return new Date(iso).toLocaleDateString([], {
    month: 'short',
    day: 'numeric',
  });
}

export function OverviewPage() {
  const navigate = useNavigate();
  const { notify } = useToast();
  const { data: runs = [], isLoading, error, refetch } = useRuns();
  const startRun = useStartRun();

  const [injectOpen, setInjectOpen] = useState(false);
  const [usageWindow, setUsageWindow] = useState<UsageWindow>('7d');
  const daysNum: 7 | 30 | 90 = usageWindow === '7d' ? 7 : usageWindow === '30d' ? 30 : 90;
  const { data: overviewData } = useOverview(daysNum);
  const [searchQuery, setSearchQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all');

  const handleRunDemo = async () => {
    const res = await startRun.mutateAsync({
      task: 'Which electric scooter under ₹1.5 lakh should a Bengaluru commuter buy?',
    });
    notify('Started new baseline demo run', 'success');
    navigate(`/runs/${res.run_id}`);
  };

  const handleInjectSubmit = async (faults: FaultSpec[], task?: string) => {
    const res = await startRun.mutateAsync({ task, faults });
    setInjectOpen(false);
    notify(`Started sandbox run with ${faults[0]?.kind ?? 'fault'}`, 'info');
    navigate(`/runs/${res.run_id}`);
  };

  // Compute Key Metrics from GET /api/overview (or recorded runs fallback)
  const metrics = useMemo(() => {
    if (overviewData) {
      return {
        total: overviewData.totals.total_runs,
        failed: overviewData.totals.failed_runs,
        succeeded: overviewData.totals.succeeded_runs,
        running: overviewData.totals.running_runs,
        expectedTokens: overviewData.totals.expected_tokens,
        tokensSaved: overviewData.totals.tokens_saved,
        expectedCost: overviewData.totals.expected_cost_usd,
        costSaved: overviewData.totals.cost_saved_usd,
      };
    }

    const total = runs.length;
    const failed = runs.filter((r) => r.status === 'failed').length;
    const succeeded = runs.filter((r) => r.status === 'succeeded').length;
    const running = runs.filter((r) => r.status === 'running').length;

    const hasTokens = runs.some((r) => r.total_tokens !== null);
    const expectedTokens = hasTokens
      ? runs.reduce((acc, r) => acc + (r.total_tokens ?? 0), 0)
      : null;

    const replayableRuns = runs.filter((r) => r.status !== 'running');
    const tokensSaved = hasTokens
      ? replayableRuns.reduce((acc, r) => acc + (r.total_tokens ?? 0), 0)
      : null;

    const hasCost = runs.some((r) => r.estimated_cost_usd !== null);
    const expectedCost = hasCost
      ? runs.reduce((acc, r) => acc + (r.estimated_cost_usd ?? 0), 0)
      : null;

    const costSaved = hasCost
      ? replayableRuns.reduce((acc, r) => acc + (r.estimated_cost_usd ?? 0), 0)
      : null;

    return {
      total,
      failed,
      succeeded,
      running,
      expectedTokens,
      tokensSaved,
      expectedCost,
      costSaved,
    };
  }, [overviewData, runs]);

  // Usage Analytics time series from GET /api/overview daily buckets
  const usageSeries = useMemo(() => {
    if (overviewData && overviewData.daily.length > 0) {
      return overviewData.daily.map((d) => ({
        date: formatShortDate(d.date),
        expectedTokens: d.expected_tokens,
        tokensSaved: d.tokens_saved,
        expectedCost: d.expected_cost_usd ?? 0,
        costSaved: d.cost_saved_usd ?? 0,
      }));
    }

    const days = usageWindow === '7d' ? 7 : usageWindow === '30d' ? 30 : 90;
    const cutoff = Date.now() - days * 24 * 60 * 60 * 1000;
    const inWindow = runs.filter(
      (r) => new Date(r.started_at).getTime() >= cutoff,
    );
    const source = inWindow.length > 0 ? inWindow : runs;

    const sorted = [...source].sort(
      (a, b) =>
        new Date(a.started_at).getTime() - new Date(b.started_at).getTime(),
    );

    return sorted.map((r) => ({
      date: formatShortDate(r.started_at),
      runId: r.run_id,
      expectedTokens: r.total_tokens ?? 0,
      tokensSaved: r.status !== 'running' ? (r.total_tokens ?? 0) : 0,
      expectedCost: r.estimated_cost_usd ?? 0,
      costSaved: r.status !== 'running' ? (r.estimated_cost_usd ?? 0) : 0,
    }));
  }, [overviewData, runs, usageWindow]);

  // Filtered Recent Executions
  const filteredRuns = useMemo(() => {
    return runs.filter((r) => {
      if (statusFilter !== 'all' && r.status !== statusFilter) return false;
      if (searchQuery.trim()) {
        const q = searchQuery.toLowerCase();
        if (
          !r.task.toLowerCase().includes(q) &&
          !r.run_id.toLowerCase().includes(q)
        ) {
          return false;
        }
      }
      return true;
    });
  }, [runs, statusFilter, searchQuery]);

  const latestFailure: RunSummary | undefined = useMemo(
    () => runs.find((r) => r.status === 'failed'),
    [runs],
  );

  return (
    <div className="mx-auto max-w-[1380px] space-y-6">
      {/* Top Title Row */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="font-display text-2xl font-bold text-[#17202C]">
            Overview
          </h1>
          <p className="mt-0.5 text-sm text-slate-500">
            Monitor executions, understand model usage and track replay efficiency.
          </p>
        </div>

        <div className="flex items-center gap-2.5">
          <button
            type="button"
            onClick={() => setInjectOpen(true)}
            className="inline-flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-xs font-medium text-[#17202C] hover:bg-slate-50"
          >
            <AlertTriangle className="h-3.5 w-3.5 text-slate-600" aria-hidden="true" />
            <span>Inject failure</span>
          </button>

          <button
            type="button"
            onClick={handleRunDemo}
            disabled={startRun.isPending}
            className="inline-flex items-center gap-2 rounded-lg bg-[#17202C] px-4 py-2 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50"
          >
            <Play className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{startRun.isPending ? 'Starting…' : 'Run demo'}</span>
          </button>
        </div>
      </div>

      {/* Key Metrics (6 cards) */}
      <section aria-labelledby="key-metrics-heading" className="space-y-3">
        <h2
          id="key-metrics-heading"
          className="font-display text-sm font-semibold text-[#17202C]"
        >
          Key Metrics
        </h2>

        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
              Total runs
            </div>
            <div className="mt-2 font-display text-2xl font-bold text-[#17202C]">
              {isLoading ? <Skeleton className="h-7 w-14" /> : metrics.total}
            </div>
            <div className="mt-1.5 text-[11px] leading-snug text-slate-500">
              Total agent executions recorded.
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
              Failed runs
            </div>
            <div className="mt-2 font-display text-2xl font-bold text-[#B43C28]">
              {isLoading ? <Skeleton className="h-7 w-14" /> : metrics.failed}
            </div>
            <div className="mt-1.5 text-[11px] leading-snug text-slate-500">
              Executions requiring investigation.
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
              Expected tokens
            </div>
            <div className="mt-2 font-display text-2xl font-bold text-[#17202C]">
              {isLoading ? (
                <Skeleton className="h-7 w-20" />
              ) : (
                formatTokens(metrics.expectedTokens) ?? <Unavailable />
              )}
            </div>
            <div className="mt-1.5 text-[11px] leading-snug text-slate-500">
              Baseline model token usage.
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
              Tokens saved
            </div>
            <div className="mt-2 font-display text-2xl font-bold text-emerald-600">
              {isLoading ? (
                <Skeleton className="h-7 w-20" />
              ) : (
                formatTokens(metrics.tokensSaved) ?? <Unavailable />
              )}
            </div>
            <div className="mt-1.5 text-[11px] leading-snug text-slate-500">
              Avoided through recorded replay.
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
              Expected cost
            </div>
            <div className="mt-2 font-display text-2xl font-bold text-[#17202C]">
              {isLoading ? (
                <Skeleton className="h-7 w-20" />
              ) : (
                formatCost(metrics.expectedCost) ?? <Unavailable />
              )}
            </div>
            <div className="mt-1.5 text-[11px] leading-snug text-slate-500">
              Estimated baseline model cost.
            </div>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
              Cost saved
            </div>
            <div className="mt-2 font-display text-2xl font-bold text-emerald-600">
              {isLoading ? (
                <Skeleton className="h-7 w-20" />
              ) : (
                formatCost(metrics.costSaved) ?? <Unavailable />
              )}
            </div>
            <div className="mt-1.5 text-[11px] leading-snug text-slate-500">
              Estimated cost avoided via replay.
            </div>
          </div>
        </div>
      </section>

      {/* Usage Analytics */}
      <section aria-labelledby="usage-analytics-heading" className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2
            id="usage-analytics-heading"
            className="font-display text-sm font-semibold text-[#17202C]"
          >
            Usage Analytics
          </h2>

          <div className="inline-flex rounded-lg border border-slate-200 bg-white p-0.5 text-xs">
            {(
              [
                { key: '7d', label: '7 days' },
                { key: '30d', label: '30 days' },
                { key: '90d', label: '90 days' },
              ] as const
            ).map((opt) => (
              <button
                key={opt.key}
                type="button"
                onClick={() => setUsageWindow(opt.key)}
                className={`rounded-md px-3 py-1 font-medium transition-colors ${
                  usageWindow === opt.key
                    ? 'bg-slate-100 text-[#17202C]'
                    : 'text-slate-500 hover:text-[#17202C]'
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>
        </div>

        <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
          {/* Token Usage Overview */}
          <div className="rounded-xl border border-slate-200 bg-white p-4 lg:col-span-4">
            <h3 className="font-display text-sm font-semibold text-[#17202C]">
              Token Usage Overview
            </h3>
            <div className="mt-3 h-44">
              {usageSeries.length > 0 ? (
                <ResponsiveContainer width="100%" height="100%">
                  <AreaChart data={usageSeries}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                    <XAxis
                      dataKey="date"
                      tick={{ fontSize: 11, fill: '#64748B' }}
                    />
                    <YAxis tick={{ fontSize: 11, fill: '#64748B' }} />
                    <Tooltip />
                    <Area
                      type="monotone"
                      dataKey="expectedTokens"
                      name="Expected tokens"
                      stroke="#17202C"
                      fill="#F1F5F9"
                      strokeWidth={2}
                      dot={{ r: 3.5, fill: '#FFFFFF', stroke: '#17202C', strokeWidth: 2 }}
                    />
                    <Area
                      type="monotone"
                      dataKey="tokensSaved"
                      name="Tokens saved"
                      stroke="#16A34A"
                      fill="#ECFDF5"
                      strokeWidth={2}
                      dot={{ r: 3.5, fill: '#FFFFFF', stroke: '#16A34A', strokeWidth: 2 }}
                    />
                  </AreaChart>
                </ResponsiveContainer>
              ) : (
                <div className="flex h-full items-center justify-center text-xs text-slate-400">
                  No token telemetry recorded
                </div>
              )}
            </div>
            <div className="mt-2 flex items-center justify-center gap-4 text-[11px] text-slate-600">
              <span className="inline-flex items-center gap-1.5">
                <span className="h-2.5 w-2.5 rounded-sm bg-[#17202C]" />
                Expected tokens ({formatTokens(metrics.expectedTokens) ?? '0'})
              </span>
              <span className="inline-flex items-center gap-1.5">
                <span className="h-2.5 w-2.5 rounded-sm bg-emerald-600" />
                Tokens saved ({formatTokens(metrics.tokensSaved) ?? '0'})
              </span>
            </div>
          </div>

          {/* Cost Efficiency */}
          <div className="rounded-xl border border-slate-200 bg-white p-4 lg:col-span-5">
            <h3 className="font-display text-sm font-semibold text-[#17202C]">
              Cost Efficiency
            </h3>
            <div className="mt-3 h-44">
              {usageSeries.length > 0 ? (
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={usageSeries}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                    <XAxis
                      dataKey="date"
                      tick={{ fontSize: 11, fill: '#64748B' }}
                    />
                    <YAxis
                      tick={{ fontSize: 11, fill: '#64748B' }}
                      tickFormatter={(v) => `$${Number(v).toFixed(4)}`}
                    />
                    <Tooltip />
                    <Bar
                      dataKey="expectedCost"
                      name="Expected cost ($)"
                      fill="#17202C"
                      radius={[3, 3, 0, 0]}
                    />
                    <Bar
                      dataKey="costSaved"
                      name="Cost saved ($)"
                      fill="#16A34A"
                      radius={[3, 3, 0, 0]}
                    />
                  </BarChart>
                </ResponsiveContainer>
              ) : (
                <div className="flex h-full items-center justify-center text-xs text-slate-400">
                  No cost telemetry recorded
                </div>
              )}
            </div>
            <div className="mt-2 flex items-center justify-center gap-4 text-[11px] text-slate-600">
              <span className="inline-flex items-center gap-1.5">
                <span className="h-2.5 w-2.5 rounded-sm bg-[#17202C]" />
                Expected cost ({formatCost(metrics.expectedCost) ?? '$0.00'})
              </span>
              <span className="inline-flex items-center gap-1.5">
                <span className="h-2.5 w-2.5 rounded-sm bg-emerald-600" />
                Cost saved ({formatCost(metrics.costSaved) ?? '$0.00'})
              </span>
            </div>
          </div>

          {/* Execution Insights */}
          <div className="rounded-xl border border-slate-200 bg-white p-4 lg:col-span-3">
            <h3 className="font-display text-sm font-semibold text-[#17202C]">
              Execution Insights
            </h3>
            <div className="mt-3 space-y-2.5">
              <div className="rounded-lg border border-slate-200 border-l-4 border-l-emerald-600 bg-white px-3.5 py-2.5">
                <div className="text-xs font-semibold text-[#17202C]">
                  Replay Efficiency
                </div>
                <div className="mt-0.5 text-xs text-slate-500">
                  {formatTokens(metrics.tokensSaved) ?? '0'} tokens avoided
                </div>
              </div>

              <div className="rounded-lg border border-slate-200 border-l-4 border-l-emerald-600 bg-white px-3.5 py-2.5">
                <div className="text-xs font-semibold text-[#17202C]">
                  Estimated Cost Avoided
                </div>
                <div className="mt-0.5 text-xs text-slate-500">
                  {formatCost(metrics.costSaved) ?? '$0.00'} saved
                </div>
              </div>

              <button
                type="button"
                onClick={() => setStatusFilter('failed')}
                className="w-full rounded-lg border border-slate-200 border-l-4 border-l-[#B43C28] bg-white px-3.5 py-2.5 text-left hover:bg-slate-50"
              >
                <div className="text-xs font-semibold text-[#17202C]">
                  Failure Activity
                </div>
                <div className="mt-0.5 text-xs text-slate-500">
                  {metrics.failed} {metrics.failed === 1 ? 'run needs' : 'runs need'} investigation
                </div>
              </button>
            </div>
          </div>
        </div>
      </section>

      {/* Recent Executions */}
      <section aria-labelledby="recent-executions-heading" className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2
              id="recent-executions-heading"
              className="font-display text-sm font-semibold text-[#17202C]"
            >
              Recent Executions
            </h2>
            <p className="text-xs text-slate-500">
              Inspect and investigate recorded agent runs.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <div className="relative">
              <Search
                className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400"
                aria-hidden="true"
              />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search executions..."
                aria-label="Search executions"
                className="h-8 w-52 rounded-lg border border-slate-200 bg-white pl-8 pr-3 text-xs text-[#17202C] placeholder:text-slate-400 focus:border-[#17202C] focus:outline-none"
              />
            </div>

            <div className="inline-flex rounded-lg border border-slate-200 bg-white p-0.5 text-xs">
              {(
                [
                  { key: 'all', label: `All (${metrics.total})` },
                  { key: 'failed', label: `Failed (${metrics.failed})` },
                  { key: 'succeeded', label: `Succeeded (${metrics.succeeded})` },
                  { key: 'running', label: `Running (${metrics.running})` },
                ] as const
              ).map((tab) => (
                <button
                  key={tab.key}
                  type="button"
                  onClick={() => setStatusFilter(tab.key)}
                  className={`rounded-md px-2.5 py-1 font-medium transition-colors ${
                    statusFilter === tab.key
                      ? 'bg-[#17202C] text-white'
                      : 'text-slate-600 hover:text-[#17202C]'
                  }`}
                >
                  {tab.label}
                </button>
              ))}
            </div>
          </div>
        </div>

        <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
          {isLoading ? (
            <div className="space-y-3 p-5">
              <Skeleton className="h-10 w-full" />
              <Skeleton className="h-10 w-full" />
            </div>
          ) : error ? (
            <div className="p-5">
              <ErrorState
                message={(error as Error).message}
                onRetry={() => refetch()}
              />
            </div>
          ) : filteredRuns.length === 0 ? (
            <div className="p-6">
              <EmptyState
                title="No executions match"
                description="Clear your search filter or run a new demo execution."
              />
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-left text-xs">
                <thead>
                  <tr className="border-b border-slate-200 bg-slate-50/70 font-medium text-slate-500">
                    <th className="px-5 py-3">Task</th>
                    <th className="px-4 py-3">Status</th>
                    <th className="px-4 py-3">Fault</th>
                    <th className="px-4 py-3">Duration</th>
                    <th className="px-4 py-3">Root Cause</th>
                    <th className="px-4 py-3">Started</th>
                    <th className="px-5 py-3 text-right">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {filteredRuns.map((run) => {
                    const faultLabel =
                      run.faults.length > 0
                        ? run.faults
                            .map((f) => FAULT_LABELS[f.kind] ?? f.kind)
                            .join(', ')
                        : '—';

                    const rootCauseLabel =
                      run.status === 'running'
                        ? 'Not analysed'
                        : run.root_cause?.confidence === 'confirmed'
                          ? 'Confirmed'
                          : run.root_cause?.confidence === 'suspected'
                            ? 'Suspected'
                            : 'None';

                    return (
                      <tr
                        key={run.run_id}
                        onClick={() => navigate(`/runs/${run.run_id}`)}
                        className="cursor-pointer transition-colors hover:bg-slate-50"
                      >
                        <td className="px-5 py-3.5">
                          <div className="flex items-center gap-2">
                            <span className="max-w-xs truncate font-medium text-[#17202C]">
                              {run.task}
                            </span>
                            {run.is_sandbox && (
                              <span className="rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 text-[10px] font-medium text-slate-600">
                                Sandbox
                              </span>
                            )}
                          </div>
                        </td>
                        <td className="px-4 py-3.5 whitespace-nowrap">
                          <StatusPill status={run.status} />
                        </td>
                        <td className="px-4 py-3.5 whitespace-nowrap text-slate-600">
                          {faultLabel}
                        </td>
                        <td className="px-4 py-3.5 whitespace-nowrap font-mono text-slate-700">
                          {run.status === 'running'
                            ? 'Running'
                            : formatDuration(run.duration_ms) ?? <Unavailable />}
                        </td>
                        <td className="px-4 py-3.5 whitespace-nowrap">
                          <span
                            className={
                              rootCauseLabel === 'Confirmed'
                                ? 'font-medium text-[#B43C28]'
                                : rootCauseLabel === 'Suspected'
                                  ? 'font-medium text-amber-700'
                                  : 'text-slate-400'
                            }
                          >
                            {rootCauseLabel}
                          </span>
                        </td>
                        <td className="px-4 py-3.5 whitespace-nowrap text-slate-500">
                          {formatRelativeTime(run.started_at)}
                        </td>
                        <td className="px-5 py-3.5 text-right whitespace-nowrap">
                          <Link
                            to={`/runs/${run.run_id}`}
                            onClick={(e) => e.stopPropagation()}
                            className="inline-flex items-center gap-1 font-medium text-[#17202C] hover:text-blue-600"
                          >
                            <span>Inspect</span>
                            <ArrowRight className="h-3.5 w-3.5" />
                          </Link>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </section>

      {/* Latest Failure Bottom Callout */}
      {latestFailure && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 border-l-4 border-l-[#B43C28] bg-white px-5 py-3.5">
          <div className="flex flex-wrap items-center gap-2.5 text-xs">
            <span className="font-semibold text-[#17202C]">
              Latest failure: {latestFailure.task}
            </span>
            <span className="rounded bg-red-50 px-2 py-0.5 text-[10px] font-semibold uppercase text-[#B43C28]">
              Failed
            </span>
            {latestFailure.root_cause?.confidence &&
              latestFailure.root_cause.confidence !== 'none' && (
                <span className="rounded bg-red-50 px-2 py-0.5 text-[10px] font-semibold uppercase text-[#B43C28]">
                  {latestFailure.root_cause.confidence}
                </span>
              )}
            <span className="text-slate-500">
              Root cause:{' '}
              {latestFailure.faults[0]
                ? FAULT_LABELS[latestFailure.faults[0].kind]
                : latestFailure.root_cause?.reason ?? 'Recorded failure'}
              {latestFailure.root_cause
                ? `. Affected steps: ${latestFailure.root_cause.affected_event_ids.length}`
                : ''}
            </span>
          </div>

          <Link
            to={`/runs/${latestFailure.run_id}`}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-[#17202C] hover:bg-slate-50"
          >
            <span>View execution</span>
            <ArrowRight className="h-3.5 w-3.5" />
          </Link>
        </div>
      )}

      <FaultInjectionDialog
        open={injectOpen}
        onClose={() => setInjectOpen(false)}
        onSubmit={handleInjectSubmit}
        isSubmitting={startRun.isPending}
        showTaskInput
      />
    </div>
  );
}
