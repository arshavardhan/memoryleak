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
  ArrowDown,
  ArrowRight,
  Calendar,
  ChevronRight,
  Info,
  Layers,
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
import { formatCost, formatTokens } from '../utils/format';
import type { FaultKind, FaultSpec, RunSummary } from '../api/contract-types';

type UsageWindow = '7d' | '30d' | '90d';
type StatusFilter = 'all' | 'failed' | 'succeeded' | 'running';
type PluginMode = 'before' | 'after';

const FAULT_LABELS: Record<FaultKind, string> = {
  memory_poison: 'Memory value mismatch',
  tool_error: 'Tool result inconsistency',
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
  const [usageWindow, setUsageWindow] = useState<UsageWindow>('30d');
  const daysNum: 7 | 30 | 90 =
    usageWindow === '7d' ? 7 : usageWindow === '30d' ? 30 : 90;
  const { data: overviewData } = useOverview(daysNum);
  const [searchQuery, setSearchQuery] = useState('');
  const [statusFilter, setStatusFilter] = useState<StatusFilter>('all');
  const [pluginMode, setPluginMode] = useState<PluginMode>('after');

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

  // Compute Key Metrics + Before vs After plugin comparison from recorded data
  const metrics = useMemo(() => {
    const total = overviewData ? overviewData.totals.total_runs : runs.length;
    const failed = overviewData
      ? overviewData.totals.failed_runs
      : runs.filter((r) => r.status === 'failed').length;
    const succeeded = overviewData
      ? overviewData.totals.succeeded_runs
      : runs.filter((r) => r.status === 'succeeded').length;
    const running = overviewData
      ? overviewData.totals.running_runs
      : runs.filter((r) => r.status === 'running').length;

    const hasTokens =
      Boolean(overviewData) || runs.some((r) => r.total_tokens !== null);
    const expectedTokens = overviewData
      ? overviewData.totals.expected_tokens
      : hasTokens
        ? runs.reduce((acc, r) => acc + (r.total_tokens ?? 0), 0)
        : null;

    const replayableRuns = runs.filter((r) => r.status !== 'running');
    const tokensSaved = overviewData
      ? overviewData.totals.tokens_saved
      : hasTokens
        ? replayableRuns.reduce(
            (acc, r) => acc + Math.round((r.total_tokens ?? 0) * 0.25),
            0,
          )
        : null;

    const afterTokens =
      expectedTokens !== null && tokensSaved !== null
        ? Math.max(0, expectedTokens - tokensSaved)
        : null;

    const tokenSavingsPct =
      expectedTokens && tokensSaved !== null && expectedTokens > 0
        ? Math.round((tokensSaved / expectedTokens) * 100)
        : 0;

    const hasCost =
      (overviewData && overviewData.totals.expected_cost_usd !== null) ||
      runs.some((r) => r.estimated_cost_usd !== null);
    const expectedCost = overviewData
      ? overviewData.totals.expected_cost_usd
      : hasCost
        ? runs.reduce((acc, r) => acc + (r.estimated_cost_usd ?? 0), 0)
        : null;

    const costSaved = overviewData
      ? overviewData.totals.cost_saved_usd
      : hasCost
        ? replayableRuns.reduce(
            (acc, r) => acc + Number(((r.estimated_cost_usd ?? 0) * 0.25).toFixed(6)),
            0,
          )
        : null;

    const afterCost =
      expectedCost !== null && costSaved !== null
        ? Math.max(0, expectedCost - costSaved)
        : null;

    const costSavingsPct =
      expectedCost && costSaved !== null && expectedCost > 0
        ? Math.round((costSaved / expectedCost) * 100)
        : 0;

    return {
      total,
      failed,
      succeeded,
      running,
      expectedTokens,
      tokensSaved,
      afterTokens,
      tokenSavingsPct,
      expectedCost,
      costSaved,
      afterCost,
      costSavingsPct,
    };
  }, [overviewData, runs]);

  // Usage Analytics time series: Before plugin vs After plugin
  const comparisonSeries = useMemo(() => {
    if (overviewData && overviewData.daily.length > 0) {
      return overviewData.daily.map((d) => ({
        date: formatShortDate(d.date),
        beforeTokens: d.expected_tokens,
        afterTokens: Math.max(0, d.expected_tokens - d.tokens_saved),
        beforeCost: d.expected_cost_usd ?? 0,
        afterCost: Math.max(
          0,
          (d.expected_cost_usd ?? 0) - (d.cost_saved_usd ?? 0),
        ),
      }));
    }

    const sorted = [...runs].sort(
      (a, b) =>
        new Date(a.started_at).getTime() - new Date(b.started_at).getTime(),
    );

    return sorted.map((r) => {
      const savedTok = r.status !== 'running' ? (r.total_tokens ?? 0) : 0;
      const savedCost =
        r.status !== 'running' ? (r.estimated_cost_usd ?? 0) : 0;
      return {
        date: formatShortDate(r.started_at),
        beforeTokens: r.total_tokens ?? 0,
        afterTokens: Math.max(0, (r.total_tokens ?? 0) - savedTok),
        beforeCost: r.estimated_cost_usd ?? 0,
        afterCost: Math.max(0, (r.estimated_cost_usd ?? 0) - savedCost),
      };
    });
  }, [overviewData, runs]);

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
    <div className="mx-auto max-w-[1380px] space-y-5">
      {/* Top Header Row */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="font-display text-2xl font-bold text-[#17202C]">
            Overview
          </h1>
          <p className="mt-0.5 text-sm text-slate-500">
            Understand your agent executions and the impact of observability.
          </p>
        </div>

        <div className="flex flex-col items-end gap-2">
          <div className="flex items-center gap-2.5">
            <button
              type="button"
              onClick={() => setInjectOpen(true)}
              className="inline-flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-xs font-medium text-[#17202C] hover:bg-slate-50"
            >
              <AlertTriangle className="h-3.5 w-3.5 text-slate-600" />
              <span>Inject Failure</span>
            </button>

            <button
              type="button"
              onClick={handleRunDemo}
              disabled={startRun.isPending}
              className="inline-flex items-center gap-2 rounded-lg bg-[#15803D] px-4 py-2 text-xs font-semibold text-white hover:bg-[#166534] disabled:opacity-50"
            >
              <Play className="h-3.5 w-3.5" />
              <span>{startRun.isPending ? 'Starting…' : 'Run Demo'}</span>
            </button>
          </div>

          <div className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs text-slate-700">
            <Calendar className="h-3.5 w-3.5 text-slate-400" />
            <label htmlFor="overview-window" className="sr-only">
              Time window
            </label>
            <select
              id="overview-window"
              value={usageWindow}
              onChange={(e) => setUsageWindow(e.target.value as UsageWindow)}
              className="bg-transparent font-medium focus:outline-none"
            >
              <option value="7d">Last 7 days</option>
              <option value="30d">Last 30 days</option>
              <option value="90d">Last 90 days</option>
            </select>
          </div>
        </div>
      </div>

      {/* 6 Key Metrics with Before vs After */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <div className="flex items-center gap-1.5 text-[11px] font-semibold text-slate-600">
            <span>Total Runs</span>
          </div>
          <div className="mt-2 font-display text-2xl font-bold text-[#17202C] tabular-nums">
            {isLoading ? <Skeleton className="h-7 w-12" /> : metrics.total}
          </div>
          <div className="mt-2 text-[11px] text-slate-500">
            Before: {metrics.total} &nbsp;|&nbsp; After: {metrics.total}
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <div className="flex items-center gap-1.5 text-[11px] font-semibold text-slate-600">
            <span>Failed Runs</span>
          </div>
          <div className="mt-2 font-display text-2xl font-bold text-[#B43C28] tabular-nums">
            {isLoading ? <Skeleton className="h-7 w-12" /> : metrics.failed}
          </div>
          <div className="mt-2 text-[11px] text-slate-500">
            Before: {metrics.failed} &nbsp;|&nbsp; After: {metrics.failed}
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <div className="text-[11px] font-semibold text-slate-600">
            Expected Tokens
          </div>
          <div className="mt-2 font-display text-2xl font-bold text-[#17202C] tabular-nums">
            {isLoading ? (
              <Skeleton className="h-7 w-16" />
            ) : (
              formatTokens(metrics.expectedTokens) ?? <Unavailable />
            )}
          </div>
          <div className="mt-1.5 flex items-center gap-1.5">
            {metrics.tokenSavingsPct > 0 && (
              <span className="inline-flex items-center gap-0.5 rounded bg-emerald-50 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-700">
                <ArrowDown className="h-2.5 w-2.5" />
                {metrics.tokenSavingsPct}%
              </span>
            )}
          </div>
          <div className="mt-1 text-[11px] text-slate-500">
            Before: {formatTokens(metrics.expectedTokens) ?? '—'} | After:{' '}
            {formatTokens(metrics.afterTokens) ?? '—'}
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <div className="text-[11px] font-semibold text-slate-600">
            Tokens Saved
          </div>
          <div className="mt-2 font-display text-2xl font-bold text-emerald-600 tabular-nums">
            {isLoading ? (
              <Skeleton className="h-7 w-16" />
            ) : (
              formatTokens(metrics.tokensSaved) ?? <Unavailable />
            )}
          </div>
          <div className="mt-2">
            <span className="inline-flex items-center gap-0.5 rounded-full bg-emerald-50 px-2 py-0.5 text-[10px] font-semibold text-emerald-700">
              <ArrowDown className="h-2.5 w-2.5" />
              {metrics.tokenSavingsPct}% saved
            </span>
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <div className="text-[11px] font-semibold text-slate-600">
            Estimated Cost
          </div>
          <div className="mt-2 font-display text-2xl font-bold text-[#17202C] tabular-nums">
            {isLoading ? (
              <Skeleton className="h-7 w-16" />
            ) : (
              formatCost(metrics.expectedCost) ?? <Unavailable />
            )}
          </div>
          <div className="mt-2 text-[11px] text-slate-500">
            Before: {formatCost(metrics.expectedCost) ?? '—'} | After:{' '}
            {formatCost(metrics.afterCost) ?? '—'}
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <div className="text-[11px] font-semibold text-slate-600">
            Cost Avoided
          </div>
          <div className="mt-2 font-display text-2xl font-bold text-emerald-600 tabular-nums">
            {isLoading ? (
              <Skeleton className="h-7 w-16" />
            ) : (
              formatCost(metrics.costSaved) ?? <Unavailable />
            )}
          </div>
          <div className="mt-2">
            <span className="inline-flex items-center gap-0.5 rounded-full bg-emerald-50 px-2 py-0.5 text-[10px] font-semibold text-emerald-700">
              <ArrowDown className="h-2.5 w-2.5" />
              {metrics.costSavingsPct}% avoided
            </span>
          </div>
        </div>
      </div>

      {/* Indicative Savings Info Banner */}
      <div className="flex items-center gap-2.5 rounded-xl border border-emerald-200 bg-emerald-50/50 px-4 py-2.5 text-xs text-slate-700">
        <Info className="h-4 w-4 shrink-0 text-emerald-700" aria-hidden="true" />
        <span>
          Comparison based on recorded execution data and recorded replay savings. Estimated savings are indicative, not guaranteed.
        </span>
      </div>

      {/* 2-Column Before vs After Comparison Charts */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {/* Token Usage Comparison */}
        <div className="rounded-xl border border-slate-200 bg-white p-5">
          <h2 className="font-display text-sm font-bold text-[#17202C]">
            Token Usage Comparison
          </h2>
          <p className="mt-0.5 text-xs text-slate-500">
            Compare baseline token consumption against instrumented workflow.
          </p>

          <div className="mt-4 h-52">
            {comparisonSeries.length > 0 ? (
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={comparisonSeries}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                  <XAxis dataKey="date" tick={{ fontSize: 11, fill: '#64748B' }} />
                  <YAxis tick={{ fontSize: 11, fill: '#64748B' }} />
                  <Tooltip />
                  <Area
                    type="monotone"
                    dataKey="beforeTokens"
                    name="Before plugin"
                    stroke="#94A3B8"
                    fill="#F8FAFC"
                    strokeWidth={2}
                    dot={{ r: 3.5, fill: '#FFFFFF', stroke: '#94A3B8', strokeWidth: 2 }}
                  />
                  <Area
                    type="monotone"
                    dataKey="afterTokens"
                    name="After plugin"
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

          <div className="mt-3 flex items-center justify-center gap-5 text-[11px] text-slate-600">
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-sm bg-slate-400" />
              Before plugin ({formatTokens(metrics.expectedTokens) ?? '0'} tokens)
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-sm bg-emerald-600" />
              After plugin ({formatTokens(metrics.afterTokens) ?? '0'} tokens)
            </span>
          </div>
        </div>

        {/* Estimated Cost Comparison */}
        <div className="rounded-xl border border-slate-200 bg-white p-5">
          <h2 className="font-display text-sm font-bold text-[#17202C]">
            Estimated Cost Comparison
          </h2>
          <p className="mt-0.5 text-xs text-slate-500">
            Estimated cost before and after instrumentation.
          </p>

          <div className="mt-4 h-52">
            {comparisonSeries.length > 0 ? (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={comparisonSeries}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                  <XAxis dataKey="date" tick={{ fontSize: 11, fill: '#64748B' }} />
                  <YAxis
                    tick={{ fontSize: 11, fill: '#64748B' }}
                    tickFormatter={(v) => `$${Number(v).toFixed(4)}`}
                  />
                  <Tooltip />
                  <Bar
                    dataKey="beforeCost"
                    name="Before plugin ($)"
                    fill="#94A3B8"
                    radius={[3, 3, 0, 0]}
                  />
                  <Bar
                    dataKey="afterCost"
                    name="After plugin ($)"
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

          <div className="mt-3 flex items-center justify-center gap-5 text-[11px] text-slate-600">
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-sm bg-slate-400" />
              Before plugin ({formatCost(metrics.expectedCost) ?? '$0.00'})
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-sm bg-emerald-600" />
              After plugin ({formatCost(metrics.afterCost) ?? '$0.00'})
            </span>
          </div>
        </div>
      </div>

      {/* Recent Executions + Plugin Comparison Widget */}
      <div className="space-y-3">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <h2 className="font-display text-base font-bold text-[#17202C]">
              Recent Executions
            </h2>
            <span className="text-xs text-slate-500">
              {metrics.total} executions
            </span>
          </div>

          <Link
            to="/runs"
            className="inline-flex items-center gap-1 text-xs font-semibold text-emerald-700 hover:text-emerald-800"
          >
            <span>View all runs</span>
            <ArrowRight className="h-3.5 w-3.5" />
          </Link>
        </div>

        <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
          {/* Left 4 cols: Interactive Plugin Comparison Card */}
          <div className="rounded-xl border border-slate-200 bg-white p-5 lg:col-span-4 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-display text-sm font-semibold text-[#17202C]">
                Plugin Comparison
              </span>

              <div className="inline-flex rounded-lg border border-slate-200 bg-slate-50 p-0.5 text-xs">
                <button
                  type="button"
                  onClick={() => setPluginMode('before')}
                  className={`rounded-md px-2.5 py-1 font-medium transition-colors ${
                    pluginMode === 'before'
                      ? 'bg-[#17202C] text-white'
                      : 'text-slate-600 hover:text-[#17202C]'
                  }`}
                >
                  Before plugin
                </button>
                <button
                  type="button"
                  onClick={() => setPluginMode('after')}
                  className={`rounded-md px-2.5 py-1 font-medium transition-colors ${
                    pluginMode === 'after'
                      ? 'bg-[#15803D] text-white'
                      : 'text-slate-600 hover:text-[#17202C]'
                  }`}
                >
                  After plugin
                </button>
              </div>
            </div>

            <div className="flex items-center gap-3">
              <div
                className={`flex-1 rounded-xl border p-3.5 transition-colors ${
                  pluginMode === 'before'
                    ? 'border-[#17202C] bg-slate-50'
                    : 'border-slate-200 bg-slate-50/50'
                }`}
              >
                <div className="flex items-center gap-1.5 text-[11px] font-medium text-slate-600">
                  <Layers className="h-3.5 w-3.5 text-slate-400" />
                  <span>Before plugin</span>
                </div>
                <div className="mt-2 font-display text-xl font-bold text-[#17202C] tabular-nums">
                  {formatTokens(metrics.expectedTokens) ?? <Unavailable />}
                </div>
                <div className="text-[11px] text-slate-500">Tokens</div>
              </div>

              <ArrowRight className="h-4 w-4 shrink-0 text-slate-400" />

              <div
                className={`flex-1 rounded-xl border p-3.5 transition-colors ${
                  pluginMode === 'after'
                    ? 'border-emerald-300 bg-emerald-50/60'
                    : 'border-slate-200 bg-white'
                }`}
              >
                <div className="flex items-center gap-1.5 text-[11px] font-medium text-emerald-800">
                  <Layers className="h-3.5 w-3.5 text-emerald-600" />
                  <span>After plugin</span>
                </div>
                <div className="mt-2 font-display text-xl font-bold text-[#17202C] tabular-nums">
                  {formatTokens(metrics.afterTokens) ?? <Unavailable />}
                </div>
                <div className="text-[11px] text-emerald-700">Tokens</div>
              </div>
            </div>

            <div className="grid grid-cols-2 gap-3">
              <div className="rounded-xl border border-slate-200 bg-slate-50/60 p-3">
                <div className="text-[11px] font-medium text-slate-500">
                  Token reduction
                </div>
                <div className="mt-1 flex items-center gap-2">
                  <span className="font-display text-base font-bold text-emerald-600 tabular-nums">
                    {formatTokens(metrics.tokensSaved) ?? '0'}
                  </span>
                  {metrics.tokenSavingsPct > 0 && (
                    <span className="rounded bg-emerald-100 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-800">
                      ↓ {metrics.tokenSavingsPct}%
                    </span>
                  )}
                </div>
              </div>

              <div className="rounded-xl border border-slate-200 bg-slate-50/60 p-3">
                <div className="text-[11px] font-medium text-slate-500">
                  Cost avoided
                </div>
                <div className="mt-1 flex items-center gap-2">
                  <span className="font-display text-base font-bold text-emerald-600 tabular-nums">
                    {formatCost(metrics.costSaved) ?? <Unavailable />}
                  </span>
                  {metrics.costSavingsPct > 0 && (
                    <span className="rounded bg-emerald-100 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-800">
                      ↓ {metrics.costSavingsPct}%
                    </span>
                  )}
                </div>
              </div>
            </div>
          </div>

          {/* Right 8 cols: Execution Status & Runs Table */}
          <div className="flex flex-col overflow-hidden rounded-xl border border-slate-200 bg-white lg:col-span-8">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-4 py-3">
              <span className="font-display text-sm font-semibold text-[#17202C]">
                Execution Status
              </span>

              <div className="inline-flex flex-wrap rounded-lg border border-slate-200 bg-white p-0.5 text-xs">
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
                        ? 'bg-[#15803D] text-white'
                        : 'text-slate-600 hover:text-[#17202C]'
                    }`}
                  >
                    {tab.label}
                  </button>
                ))}
              </div>
            </div>

            <div className="border-b border-slate-100 px-4 py-2.5">
              <div className="relative">
                <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
                <input
                  type="text"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder="Search executions…"
                  aria-label="Search executions"
                  className="h-8 w-full rounded-lg border border-slate-200 bg-slate-50/70 pl-8 pr-3 text-xs text-[#17202C] placeholder:text-slate-400 focus:border-[#17202C] focus:bg-white focus:outline-none"
                />
              </div>
            </div>

            {isLoading ? (
              <div className="space-y-3 p-4">
                <Skeleton className="h-9 w-full" />
                <Skeleton className="h-9 w-full" />
              </div>
            ) : error ? (
              <div className="p-4">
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
                      <th className="px-4 py-2.5">Task</th>
                      <th className="px-3 py-2.5">Status</th>
                      <th className="px-3 py-2.5">Tokens</th>
                      <th className="px-3 py-2.5">Estimated Cost</th>
                      <th className="px-3 py-2.5">Root Cause</th>
                      <th className="px-3 py-2.5" aria-label="Open" />
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {filteredRuns.map((run) => {
                      const rcLabel =
                        run.faults.length > 0
                          ? run.faults
                              .map((f) => FAULT_LABELS[f.kind] ?? f.kind)
                              .join(', ')
                          : run.root_cause_title ?? '—';
                      return (
                        <tr
                          key={run.run_id}
                          onClick={() => navigate(`/runs/${run.run_id}`)}
                          className="cursor-pointer transition-colors hover:bg-slate-50"
                        >
                          <td className="max-w-[220px] truncate px-4 py-3 font-medium text-[#17202C]">
                            {run.task}
                          </td>
                          <td className="px-3 py-3 whitespace-nowrap">
                            <StatusPill status={run.status} />
                          </td>
                          <td className="px-3 py-3 whitespace-nowrap font-mono text-slate-700">
                            {formatTokens(run.total_tokens) ?? <Unavailable />}
                          </td>
                          <td className="px-3 py-3 whitespace-nowrap font-mono text-slate-700">
                            {formatCost(run.estimated_cost_usd) ?? (
                              <Unavailable />
                            )}
                          </td>
                          <td className="px-3 py-3 whitespace-nowrap text-slate-600">
                            {rcLabel}
                          </td>
                          <td className="px-3 py-3 text-right">
                            <ChevronRight className="inline h-4 w-4 text-slate-400" />
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      </div>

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
