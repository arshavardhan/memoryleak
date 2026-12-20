import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Radio, ArrowRight } from 'lucide-react';
import { useRuns } from '../hooks/useRuns';
import { useRunEvents } from '../hooks/useRunEvents';
import { useRunSocket } from '../hooks/useRunSocket';
import { StatusPill } from '../components/StatusPill';
import { formatTime } from '../utils/format';

export function LiveTracesPage() {
  const { data: runs = [] } = useRuns();
  const [selectedRunId, setSelectedRunId] = useState<string | undefined>(
    undefined,
  );
  const activeRunId = selectedRunId ?? runs[0]?.run_id;
  const { data: events = [] } = useRunEvents(activeRunId);
  const socketState = useRunSocket(activeRunId, Boolean(activeRunId));

  return (
    <div className="mx-auto max-w-7xl space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="font-display text-2xl font-bold text-slate-900">
            Live Traces
          </h1>
          <p className="mt-0.5 text-sm text-slate-500">
            Real-time WebSocket event stream tailing SQLite WAL with automatic sequence backfill.
          </p>
        </div>

        <div className="flex items-center gap-3">
          <select
            aria-label="Select run stream"
            value={activeRunId ?? ''}
            onChange={(e) => setSelectedRunId(e.target.value)}
            className="h-8 rounded-md border border-slate-200 bg-white px-3 text-xs text-slate-800"
          >
            {runs.map((r) => (
              <option key={r.run_id} value={r.run_id}>
                {r.run_id.slice(0, 8)} — {r.task.slice(0, 48)}
              </option>
            ))}
          </select>

          <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-xs font-medium text-emerald-700">
            <Radio className="h-3 w-3" />
            <span className="capitalize">{socketState}</span>
          </span>
        </div>
      </div>

      <div className="overflow-hidden rounded-lg border border-slate-200 bg-white">
        <div className="flex items-center justify-between border-b border-slate-200 bg-slate-50 px-4 py-2.5 text-xs">
          <span className="font-mono font-semibold text-slate-700">
            Stream: /ws/runs/{activeRunId?.slice(0, 8) ?? '—'}
          </span>
          {activeRunId && (
            <Link
              to={`/runs/${activeRunId}`}
              className="inline-flex items-center gap-1 font-medium text-blue-600 hover:text-blue-800"
            >
              Open full run inspector <ArrowRight className="h-3 w-3" />
            </Link>
          )}
        </div>

        <div className="divide-y divide-slate-100">
          {events.map((ev) => (
            <div
              key={ev.event_id}
              className="flex items-center justify-between px-4 py-2.5 text-xs hover:bg-slate-50"
            >
              <div className="flex items-center gap-3">
                <span className="w-8 font-mono text-slate-400">
                  #{ev.sequence}
                </span>
                <span className="w-36 font-mono font-semibold text-slate-900">
                  {ev.event_type}
                </span>
                <StatusPill status={ev.status} />
                <span className="text-slate-600">
                  {ev.agent_name ?? 'system'}
                </span>
                {ev.error_message && (
                  <span className="text-[#A8402A]">{ev.error_message}</span>
                )}
              </div>
              <span className="font-mono text-[11px] text-slate-400">
                {formatTime(ev.started_at)}
              </span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
