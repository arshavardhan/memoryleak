import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import type { RunAnalytics } from '../../api/contract-types';
import { Unavailable } from '../../components/Unavailable';
import { EmptyState } from '../../components/EmptyState';
import { formatCost, formatDuration, formatTokens } from '../../utils/format';

export function AnalyticsTab({
  analytics,
}: {
  analytics: RunAnalytics | undefined;
}) {
  if (!analytics || analytics.per_agent.length === 0) {
    return (
      <EmptyState
        title="No analytics recorded"
        description="Per-agent metrics will appear once events with timing or token usage are recorded."
      />
    );
  }

  const chartData = analytics.per_agent.map((a) => ({
    agent: a.agent_name,
    duration_ms: a.duration_ms ?? 0,
    tokens: (a.input_tokens ?? 0) + (a.output_tokens ?? 0),
    hasDuration: a.duration_ms !== null,
    hasTokens: a.input_tokens !== null || a.output_tokens !== null,
  }));

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-600">
        <div>
          Total duration:{' '}
          <span className="font-mono font-semibold text-slate-900">
            {formatDuration(analytics.duration_ms) ?? <Unavailable />}
          </span>
        </div>
        <div>
          Pricing version:{' '}
          <span className="font-mono font-semibold text-slate-900">
            {analytics.pricing_version ?? <Unavailable />}
          </span>
        </div>
      </div>

      {/* Charts */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="rounded-lg border border-slate-200 bg-white p-4">
          <h3 className="font-display text-xs font-semibold uppercase tracking-wider text-slate-500">
            Duration by agent (ms)
          </h3>
          <div className="mt-3 h-52">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={chartData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                <XAxis dataKey="agent" tick={{ fontSize: 12, fill: '#475569' }} />
                <YAxis tick={{ fontSize: 12, fill: '#475569' }} />
                <Tooltip />
                <Bar dataKey="duration_ms" fill="#0F172A" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="rounded-lg border border-slate-200 bg-white p-4">
          <h3 className="font-display text-xs font-semibold uppercase tracking-wider text-slate-500">
            Tokens by agent
          </h3>
          <div className="mt-3 h-52">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={chartData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                <XAxis dataKey="agent" tick={{ fontSize: 12, fill: '#475569' }} />
                <YAxis tick={{ fontSize: 12, fill: '#475569' }} />
                <Tooltip />
                <Bar dataKey="tokens" fill="#A8402A" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      {/* Per-agent Table */}
      <div className="overflow-hidden rounded-lg border border-slate-200 bg-white">
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-slate-200 bg-slate-50 font-medium text-slate-500">
                <th className="px-4 py-3">Agent</th>
                <th className="px-4 py-3">Duration</th>
                <th className="px-4 py-3">LLM calls</th>
                <th className="px-4 py-3">Tool calls</th>
                <th className="px-4 py-3">Input tokens</th>
                <th className="px-4 py-3">Output tokens</th>
                <th className="px-4 py-3">Estimated cost</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-200">
              {analytics.per_agent.map((row) => (
                <tr key={row.agent_name} className="hover:bg-slate-50">
                  <td className="px-4 py-3 font-medium text-slate-900">
                    {row.agent_name}
                  </td>
                  <td className="px-4 py-3 font-mono text-slate-700">
                    {formatDuration(row.duration_ms) ?? <Unavailable />}
                  </td>
                  <td className="px-4 py-3 font-mono text-slate-700">
                    {row.llm_calls}
                  </td>
                  <td className="px-4 py-3 font-mono text-slate-700">
                    {row.tool_calls}
                  </td>
                  <td className="px-4 py-3 font-mono text-slate-700">
                    {formatTokens(row.input_tokens) ?? <Unavailable />}
                  </td>
                  <td className="px-4 py-3 font-mono text-slate-700">
                    {formatTokens(row.output_tokens) ?? <Unavailable />}
                  </td>
                  <td className="px-4 py-3 font-mono text-slate-700">
                    {formatCost(row.estimated_cost_usd) ?? <Unavailable />}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
