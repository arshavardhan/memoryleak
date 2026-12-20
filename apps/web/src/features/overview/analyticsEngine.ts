import type { Event, RunSummary } from '../../api/contract-types';

export type TimeRangeKey = '15m' | '1h' | '6h' | '24h' | '7d' | 'all' | 'custom';

export type MetricKey =
  | 'latency'
  | 'tokens'
  | 'volume'
  | 'cost'
  | 'success_rate'
  | 'failure_rate'
  | 'tool_latency';

export interface ActivityPoint {
  key: string;
  label: string;
  timestampIso: string;
  runCount: number;
  runIds: string[];
  agents: string[];
  avgLatencyMs: number | null;
  p50LatencyMs: number | null;
  p95LatencyMs: number | null;
  minLatencyMs: number | null;
  maxLatencyMs: number | null;
  inputTokens: number | null;
  outputTokens: number | null;
  totalTokens: number | null;
  tokensPerRun: number | null;
  totalCostUsd: number | null;
  costPerRunUsd: number | null;
  succeededCount: number;
  failedCount: number;
  runningCount: number;
  successRatePct: number | null;
  failureRatePct: number | null;
  avgToolLatencyMs: number | null;
}

export interface FailureCategoryStat {
  category: string;
  count: number;
  pct: number;
  runIds: string[];
  source: 'observed' | 'suspected';
}

export interface FailureInsightsSummary {
  totalRuns: number;
  succeededRuns: number;
  failedRuns: number;
  runningRuns: number;
  successPct: number | null;
  failurePct: number | null;
  categories: FailureCategoryStat[];
  topCategory: FailureCategoryStat | null;
  topAgent: { agent: string; count: number; runIds: string[] } | null;
  toolFailureRatePct: number | null;
  topFailingTool: { tool: string; count: number; runIds: string[] } | null;
  recentFailedRuns: RunSummary[];
  confirmedRootCauses: number;
  suspectedRootCauses: number;
}

export function percentile(sorted: number[], p: number): number | null {
  if (sorted.length === 0) return null;
  if (p >= 95 && sorted.length < 2) return null;
  const idx = Math.ceil((p / 100) * sorted.length) - 1;
  const clamped = Math.max(0, Math.min(sorted.length - 1, idx));
  return Math.round(sorted[clamped]);
}

export function filterRunsByTimeRange(
  runs: RunSummary[],
  range: TimeRangeKey,
  customStart?: string,
  customEnd?: string,
  nowMs = Date.now(),
): RunSummary[] {
  if (range === 'all') return runs;
  if (range === 'custom') {
    const startMs = customStart ? new Date(customStart).getTime() : -Infinity;
    const endMs = customEnd ? new Date(customEnd).getTime() : Infinity;
    return runs.filter((r) => {
      const t = new Date(r.started_at).getTime();
      return t >= startMs && t <= endMs;
    });
  }

  const windowMap: Record<Exclude<TimeRangeKey, 'all' | 'custom'>, number> = {
    '15m': 15 * 60 * 1000,
    '1h': 60 * 60 * 1000,
    '6h': 6 * 60 * 60 * 1000,
    '24h': 24 * 60 * 60 * 1000,
    '7d': 7 * 24 * 60 * 60 * 1000,
  };

  const cutoff = nowMs - windowMap[range];
  return runs.filter((r) => new Date(r.started_at).getTime() >= cutoff);
}

