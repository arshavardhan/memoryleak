import { useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { GitCompare } from 'lucide-react';
import { useRuns } from '../hooks/useRuns';
import { useRunEvents } from '../hooks/useRunEvents';
import { StatusPill } from '../components/StatusPill';
import { Unavailable } from '../components/Unavailable';
import { JsonView } from '../components/JsonView';
import { formatCost, formatDuration, formatTokens } from '../utils/format';

export function RunComparisonPage() {
  const [searchParams] = useSearchParams();
  const { data: runs = [] } = useRuns();

  const defaultBase = runs[1]?.run_id ?? runs[0]?.run_id ?? '';
  const defaultTarget = searchParams.get('target') ?? runs[0]?.run_id ?? '';

  const [baseId, setBaseId] = useState(defaultBase);
  const [targetId, setTargetId] = useState(defaultTarget);

  const baseRun = runs.find((r) => r.run_id === baseId) ?? runs[1] ?? runs[0];
  const targetRun = runs.find((r) => r.run_id === targetId) ?? runs[0];

  const { data: baseEvents = [] } = useRunEvents(baseRun?.run_id);
  const { data: targetEvents = [] } = useRunEvents(targetRun?.run_id);

  const maxSteps = Math.max(baseEvents.length, targetEvents.length);

  return (
    <div className="mx-auto max-w-7xl space-y-6">
      <div>
        <h1 className="font-display text-2xl font-bold text-slate-900">
          Run Comparison
        </h1>
        <p className="mt-0.5 text-sm text-slate-500">
          Side-by-side diff of execution paths, outputs, token usage, latency, and divergence points.
        </p>
      </div>

      {/* Run Selectors */}
      <div className="grid grid-cols-1 gap-4 rounded-lg border border-slate-200 bg-slate-50/70 p-4 md:grid-cols-2">
        <div>
          <label
            htmlFor="base-run"
            className="block text-xs font-semibold text-slate-700"
          >
            Baseline Run (A)
          </label>
          <select
            id="base-run"
            value={baseRun?.run_id ?? ''}
            onChange={(e) => setBaseId(e.target.value)}
            className="mt-1.5 h-9 w-full rounded-md border border-slate-200 bg-white px-3 text-xs text-slate-800"
          >
            {runs.map((r) => (
              <option key={r.run_id} value={r.run_id}>
                {r.run_id.slice(0, 8)} ({r.status}) — {r.task.slice(0, 44)}
              </option>
            ))}
          </select>
        </div>

        <div>
          <label
            htmlFor="target-run"
            className="block text-xs font-semibold text-slate-700"
          >
            Comparison Run (B)
          </label>
          <select
            id="target-run"
            value={targetRun?.run_id ?? ''}
            onChange={(e) => setTargetId(e.target.value)}
            className="mt-1.5 h-9 w-full rounded-md border border-slate-200 bg-white px-3 text-xs text-slate-800"
          >
            {runs.map((r) => (
              <option key={r.run_id} value={r.run_id}>
                {r.run_id.slice(0, 8)} ({r.status}) — {r.task.slice(0, 44)}
              </option>
            ))}
          </select>
        </div>
      </div>

      {/* Summary Diff */}
      {baseRun && targetRun && (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {[
            { label: 'Run A (Baseline)', run: baseRun },
            { label: 'Run B (Target)', run: targetRun },
          ].map(({ label, run }) => (
            <div
              key={label}
              className="rounded-lg border border-slate-200 bg-white p-4 space-y-2.5"
            >
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold text-slate-900">
                  {label} · {run.run_id.slice(0, 8)}
                </span>
                <StatusPill status={run.status} />
              </div>
              <div className="grid grid-cols-3 gap-2 text-xs">
                <div>
                  <span className="text-slate-500">Duration:</span>{' '}
                  <span className="font-mono font-medium">
                    {formatDuration(run.duration_ms) ?? <Unavailable />}
                  </span>
                </div>
                <div>
                  <span className="text-slate-500">Tokens:</span>{' '}
                  <span className="font-mono font-medium">
                    {formatTokens(run.total_tokens) ?? <Unavailable />}
                  </span>
                </div>
                <div>
                  <span className="text-slate-500">Cost:</span>{' '}
                  <span className="font-mono font-medium">
                    {formatCost(run.estimated_cost_usd) ?? <Unavailable />}
                  </span>
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      {/* Step-by-step alignment */}
      <div className="space-y-3">
        <div className="flex items-center gap-2 text-sm font-semibold text-slate-900">
          <GitCompare className="h-4 w-4 text-slate-500" />
          <span>Step-by-step execution diff</span>
        </div>

        {Array.from({ length: maxSteps }).map((_, idx) => {
          const evA = baseEvents[idx];
          const evB = targetEvents[idx];
          const diverged =
            evA?.event_type !== evB?.event_type ||
            evA?.status !== evB?.status ||
            JSON.stringify(evA?.output_payload) !==
              JSON.stringify(evB?.output_payload);

          return (
            <div
              key={idx}
              className={`rounded-lg border p-4 ${
                diverged
                  ? 'border-amber-300 bg-amber-50/20'
                  : 'border-slate-200 bg-white'
              }`}
            >
              <div className="mb-3 flex items-center justify-between text-xs">
                <span className="font-mono font-semibold text-slate-700">
                  Sequence #{idx + 1}
                </span>
                {diverged ? (
                  <span className="rounded border border-amber-200 bg-amber-50 px-2 py-0.5 text-[11px] font-medium text-amber-800">
                    Diverged
                  </span>
                ) : (
                  <span className="rounded border border-slate-200 bg-slate-50 px-2 py-0.5 text-[11px] text-slate-500">
                    Identical
                  </span>
                )}
              </div>

              <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                <div className="space-y-2">
                  {evA ? (
                    <>
                      <div className="flex items-center gap-2 text-xs">
                        <span className="font-mono font-semibold text-slate-900">
                          {evA.event_type}
                        </span>
                        <StatusPill status={evA.status} />
                      </div>
                      <JsonView data={evA.output_payload} maxChars={300} />
                    </>
                  ) : (
                    <div className="rounded border border-dashed border-slate-200 p-4 text-center text-xs text-slate-400">
                      Step absent in Run A
                    </div>
                  )}
                </div>

                <div className="space-y-2">
                  {evB ? (
                    <>
                      <div className="flex items-center gap-2 text-xs">
                        <span className="font-mono font-semibold text-slate-900">
                          {evB.event_type}
                        </span>
                        <StatusPill status={evB.status} />
                      </div>
                      <JsonView data={evB.output_payload} maxChars={300} />
                    </>
                  ) : (
                    <div className="rounded border border-dashed border-slate-200 p-4 text-center text-xs text-slate-400">
                      Step absent in Run B
                    </div>
                  )}
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
