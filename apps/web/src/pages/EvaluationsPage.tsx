import { Link } from 'react-router-dom';
import { CheckCircle2, AlertCircle } from 'lucide-react';
import { useRuns } from '../hooks/useRuns';
import { StatusPill } from '../components/StatusPill';

export function EvaluationsPage() {
  const { data: runs = [] } = useRuns();

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div>
        <h1 className="font-display text-2xl font-bold text-slate-900">
          Evaluations
        </h1>
        <p className="mt-0.5 text-sm text-slate-500">
          Deterministic validator assertions and structured output checks derived from recorded runs.
        </p>
      </div>

      <div className="overflow-hidden rounded-lg border border-slate-200 bg-white">
        <table className="w-full border-collapse text-left text-xs">
          <thead>
            <tr className="border-b border-slate-200 bg-slate-50 font-medium text-slate-500">
              <th className="px-5 py-3">Run</th>
              <th className="px-4 py-3">Task</th>
              <th className="px-4 py-3">Deterministic Validator</th>
              <th className="px-4 py-3">Structured Output</th>
              <th className="px-4 py-3">Evidence</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-200">
            {runs.map((run) => {
              const passed = run.status === 'succeeded';
              return (
                <tr key={run.run_id} className="hover:bg-slate-50">
                  <td className="px-5 py-3.5 font-mono">
                    <Link
                      to={`/runs/${run.run_id}`}
                      className="text-blue-600 hover:underline"
                    >
                      {run.run_id.slice(0, 8)}
                    </Link>
                  </td>
                  <td className="max-w-xs truncate px-4 py-3.5 font-medium text-slate-900">
                    {run.task}
                  </td>
                  <td className="px-4 py-3.5">
                    {passed ? (
                      <span className="inline-flex items-center gap-1 text-emerald-700 font-medium">
                        <CheckCircle2 className="h-3.5 w-3.5" /> Passed
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1 text-[#A8402A] font-medium">
                        <AlertCircle className="h-3.5 w-3.5" /> Failed
                      </span>
                    )}
                  </td>
                  <td className="px-4 py-3.5">
                    <StatusPill status={run.status} />
                  </td>
                  <td className="max-w-sm truncate px-4 py-3.5 text-slate-600">
                    {run.root_cause?.reason ?? 'No failure evidence recorded.'}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