function getBucketKey(iso: string, range: TimeRangeKey): { key: string; label: string } {
  const d = new Date(iso);
  if (range === '7d' || range === 'all') {
    const label = d.toLocaleString([], {
      month: 'short',
      day: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
    });
    return { key: iso, label };
  }
  const label = d.toLocaleTimeString([], {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
  return { key: iso, label };
}

export function buildActivitySeries(
  runs: RunSummary[],
  eventsByRun: Record<string, Event[]>,
  range: TimeRangeKey,
): ActivityPoint[] {
  const sorted = [...runs].sort(
    (a, b) => new Date(a.started_at).getTime() - new Date(b.started_at).getTime(),
  );

  return sorted.map((r) => {
    const { key, label } = getBucketKey(r.started_at, range);
    const events = eventsByRun[r.run_id] ?? [];

    // Aggregate tokens from events if available, otherwise fall back to run.total_tokens
    let inputSum: number | null = null;
    let outputSum: number | null = null;
    for (const ev of events) {
      if (ev.usage?.input_tokens !== null && ev.usage?.input_tokens !== undefined) {
        inputSum = (inputSum ?? 0) + ev.usage.input_tokens;
      }
      if (ev.usage?.output_tokens !== null && ev.usage?.output_tokens !== undefined) {
        outputSum = (outputSum ?? 0) + ev.usage.output_tokens;
      }
    }

    const totalTokens =
      r.total_tokens !== null
        ? r.total_tokens
        : inputSum !== null || outputSum !== null
          ? (inputSum ?? 0) + (outputSum ?? 0)
          : null;

    // Tool latency from tool_call events
    const toolLatencies: number[] = [];
    const agentSet = new Set<string>();
    for (const ev of events) {
      if (ev.agent_name) agentSet.add(ev.agent_name);
      if (ev.event_type === 'tool_call' && ev.started_at && ev.ended_at) {
        const ms = new Date(ev.ended_at).getTime() - new Date(ev.started_at).getTime();
        if (ms >= 0) toolLatencies.push(ms);
      }
    }
    for (const f of r.faults) agentSet.add(f.target_agent);

    const avgToolLatencyMs =
      toolLatencies.length > 0
        ? Math.round(
            toolLatencies.reduce((a, b) => a + b, 0) / toolLatencies.length,
          )
        : null;

    const succeededCount = r.status === 'succeeded' ? 1 : 0;
    const failedCount = r.status === 'failed' ? 1 : 0;
    const runningCount = r.status === 'running' ? 1 : 0;

    return {
      key,
      label,
      timestampIso: r.started_at,
      runCount: 1,
      runIds: [r.run_id],
      agents: Array.from(agentSet),
      avgLatencyMs: r.duration_ms,
      p50LatencyMs: r.duration_ms,
      p95LatencyMs: null, // Single run point cannot produce a P95
      minLatencyMs: r.duration_ms,
      maxLatencyMs: r.duration_ms,
      inputTokens: inputSum,
      outputTokens: outputSum,
      totalTokens,
      tokensPerRun: totalTokens,
      totalCostUsd: r.estimated_cost_usd,
      costPerRunUsd: r.estimated_cost_usd,
      succeededCount,
      failedCount,
      runningCount,
      successRatePct: succeededCount * 100,
      failureRatePct: failedCount * 100,
      avgToolLatencyMs,
    };
  });
}

export function computeLatencySummary(runs: RunSummary[]) {
  const durations = runs
    .map((r) => r.duration_ms)
    .filter((d): d is number => d !== null)
    .sort((a, b) => a - b);

  if (durations.length === 0) {
    return {
      avg: null,
      p50: null,
      p95: null,
      min: null,
      max: null,
      sampleCount: 0,
    };
  }

  const sum = durations.reduce((a, b) => a + b, 0);
  return {
    avg: Math.round(sum / durations.length),
    p50: percentile(durations, 50),
    p95: percentile(durations, 95),
    min: durations[0],
    max: durations[durations.length - 1],
    sampleCount: durations.length,
  };
}

export function computeDistributionAndInsights(
  runs: RunSummary[],
  eventsByRun: Record<string, Event[]>,
): FailureInsightsSummary {
  const totalRuns = runs.length;
  const succeededRuns = runs.filter((r) => r.status === 'succeeded').length;
  const failedRunsList = runs.filter((r) => r.status === 'failed');
  const failedRuns = failedRunsList.length;
  const runningRuns = runs.filter((r) => r.status === 'running').length;

  const successPct =
    totalRuns > 0 ? Math.round((succeededRuns / totalRuns) * 100) : null;
  const failurePct =
    totalRuns > 0 ? Math.round((failedRuns / totalRuns) * 100) : null;

  const categoryMap = new Map<
    string,
    { runIds: Set<string>; source: 'observed' | 'suspected' }
  >();
  const agentMap = new Map<string, Set<string>>();
  const toolFailMap = new Map<string, Set<string>>();

  let totalToolCalls = 0;
  let failedToolCalls = 0;
  let confirmedRootCauses = 0;
  let suspectedRootCauses = 0;

  for (const r of runs) {
    const events = eventsByRun[r.run_id] ?? [];
    for (const ev of events) {
      if (ev.event_type === 'tool_call') {
        totalToolCalls += 1;
        if (ev.status === 'failed') {
          failedToolCalls += 1;
          const toolName = ev.tool_name ?? 'unknown_tool';
          if (!toolFailMap.has(toolName)) toolFailMap.set(toolName, new Set());
          toolFailMap.get(toolName)!.add(r.run_id);
        }
      }
    }

    if (r.root_cause?.confidence === 'confirmed') confirmedRootCauses += 1;
    if (r.root_cause?.confidence === 'suspected') suspectedRootCauses += 1;

    if (r.status === 'failed') {
      if (r.faults.length > 0) {
        for (const f of r.faults) {
          if (!categoryMap.has(f.kind)) {
            categoryMap.set(f.kind, { runIds: new Set(), source: 'observed' });
          }
          categoryMap.get(f.kind)!.runIds.add(r.run_id);

          if (!agentMap.has(f.target_agent)) {
            agentMap.set(f.target_agent, new Set());
          }
          agentMap.get(f.target_agent)!.add(r.run_id);
        }
      } else {
        // Check failed events for observed error types
        const failedEv = events.find((e) => e.status === 'failed');
        const cat = failedEv?.error_type ?? 'execution_failure';
        const src = r.root_cause?.confidence === 'suspected' ? 'suspected' : 'observed';
        if (!categoryMap.has(cat)) {
          categoryMap.set(cat, { runIds: new Set(), source: src });
        }
        categoryMap.get(cat)!.runIds.add(r.run_id);
        if (failedEv?.agent_name) {
          if (!agentMap.has(failedEv.agent_name)) {
            agentMap.set(failedEv.agent_name, new Set());
          }
          agentMap.get(failedEv.agent_name)!.add(r.run_id);
        }
      }
    }
  }

  const categories: FailureCategoryStat[] = Array.from(categoryMap.entries())
    .map(([category, info]) => ({
      category,
      count: info.runIds.size,
      pct: failedRuns > 0 ? Math.round((info.runIds.size / failedRuns) * 100) : 0,
      runIds: Array.from(info.runIds),
      source: info.source,
    }))
    .sort((a, b) => b.count - a.count);

  const topAgentEntry = Array.from(agentMap.entries()).sort(
    (a, b) => b[1].size - a[1].size,
  )[0];

  const topToolEntry = Array.from(toolFailMap.entries()).sort(
    (a, b) => b[1].size - a[1].size,
  )[0];

  return {
    totalRuns,
    succeededRuns,
    failedRuns,
    runningRuns,
    successPct,
    failurePct,
    categories,
    topCategory: categories[0] ?? null,
    topAgent: topAgentEntry
      ? {
          agent: topAgentEntry[0],
          count: topAgentEntry[1].size,
          runIds: Array.from(topAgentEntry[1]),
        }
      : null,
    toolFailureRatePct:
      totalToolCalls > 0 ? Math.round((failedToolCalls / totalToolCalls) * 100) : null,
    topFailingTool: topToolEntry
      ? {
          tool: topToolEntry[0],
          count: topToolEntry[1].size,
          runIds: Array.from(topToolEntry[1]),
        }
      : null,
    recentFailedRuns: failedRunsList.slice(0, 3),
    confirmedRootCauses,
    suspectedRootCauses,
  };
}
