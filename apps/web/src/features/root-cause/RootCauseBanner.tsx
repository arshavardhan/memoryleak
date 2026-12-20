import { Crosshair } from 'lucide-react';
import type { RootCauseReport } from '../../api/contract-types';
import { ConfidenceBadge } from '../../components/ConfidenceBadge';

export function RootCauseBanner({
  report,
  onSelectRootCause,
}: {
  report: RootCauseReport | null | undefined;
  onSelectRootCause: (eventId: string) => void;
}) {
  if (!report || report.confidence === 'none') {
    return (
      <div className="flex items-center justify-between rounded-lg border border-slate-200 bg-white px-5 py-3.5">
        <div className="flex items-center gap-3">
          <ConfidenceBadge confidence="none" />
          <span className="text-sm text-slate-600">
            No failure evidence recorded.
          </span>
        </div>
      </div>
    );
  }

  return (
    <div className="rounded-lg border border-red-200 bg-red-50/40 p-5">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="space-y-2">
          <div className="flex flex-wrap items-center gap-2.5">
            <ConfidenceBadge confidence={report.confidence} />
            <span className="text-xs font-medium text-slate-600">
              {report.affected_event_ids.length} affected{' '}
              {report.affected_event_ids.length === 1 ? 'step' : 'steps'}
            </span>
          </div>

          <p className="text-sm font-medium text-slate-900">{report.reason}</p>

          {report.evidence.length > 0 && (
            <ul className="list-disc space-y-1 pl-5 text-xs text-slate-700">
              {report.evidence.map((item, idx) => (
                <li key={idx}>{item}</li>
              ))}
            </ul>
          )}
        </div>

        {report.root_cause_event_id && (
          <button
            type="button"
            onClick={() => onSelectRootCause(report.root_cause_event_id!)}
            className="inline-flex shrink-0 items-center gap-1.5 rounded-md bg-[#A8402A] px-3.5 py-2 text-xs font-medium text-white hover:bg-[#8F3522]"
          >
            <Crosshair className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Show root cause</span>
          </button>
        )}
      </div>
    </div>
  );
}
