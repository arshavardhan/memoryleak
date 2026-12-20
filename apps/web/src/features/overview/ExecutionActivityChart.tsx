import { useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Bar,
  BarChart,
  Brush,
  CartesianGrid,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import {
  Download,
  RefreshCw,
  SlidersHorizontal,
} from 'lucide-react';
import type { Event, RunSummary } from '../../api/contract-types';
import {
  buildActivitySeries,
  computeLatencySummary,
  filterRunsByTimeRange,
  type ActivityPoint,
  type MetricKey,
  type TimeRangeKey,
} from './analyticsEngine';
import { formatCost, formatDuration, formatTokens } from '../../utils/format';
import { Unavailable } from '../../components/Unavailable';
import { Skeleton } from '../../components/Skeleton';
import { ErrorState } from '../../components/ErrorState';
import { useToast } from '../../components/Toast';

const METRIC_META: Record<
  MetricKey,
  { label: string; description: string; unit: string }
> = {
  latency: {
    label: 'Execution latency',
    description: 'End-to-end run duration across recorded executions',
    unit: 'ms',
  },
  tokens: {
    label: 'Token consumption',
    description: 'Input and output tokens consumed per execution',
    unit: 'tokens',
  },
  volume: {
    label: 'Execution volume',
    description: 'Succeeded, failed, and running executions over time',
    unit: 'runs',
  },
  cost: {
    label: 'LLM cost',
    description: 'Estimated expenditure from recorded model pricing',
    unit: 'USD',
  },
  success_rate: {
    label: 'Success rate',
    description: 'Percentage of executions that completed without failure',
    unit: '%',
  },
  failure_rate: {
    label: 'Failure rate',
    description: 'Percentage of executions that failed or tripped validation',
    unit: '%',
  },
  tool_latency: {
    label: 'Tool execution latency',
    description: 'Average duration of tool_call spans per execution',
    unit: 'ms',
  },
};

const TIME_RANGES: { key: TimeRangeKey; label: string }[] = [
  { key: '15m', label: '15m' },
  { key: '1h', label: '1h' },
  { key: '6h', label: '6h' },
  { key: '24h', label: '24h' },
  { key: '7d', label: '7d' },
  { key: 'all', label: 'All' },
  { key: 'custom', label: 'Custom' },
];

function CustomTooltip({
  active,
  payload,
  metric,
}: {
  active?: boolean;
  payload?: Array<{ payload: ActivityPoint; name: string; value: number; color: string }>;
  metric: MetricKey;
}) {
  if (!active || !payload || payload.length === 0) return null;
  const pt = payload[0].payload;

  return (
    <div className="rounded-md border border-slate-200 bg-white p-3 text-xs shadow-md">
      <div className="font-mono text-[11px] font-semibold text-slate-900">
        {new Date(pt.timestampIso).toLocaleString()}
      </div>
      <div className="mt-1.5 space-y-1 border-t border-slate-100 pt-1.5">
        {payload.map((entry) => (
          <div key={entry.name} className="flex items-center justify-between gap-4">
            <span className="inline-flex items-center gap-1.5 text-slate-600">
              <span
                className="h-2 w-2 rounded-full"
                style={{ backgroundColor: entry.color }}
              />
              {entry.name}
            </span>
            <span className="font-mono font-semibold text-slate-900">
              {metric === 'cost'
                ? formatCost(entry.value)
                : metric === 'latency' || metric === 'tool_latency'
                  ? `${entry.value} ms`
                  : metric === 'success_rate' || metric === 'failure_rate'
                    ? `${entry.value}%`
                    : entry.value.toLocaleString()}
            </span>
          </div>
        ))}
      </div>
      <div className="mt-2 border-t border-slate-100 pt-1.5 text-[11px] text-slate-500">
        <div>
          Runs: <span className="font-mono text-slate-800">{pt.runCount}</span> ·
          Agents:{' '}
          <span className="font-mono text-slate-800">
            {pt.agents.length > 0 ? pt.agents.join(', ') : '—'}
          </span>
        </div>
        <div className="font-mono text-[10px] text-blue-600">
          Click point to open run {pt.runIds[0]?.slice(0, 8)}
        </div>
      </div>
    </div>
  );
}

export function ExecutionActivityChart({
  runs,
  eventsByRun,
  isLoading,
  error,
  onRefresh,
}: {
  runs: RunSummary[];
  eventsByRun: Record<string, Event[]>;
  isLoading: boolean;
  error: Error | null;
  onRefresh: () => void;
}) {
  const navigate = useNavigate();
  const { notify } = useToast();

  const [metric, setMetric] = useState<MetricKey>('latency');
  const [range, setRange] = useState<TimeRangeKey>('all');
  const [customStart, setCustomStart] = useState('');
  const [customEnd, setCustomEnd] = useState('');
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [showGrid, setShowGrid] = useState(true);
  const [showThreshold, setShowThreshold] = useState(true);
  const [hiddenSeries, setHiddenSeries] = useState<Record<string, boolean>>({});

  const filteredRuns = useMemo(
    () => filterRunsByTimeRange(runs, range, customStart, customEnd),
    [runs, range, customStart, customEnd],
  );

  const series = useMemo(
    () => buildActivitySeries(filteredRuns, eventsByRun, range),
    [filteredRuns, eventsByRun, range],
  );

  const latencySummary = useMemo(
    () => computeLatencySummary(filteredRuns),
    [filteredRuns],
  );

  const toggleSeries = (key: string) => {
    setHiddenSeries((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  const handleExportCsv = () => {
    if (series.length === 0) return;
    const headers = [
      'timestamp',
      'run_id',
      'avg_latency_ms',
      'total_tokens',
      'estimated_cost_usd',
      'succeeded',
      'failed',
    ];
    const rows = series.map((pt) => [
      pt.timestampIso,
      pt.runIds[0] ?? '',
      pt.avgLatencyMs ?? '',
      pt.totalTokens ?? '',
      pt.totalCostUsd ?? '',
      pt.succeededCount,
      pt.failedCount,
    ]);
    const csv = [headers.join(','), ...rows.map((r) => r.join(','))].join('\n');
    const blob = new Blob([csv], { type: 'text/csv' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `memoryleak-activity-${metric}.csv`;
    a.click();
    URL.revokeObjectURL(url);
    notify('Exported activity CSV', 'success');
  };

  const handleChartClick = (state: { activePayload?: Array<{ payload: ActivityPoint }> } | null) => {
    const pt = state?.activePayload?.[0]?.payload;
    if (pt && pt.runIds[0]) {
      navigate(`/runs/${pt.runIds[0]}`);
    }
  };

  const meta = METRIC_META[metric];

  // Check if selected metric has any non-null values
  const hasMetricData = useMemo(() => {
    if (series.length === 0) return false;
    if (metric === 'latency') return series.some((s) => s.avgLatencyMs !== null);
    if (metric === 'tokens') return series.some((s) => s.totalTokens !== null);
    if (metric === 'cost') return series.some((s) => s.totalCostUsd !== null);
    if (metric === 'tool_latency') return series.some((s) => s.avgToolLatencyMs !== null);
    return true;
  }, [series, metric]);

  return (
    <div className="flex flex-col rounded-lg border border-slate-200 bg-white">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-200 px-5 py-4">
        <div>
          <div className="flex items-center gap-2">
            <h2 className="font-display text-sm font-semibold text-slate-900">
              Execution Activity
            </h2>
            <span className="rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 font-mono text-[10px] font-medium text-slate-600">
              {meta.unit}
            </span>
          </div>
          <p className="mt-0.5 text-xs text-slate-500">{meta.description}</p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {/* Time Range Selector */}
          <div className="inline-flex rounded-md border border-slate-200 bg-slate-50 p-0.5">
            {TIME_RANGES.map((tr) => (
              <button
                key={tr.key}
                type="button"
                onClick={() => setRange(tr.key)}
                className={`rounded px-2 py-1 text-[11px] font-medium transition-colors ${
                  range === tr.key
                    ? 'bg-white text-slate-900 shadow-sm'
                    : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                {tr.label}
              </button>
            ))}
          </div>

          <button
            type="button"
            onClick={onRefresh}
            aria-label="Refresh analytics"
            className="rounded-md border border-slate-200 bg-white p-1.5 text-slate-600 hover:bg-slate-50 hover:text-slate-900"
          >
            <RefreshCw className="h-3.5 w-3.5" />
          </button>

          <div className="relative">
            <button
              type="button"
              onClick={() => setSettingsOpen((v) => !v)}
              aria-label="Chart settings"
              className="rounded-md border border-slate-200 bg-white p-1.5 text-slate-600 hover:bg-slate-50 hover:text-slate-900"
            >
              <SlidersHorizontal className="h-3.5 w-3.5" />
            </button>

            {settingsOpen && (
              <div className="absolute right-0 z-20 mt-1.5 w-52 rounded-md border border-slate-200 bg-white p-3 text-xs shadow-lg space-y-2">
                <div className="font-semibold text-slate-900">Chart display</div>
                <label className="flex items-center gap-2 text-slate-700">
                  <input
                    type="checkbox"
                    checked={showGrid}
                    onChange={(e) => setShowGrid(e.target.checked)}
                  />
                  <span>Show gridlines</span>
                </label>
                <label className="flex items-center gap-2 text-slate-700">
                  <input
                    type="checkbox"
                    checked={showThreshold}
                    onChange={(e) => setShowThreshold(e.target.checked)}
                  />
                  <span>Highlight high-latency threshold</span>
                </label>
              </div>
            )}
          </div>

          <button
            type="button"
            onClick={handleExportCsv}
            disabled={series.length === 0}
            aria-label="Export CSV"
            className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2.5 py-1.5 text-[11px] font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-40"
          >
            <Download className="h-3 w-3" />
            <span>CSV</span>
          </button>
        </div>
      </div>

      {/* Custom Time Range Inputs */}
      {range === 'custom' && (
        <div className="flex flex-wrap items-center gap-3 border-b border-slate-200 bg-slate-50/70 px-5 py-2.5 text-xs">
          <label className="flex items-center gap-1.5 text-slate-600">
            <span>From:</span>
            <input
              type="datetime-local"
              value={customStart}
              onChange={(e) => setCustomStart(e.target.value)}
              className="rounded border border-slate-200 bg-white px-2 py-1 font-mono text-[11px]"
            />
          </label>
          <label className="flex items-center gap-1.5 text-slate-600">
            <span>To:</span>
            <input
              type="datetime-local"
              value={customEnd}
              onChange={(e) => setCustomEnd(e.target.value)}
              className="rounded border border-slate-200 bg-white px-2 py-1 font-mono text-[11px]"
            />
          </label>
        </div>
      )}

      {/* Metric Selector Bar */}
      <div className="flex flex-wrap items-center gap-1.5 border-b border-slate-200 bg-slate-50/50 px-5 py-2.5">
        {(Object.keys(METRIC_META) as MetricKey[]).map((key) => (
          <button
            key={key}
            type="button"
            onClick={() => setMetric(key)}
            className={`rounded-md px-2.5 py-1 text-xs font-medium transition-colors ${
              metric === key
                ? 'bg-slate-900 text-white'
                : 'text-slate-600 hover:bg-slate-200/60 hover:text-slate-900'
            }`}
          >
            {METRIC_META[key].label}
          </button>
        ))}
      </div>

      {/* Latency / Metric Summary Strip */}
      {metric === 'latency' && (
        <div className="grid grid-cols-5 divide-x divide-slate-200 border-b border-slate-200 bg-white text-xs">
          <div className="px-4 py-2.5">
            <div className="text-[11px] text-slate-500">Average</div>
            <div className="mt-0.5 font-mono font-semibold text-slate-900">
              {formatDuration(latencySummary.avg) ?? <Unavailable />}
            </div>
          </div>
          <div className="px-4 py-2.5">
            <div className="text-[11px] text-slate-500">P50 (Median)</div>
            <div className="mt-0.5 font-mono font-semibold text-slate-900">
              {formatDuration(latencySummary.p50) ?? <Unavailable />}
            </div>
          </div>
          <div className="px-4 py-2.5">
            <div className="text-[11px] text-slate-500">P95</div>
            <div className="mt-0.5 font-mono font-semibold text-cyan-700">
              {formatDuration(latencySummary.p95) ?? <Unavailable />}
            </div>
          </div>
          <div className="px-4 py-2.5">
            <div className="text-[11px] text-slate-500">Minimum</div>
            <div className="mt-0.5 font-mono font-semibold text-slate-700">
              {formatDuration(latencySummary.min) ?? <Unavailable />}
            </div>
          </div>
          <div className="px-4 py-2.5">
            <div className="text-[11px] text-slate-500">Maximum</div>
            <div className="mt-0.5 font-mono font-semibold text-slate-700">
              {formatDuration(latencySummary.max) ?? <Unavailable />}
            </div>
          </div>
        </div>
      )}

      {/* Chart Area */}
      <div className="p-5">
        {isLoading ? (
          <Skeleton className="h-64 w-full" />
        ) : error ? (
          <ErrorState
            title="Failed to load execution activity"
            message={error.message}
            onRetry={onRefresh}
          />
        ) : filteredRuns.length === 0 ? (
          <div className="flex h-64 flex-col items-center justify-center rounded-md border border-dashed border-slate-200 text-center">
            <p className="text-xs font-medium text-slate-700">
              No executions recorded in this time range
            </p>
            {runs.length > 0 && range !== 'all' && (
              <button
                type="button"
                onClick={() => setRange('all')}
                className="mt-2 rounded border border-slate-200 bg-white px-3 py-1 text-xs font-medium text-blue-600 hover:bg-slate-50"
              >
                Show all {runs.length} recorded runs
              </button>
            )}
          </div>
        ) : !hasMetricData ? (
          <div className="flex h-64 flex-col items-center justify-center rounded-md border border-dashed border-slate-200 text-center">
            <p className="text-xs font-medium text-slate-700">
              Insufficient recorded data for {meta.label}
            </p>
            <p className="mt-1 text-[11px] text-slate-500">
              None of the executions in this window captured {meta.unit} telemetry.
            </p>
          </div>
        ) : (
          <div className="space-y-3">
            <div className="h-64 w-full">
              <ResponsiveContainer width="100%" height="100%">
                {metric === 'tokens' ? (
                  <BarChart data={series} onClick={handleChartClick}>
                    {showGrid && (
                      <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                    )}
                    <XAxis
                      dataKey="label"
                      tick={{ fontSize: 11, fill: '#64748B' }}
                    />
                    <YAxis
                      tick={{ fontSize: 11, fill: '#64748B' }}
                      tickFormatter={(v) => `${v}`}
                    />
                    <Tooltip
                      cursor={{ fill: '#F1F5F9' }}
                      content={<CustomTooltip metric={metric} />}
                    />
                    {!hiddenSeries['inputTokens'] && (
                      <Bar
                        dataKey="inputTokens"
                        name="Input tokens"
                        stackId="tok"
                        fill="#2563EB"
                        radius={[0, 0, 0, 0]}
                      />
                    )}
                    {!hiddenSeries['outputTokens'] && (
                      <Bar
                        dataKey="outputTokens"
                        name="Output tokens"
                        stackId="tok"
                        fill="#0891B2"
                        radius={[3, 3, 0, 0]}
                      />
                    )}
                    {series.length > 2 && (
                      <Brush dataKey="label" height={20} stroke="#CBD5E1" />
                    )}
                  </BarChart>
                ) : metric === 'volume' ? (
                  <BarChart data={series} onClick={handleChartClick}>
                    {showGrid && (
                      <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                    )}
                    <XAxis
                      dataKey="label"
                      tick={{ fontSize: 11, fill: '#64748B' }}
                    />
                    <YAxis
                      allowDecimals={false}
                      tick={{ fontSize: 11, fill: '#64748B' }}
                    />
                    <Tooltip
                      cursor={{ fill: '#F1F5F9' }}
                      content={<CustomTooltip metric={metric} />}
                    />
                    {!hiddenSeries['succeededCount'] && (
                      <Bar
                        dataKey="succeededCount"
                        name="Succeeded"
                        stackId="vol"
                        fill="#15803D"
                      />
                    )}
                    {!hiddenSeries['failedCount'] && (
                      <Bar
                        dataKey="failedCount"
                        name="Failed"
                        stackId="vol"
                        fill="#A8402A"
                      />
                    )}
                    {!hiddenSeries['runningCount'] && (
                      <Bar
                        dataKey="runningCount"
                        name="Running"
                        stackId="vol"
                        fill="#2563EB"
                      />
                    )}
                    {series.length > 2 && (
                      <Brush dataKey="label" height={20} stroke="#CBD5E1" />
                    )}
                  </BarChart>
                ) : (
                  <LineChart data={series} onClick={handleChartClick}>
                    {showGrid && (
                      <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                    )}
                    <XAxis
                      dataKey="label"
                      tick={{ fontSize: 11, fill: '#64748B' }}
                    />
                    <YAxis
                      tick={{ fontSize: 11, fill: '#64748B' }}
                      domain={
                        metric === 'success_rate' || metric === 'failure_rate'
                          ? [0, 100]
                          : ['auto', 'auto']
                      }
                      tickFormatter={(v) =>
                        metric === 'cost'
                          ? `$${Number(v).toFixed(4)}`
                          : metric === 'success_rate' || metric === 'failure_rate'
                            ? `${v}%`
                            : `${v}`
                      }
                    />
                    <Tooltip
                      cursor={{ stroke: '#94A3B8', strokeDasharray: '3 3' }}
                      content={<CustomTooltip metric={metric} />}
                    />

                    {metric === 'latency' &&
                      showThreshold &&
                      latencySummary.p95 !== null && (
                        <ReferenceLine
                          y={latencySummary.p95}
                          stroke="#0891B2"
                          strokeDasharray="4 4"
                          label={{
                            value: `P95 (${latencySummary.p95} ms)`,
                            position: 'insideTopRight',
                            fill: '#0891B2',
                            fontSize: 10,
                          }}
                        />
                      )}

                    {metric === 'latency' && !hiddenSeries['avgLatencyMs'] && (
                      <Line
                        type="monotone"
                        dataKey="avgLatencyMs"
                        name="Latency (ms)"
                        stroke="#2563EB"
                        strokeWidth={2}
                        dot={{ r: 4, fill: '#2563EB', strokeWidth: 0 }}
                        activeDot={{ r: 6, fill: '#1D4ED8' }}
                      />
                    )}

                    {metric === 'tool_latency' &&
                      !hiddenSeries['avgToolLatencyMs'] && (
                        <Line
                          type="monotone"
                          dataKey="avgToolLatencyMs"
                          name="Tool latency (ms)"
                          stroke="#0891B2"
                          strokeWidth={2}
                          connectNulls={false}
                          dot={{ r: 4, fill: '#0891B2', strokeWidth: 0 }}
                        />
                      )}

                    {metric === 'cost' && !hiddenSeries['totalCostUsd'] && (
                      <Line
                        type="monotone"
                        dataKey="totalCostUsd"
                        name="Estimated cost (USD)"
                        stroke="#2563EB"
                        strokeWidth={2}
                        connectNulls={false}
                        dot={{ r: 4, fill: '#2563EB', strokeWidth: 0 }}
                      />
                    )}

                    {metric === 'success_rate' &&
                      !hiddenSeries['successRatePct'] && (
                        <Line
                          type="monotone"
                          dataKey="successRatePct"
                          name="Success rate (%)"
                          stroke="#15803D"
                          strokeWidth={2}
                          dot={{ r: 4, fill: '#15803D', strokeWidth: 0 }}
                        />
                      )}

                    {metric === 'failure_rate' &&
                      !hiddenSeries['failureRatePct'] && (
                        <Line
                          type="monotone"
                          dataKey="failureRatePct"
                          name="Failure rate (%)"
                          stroke="#A8402A"
                          strokeWidth={2}
                          dot={{ r: 4, fill: '#A8402A', strokeWidth: 0 }}
                        />
                      )}

                    {series.length > 2 && (
                      <Brush dataKey="label" height={20} stroke="#CBD5E1" />
                    )}
                  </LineChart>
                )}
              </ResponsiveContainer>
            </div>

            {/* Interactive Legend with series toggles */}
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-100 pt-2.5 text-[11px] text-slate-600">
              <div className="flex flex-wrap items-center gap-3">
                {metric === 'tokens' && (
                  <>
                    <button
                      type="button"
                      onClick={() => toggleSeries('inputTokens')}
                      className={`inline-flex items-center gap-1.5 ${
                        hiddenSeries['inputTokens'] ? 'opacity-40 line-through' : ''
                      }`}
                    >
                      <span className="h-2.5 w-2.5 rounded-sm bg-blue-600" />
                      Input tokens (
                      {formatTokens(
                        series.reduce((a, b) => a + (b.inputTokens ?? 0), 0),
                      )}
                      )
                    </button>
                    <button
                      type="button"
                      onClick={() => toggleSeries('outputTokens')}
                      className={`inline-flex items-center gap-1.5 ${
                        hiddenSeries['outputTokens'] ? 'opacity-40 line-through' : ''
                      }`}
                    >
                      <span className="h-2.5 w-2.5 rounded-sm bg-cyan-600" />
                      Output tokens (
                      {formatTokens(
                        series.reduce((a, b) => a + (b.outputTokens ?? 0), 0),
                      )}
                      )
                    </button>
                  </>
                )}

                {metric === 'volume' && (
                  <>
                    <button
                      type="button"
                      onClick={() => toggleSeries('succeededCount')}
                      className={`inline-flex items-center gap-1.5 ${
                        hiddenSeries['succeededCount'] ? 'opacity-40 line-through' : ''
                      }`}
                    >
                      <span className="h-2.5 w-2.5 rounded-sm bg-emerald-700" />
                      Succeeded
                    </button>
                    <button
                      type="button"
                      onClick={() => toggleSeries('failedCount')}
                      className={`inline-flex items-center gap-1.5 ${
                        hiddenSeries['failedCount'] ? 'opacity-40 line-through' : ''
                      }`}
                    >
                      <span className="h-2.5 w-2.5 rounded-sm bg-[#A8402A]" />
                      Failed
                    </button>
                  </>
                )}

                {metric === 'latency' && (
                  <span className="inline-flex items-center gap-1.5">
                    <span className="h-2 w-2 rounded-full bg-blue-600" />
                    Execution latency (ms)
                  </span>
                )}
              </div>

              <span className="text-[11px] text-slate-400">
                Click any data point to inspect run
              </span>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
