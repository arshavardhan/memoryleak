import { Link, useNavigate } from 'react-router-dom';
import { AlertCircle, ArrowRight, CheckCircle2, ShieldAlert } from 'lucide-react';
import type { Event, RunSummary } from '../../api/contract-types';
import { computeDistributionAndInsights } from './analyticsEngine';
import { Unavailable } from '../../components/Unavailable';
import { Skeleton } from '../../components/Skeleton';

export function DistributionAndInsights({
  runs,
  eventsByRun,
  isLoading,
}: {
  runs: RunSummary[];
  eventsByRun: Record<string, Event[]>;
  isLoading: boolean;
}) {
  const navigate = useNavigate();
  const insights = computeDistributionAndInsights(runs, eventsByRun);

  if (isLoading) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-52 w-full" />
        <Skeleton className="h-56 w-full" />
      </div>
    );
  }

  return (
    <div className="flex flex-col gap-4">
      {/* Success & Failure Distribution */}
      <div className="rounded-lg border border-slate-200 bg-white p-5">
        <div className="flex items-center justify-between">
          <h2 className="font-display text-sm font-semibold text-slate-900">
            Success & failure distribution
          </h2>
          <span className="font-mono text-xs text-slate-500">
            {insights.totalRuns} total
          </span>
        </div>

        {insights.totalRuns === 0 ? (
          <div className="py-8 text-center text-xs text-slate-400">
            No executions recorded yet.
          </div>
        ) : (
          <div className="mt-4 space-y-4">
            {/* Horizontal Stacked Bar */}
            <div className="space-y-2">
              <div className="flex h-3 w-full overflow-hidden rounded-full bg-slate-100">
                {insights.succeededRuns > 0 && (
                  <div
                    style={{
                      width: `${(insights.succeededRuns / insights.totalRuns) * 100}%`,
                    }}
                    title={`Succeeded: ${insights.succeededRuns}`}
                    className="bg-emerald-600 transition-all"
                  />
                )}
                {insights.failedRuns > 0 && (
                  <div
                    style={{
                      width: `${(insights.failedRuns / insights.totalRuns) * 100}%`,
                    }}
                    title={`Failed: ${insights.failedRuns}`}
                    className="bg-[#A8402A] transition-all"
                  />
                )}
                {insights.runningRuns > 0 && (
                  <div
                    style={{
                      width: `${(insights.runningRuns / insights.totalRuns) * 100}%`,
                    }}
                    title={`Running: ${insights.runningRuns}`}
                    className="bg-blue-600 transition-all"
                  />
                )}
              </div>

              <div className="flex items-center justify-between text-xs">
                <span className="inline-flex items-center gap-1.5 text-slate-700">
                  <span className="h-2 w-2 rounded-full bg-emerald-600" />
                  Succeeded:{' '}
                  <strong className="font-mono text-slate-900">
                    {insights.succeededRuns} ({insights.successPct}%)
                  </strong>
                </span>
                <span className="inline-flex items-center gap-1.5 text-slate-700">
                  <span className="h-2 w-2 rounded-full bg-[#A8402A]" />
                  Failed:{' '}
                  <strong className="font-mono text-slate-900">
                    {insights.failedRuns} ({insights.failurePct}%)
                  </strong>
                </span>
              </div>
            </div>

            {/* Clickable Failure Categories */}
            <div className="border-t border-slate-100 pt-3">
              <div className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-slate-500">
                Failure categories
              </div>
              {insights.categories.length === 0 ? (
                <div className="inline-flex items-center gap-1.5 text-xs text-emerald-700">
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  <span>No failures recorded</span>
                </div>
              ) : (
                <div className="space-y-1.5">
                  {insights.categories.map((cat) => (
                    <button
                      key={cat.category}
                      type="button"
                      onClick={() =>
                        navigate(
                          `/runs?status=failed&category=${encodeURIComponent(cat.category)}`,
                        )
                      }
                      className="flex w-full items-center justify-between rounded-md border border-slate-200 bg-slate-50/60 px-3 py-1.5 text-left text-xs transition-colors hover:border-slate-300 hover:bg-slate-100"
                    >
                      <div className="flex items-center gap-2">
                        <span className="font-mono font-medium text-slate-900">
                          {cat.category}
                        </span>
                        <span className="rounded border border-slate-200 bg-white px-1.5 py-0.5 text-[10px] text-slate-500">
                          {cat.source}
                        </span>
                      </div>
                      <span className="font-mono text-slate-700">
                        {cat.count} ({cat.pct}%)
                      </span>
                    </button>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}
      </div>

      {/* Failure Insights */}
      <div className="rounded-lg border border-slate-200 bg-white p-5">
        <div className="flex items-center justify-between">
          <h2 className="font-display text-sm font-semibold text-slate-900">
            Failure insights
          </h2>
          {insights.failedRuns > 0 ? (
            <span className="inline-flex items-center gap-1 rounded-full border border-red-200 bg-red-50 px-2 py-0.5 text-[10px] font-semibold text-[#A8402A]">
              <AlertCircle className="h-3 w-3" />
              {insights.failedRuns} active
            </span>
          ) : (
            <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[10px] font-medium text-emerald-700">
              Healthy
            </span>
          )}
        </div>

        <div className="mt-4 space-y-2.5 text-xs">
          <div className="flex items-center justify-between">
            <span className="text-slate-500">Top observed category</span>
            {insights.topCategory ? (
              <Link
                to={`/runs?status=failed&category=${encodeURIComponent(insights.topCategory.category)}`}
                className="font-mono font-semibold text-[#A8402A] hover:underline"
              >
                {insights.topCategory.category} ({insights.topCategory.count})
              </Link>
            ) : (
              <span className="text-slate-400">None</span>
            )}
          </div>

          <div className="flex items-center justify-between">
            <span className="text-slate-500">Most affected agent</span>
            {insights.topAgent ? (
              <Link
                to={`/runs/${insights.topAgent.runIds[0]}`}
                className="font-mono font-semibold text-slate-900 hover:text-blue-600 hover:underline"
              >
                {insights.topAgent.agent} ({insights.topAgent.count})
              </Link>
            ) : (
              <span className="text-slate-400">None</span>
            )}
          </div>

          <div className="flex items-center justify-between">
            <span className="text-slate-500">Tool failure rate</span>
            <span className="font-mono font-medium text-slate-900">
              {insights.toolFailureRatePct !== null ? (
                `${insights.toolFailureRatePct}%`
              ) : (
                <Unavailable />
              )}
            </span>
          </div>

          <div className="flex items-center justify-between">
            <span className="text-slate-500">Top failing tool</span>
            {insights.topFailingTool ? (
              <Link
                to={`/runs/${insights.topFailingTool.runIds[0]}`}
                className="font-mono font-medium text-[#A8402A] hover:underline"
              >
                {insights.topFailingTool.tool} ({insights.topFailingTool.count})
              </Link>
            ) : (
              <span className="text-slate-400">None</span>
            )}
          </div>

          <div className="border-t border-slate-100 pt-2.5 flex items-center justify-between text-[11px] text-slate-500">
            <span>
              Confirmed: <strong className="text-slate-900">{insights.confirmedRootCauses}</strong> ·
              Suspected: <strong className="text-amber-800">{insights.suspectedRootCauses}</strong>
            </span>
            <Link
              to="/failures"
              className="inline-flex items-center gap-1 font-medium text-blue-600 hover:text-blue-800"
            >
              <ShieldAlert className="h-3 w-3" />
              <span>Investigate</span>
              <ArrowRight className="h-3 w-3" />
            </Link>
          </div>
        </div>
      </div>
    </div>
  );
}
