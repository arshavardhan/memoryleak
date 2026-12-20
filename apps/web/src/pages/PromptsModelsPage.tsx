import { useRuns } from '../hooks/useRuns';
import { formatCost, formatTokens } from '../utils/format';
import { Unavailable } from '../components/Unavailable';

export function PromptsModelsPage() {
  const { data: runs = [] } = useRuns();

  const totalTokens = runs.reduce((acc, r) => acc + (r.total_tokens ?? 0), 0);
  const totalCost = runs.reduce(
    (acc, r) => acc + (r.estimated_cost_usd ?? 0),
    0,
  );

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div>
        <h1 className="font-display text-2xl font-bold text-slate-900">
          Prompts & Models
        </h1>
        <p className="mt-0.5 text-sm text-slate-500">
          Active model configuration, token accounting, and pricing version metadata.
        </p>
      </div>

      <div className="overflow-hidden rounded-lg border border-slate-200 bg-white">
        <table className="w-full border-collapse text-left text-xs">
          <thead>
            <tr className="border-b border-slate-200 bg-slate-50 font-medium text-slate-500">
              <th className="px-5 py-3">Model</th>
              <th className="px-4 py-3">Role</th>
              <th className="px-4 py-3">Pricing Version</th>
              <th className="px-4 py-3">Recorded Tokens</th>
              <th className="px-4 py-3">Estimated Cost</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-200">
            <tr className="hover:bg-slate-50">
              <td className="px-5 py-3.5 font-mono font-semibold text-slate-900">
                gpt-4o-mini
              </td>
              <td className="px-4 py-3.5 text-slate-600">
                Planner, Research, Analysis
              </td>
              <td className="px-4 py-3.5 font-mono text-slate-600">
                openai-2026-10
              </td>
              <td className="px-4 py-3.5 font-mono text-slate-900">
                {totalTokens > 0 ? formatTokens(totalTokens) : <Unavailable />}
              </td>
              <td className="px-4 py-3.5 font-mono text-slate-900">
                {totalCost > 0 ? formatCost(totalCost) : <Unavailable />}
              </td>
            </tr>
            <tr className="hover:bg-slate-50">
              <td className="px-5 py-3.5 font-mono font-semibold text-slate-900">
                text-embedding-3-small
              </td>
              <td className="px-4 py-3.5 text-slate-600">
                Memory Engine (1536 dims)
              </td>
              <td className="px-4 py-3.5 font-mono text-slate-600">
                openai-2026-10
              </td>
              <td className="px-4 py-3.5 font-mono text-slate-500">
                <Unavailable />
              </td>
              <td className="px-4 py-3.5 font-mono text-slate-500">
                <Unavailable />
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>
  );
}
