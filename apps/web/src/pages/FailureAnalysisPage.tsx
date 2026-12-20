import { Link } from 'react-router-dom';
import { ArrowRight, ShieldAlert } from 'lucide-react';
import { useRuns } from '../hooks/useRuns';
import { ConfidenceBadge } from '../components/ConfidenceBadge';
import { StatusPill } from '../components/StatusPill';
import { EmptyState } from '../components/EmptyState';

export function FailureAnalysisPage() {
  const { data: runs = [] } = useRuns();
  const failedRuns = runs.filter((r) => r.status === 'failed');

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div>
        <h1 className="font-display text-2xl font-bold text-slate-900">
          Failure Analysis
        </h1>
        <p className="mt-0.5 text-sm text-slate-500">
          Deterministic root-cause investigations separating observed evidence from hypotheses.
        </p>
      </div>

      {failedRuns.length === 0 ? (
        <EmptyState
          icon={<ShieldAlert className="h-8 w-8" />}
          title="No failed runs recorded"
          description="Inject a fault or run a failing agent workflow to inspect root-cause evidence."
        />
      ) : (
        <div className="space-y-4">
          {failedRuns.map((run) => (
            <div
              key={run.run_id}
              className="rounded-lg border border-slate-200 bg-white p-5"
            >
              <div className="flex flex-wrap items-start justify-between gap-4">
                <div className="space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <StatusPill status={run.status} />
                    {run.root_cause && (
                      <ConfidenceBadge confidence={run.root_cause.confidence} />
                    )}
                    <span className="font-mono text-xs text-slate-500">
                      {run.run_id.slice(0, 8)}
                    </span>
                  </div>
                  <h2 className="font-display text-base font-semibold text-slate-900">
                    {run.task}
                  </h2>
                </div>

                <Link
                  to={`/runs/${run.run_id}`}
                  className="inline-flex items-center gap-1.5 rounded-md bg-slate-900 px-3.5 py-2 text-xs font-medium text-white hover:bg-slate-800"
                >
                  <span>Investigate run</span>
                  <ArrowRight className="h-3.5 w-3.5" />
                </Link>
              </div>

              {run.root_cause && (
                <div className="mt-4 grid grid-cols-1 gap-4 border-t border-slate-200 pt-4 md:grid-cols-2">
                  <div className="rounded-md border border-slate-200 bg-slate-50/70 p-3.5">
                    <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                      Deterministic diagnosis
                    </div>
                    <p className="mt-1.5 text-xs text-slate-800">
                      {run.root_cause.reason}
                    </p>
                  </div>

                  <div className="rounded-md border border-slate-200 bg-slate-50/70 p-3.5">
                    <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                      Observed evidence ({run.root_cause.evidence.length})
                    </div>
                    <ul className="mt-1.5 list-disc space-y-1 pl-4 text-xs text-slate-700">
                      {run.root_cause.evidence.map((ev, idx) => (
                        <li key={idx}>{ev}</li>
                      ))}
                    </ul>
                  </div>
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
