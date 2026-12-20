import { useState } from 'react';
import { Link } from 'react-router-dom';
import { ChevronDown, ChevronRight, Flag } from 'lucide-react';
import type { Event } from '../../api/contract-types';
import { JsonView } from '../../components/JsonView';
import { Unavailable } from '../../components/Unavailable';
import { useToast } from '../../components/Toast';
import { useFlagEvent } from '../../hooks/useRunEvents';
import { formatDuration, formatTime } from '../../utils/format';

export function EventInspector({
  event,
  allEvents,
  onSelectEvent,
}: {
  event: Event | null;
  allEvents: Event[];
  onSelectEvent: (eventId: string) => void;
}) {
  const { notify } = useToast();
  const [payloadOpen, setPayloadOpen] = useState(false);
  const [flagOpen, setFlagOpen] = useState(false);
  const [flagReason, setFlagReason] = useState('');

  const flagMutation = useFlagEvent(event?.run_id ?? '');

  if (!event) {
    return (
      <div className="flex h-[480px] flex-col items-center justify-center rounded-xl border border-slate-200 bg-white p-6 text-center">
        <p className="text-sm font-medium text-slate-700">No event selected</p>
        <p className="mt-1 text-xs text-slate-500">
          Click any node in the execution graph to inspect its metadata, memory diff, and payload.
        </p>
      </div>
    );
  }

  const durationMs =
    event.started_at && event.ended_at
      ? Math.max(
          0,
          new Date(event.ended_at).getTime() - new Date(event.started_at).getTime(),
        )
      : null;

  const factKey =
    (event.metadata?.fact_key as string | undefined) ??
    (event.output_payload?.fact_key as string | undefined) ??
    (event.input_payload?.fact_key as string | undefined);

  const originalVal = event.metadata?.original_value as string | undefined;
  const injectedVal = event.metadata?.injected_value as string | undefined;

  const parentEvent = allEvents.find((e) => e.event_id === event.parent_event_id);
  const consumedBy = allEvents.filter((e) =>
    e.caused_by_event_ids.includes(event.event_id),
  );

  const totalSteps = allEvents.length;
  const stepNum = event.sequence ?? 1;

  const handleFlagSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!flagReason.trim()) return;
    await flagMutation.mutateAsync({
      eventId: event.event_id,
      reason: flagReason.trim(),
    });
    notify(`Flagged step #${stepNum}`, 'success');
    setFlagReason('');
    setFlagOpen(false);
  };

  return (
    <div className="flex h-[480px] flex-col overflow-hidden rounded-xl border border-slate-200 bg-white">
      {/* Header */}
      <div className="flex items-center justify-between border-b border-slate-200 px-4 py-2.5">
        <h2 className="font-display text-sm font-semibold text-[#17202C]">
          Event Inspector
        </h2>
        <span className="font-mono text-[11px] text-slate-500">
          Step {String(stepNum).padStart(2, '0')} of{' '}
          {String(totalSteps).padStart(2, '0')}
        </span>
      </div>

      {/* Scrollable Body */}
      <div className="flex-1 space-y-4 overflow-y-auto px-4 py-3.5 text-xs">
        {/* Title + Badges */}
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="font-mono text-sm font-bold text-[#17202C]">
            {event.event_type}
          </span>
          <div className="flex items-center gap-1.5">
            {event.is_injected && (
              <span className="rounded bg-amber-50 px-2 py-0.5 text-[11px] font-semibold text-amber-800">
                Injected
              </span>
            )}
            <span
              className={`rounded px-2 py-0.5 text-[11px] font-semibold capitalize ${
                event.status === 'failed'
                  ? 'bg-red-50 text-[#B43C28]'
                  : event.status === 'succeeded'
                    ? 'bg-emerald-50 text-emerald-700'
                    : event.status === 'flagged'
                      ? 'bg-amber-50 text-amber-800'
                      : 'bg-blue-50 text-blue-700'
              }`}
            >
              {event.status}
            </span>
          </div>
        </div>

        {/* Key-Value Details */}
        <div className="space-y-1.5 border-t border-slate-100 pt-3">
          <div className="grid grid-cols-3 gap-2">
            <span className="text-slate-500">Agent</span>
            <span className="col-span-2 font-medium capitalize text-[#17202C]">
              {event.agent_name ?? 'system'}
            </span>
          </div>
          <div className="grid grid-cols-3 gap-2">
            <span className="text-slate-500">Sequence</span>
            <span className="col-span-2 font-mono text-[#17202C]">
              {String(stepNum).padStart(2, '0')}
            </span>
          </div>
          <div className="grid grid-cols-3 gap-2">
            <span className="text-slate-500">Event type</span>
            <span className="col-span-2 text-[#17202C]">
              {event.event_type.replace('_', ' ')}
            </span>
          </div>
          <div className="grid grid-cols-3 gap-2">
            <span className="text-slate-500">Duration</span>
            <span className="col-span-2 font-mono text-[#17202C]">
              {formatDuration(durationMs) ?? <Unavailable />}
            </span>
          </div>
          <div className="grid grid-cols-3 gap-2">
            <span className="text-slate-500">Timestamp</span>
            <span className="col-span-2 font-mono text-slate-700">
              {formatTime(event.started_at)}
            </span>
          </div>
        </div>

        {/* Memory Information (if applicable) */}
        {(factKey || originalVal || injectedVal) && (
          <div className="space-y-1.5 border-t border-slate-100 pt-3">
            <div className="font-semibold text-[#17202C]">
              Memory information
            </div>
            {factKey && (
              <div className="grid grid-cols-3 gap-2">
                <span className="text-slate-500">Fact key</span>
                <span className="col-span-2 font-mono text-[#17202C]">
                  {factKey}
                </span>
              </div>
            )}
            {originalVal && (
              <div className="grid grid-cols-3 gap-2">
                <span className="text-slate-500">Original value</span>
                <span className="col-span-2 font-mono text-slate-800">
                  {originalVal}
                </span>
              </div>
            )}
            {injectedVal && (
              <div className="grid grid-cols-3 gap-2">
                <span className="text-slate-500">Injected value</span>
                <span className="col-span-2">
                  <span className="inline-block rounded bg-red-50 px-1.5 py-0.5 font-mono font-medium text-[#B43C28]">
                    {injectedVal}
                  </span>
                </span>
              </div>
            )}
          </div>
        )}

        {/* Error Info (if failed) */}
        {(event.error_type || event.error_message) && (
          <div className="rounded-lg border border-red-200 bg-red-50/70 p-2.5 text-[#B43C28]">
            <div className="font-mono font-semibold">
              {event.error_type ?? 'Error'}
            </div>
            <div className="mt-0.5">{event.error_message}</div>
          </div>
        )}

        {/* Relationships */}
        <div className="space-y-1.5 border-t border-slate-100 pt-3">
          <div className="font-semibold text-[#17202C]">Relationships</div>
          <div className="grid grid-cols-3 gap-2">
            <span className="text-slate-500">Parent event</span>
            <div className="col-span-2">
              {parentEvent ? (
                <button
                  type="button"
                  onClick={() => onSelectEvent(parentEvent.event_id)}
                  className="font-medium text-[#17202C] hover:text-blue-600"
                >
                  {parentEvent.agent_name ?? parentEvent.event_type} #{parentEvent.sequence} →
                </button>
              ) : (
                <span className="text-slate-400">None</span>
              )}
            </div>
          </div>
          <div className="grid grid-cols-3 gap-2">
            <span className="text-slate-500">Consumed by</span>
            <div className="col-span-2 flex flex-col gap-0.5">
              {consumedBy.length > 0 ? (
                consumedBy.map((ce) => (
                  <button
                    key={ce.event_id}
                    type="button"
                    onClick={() => onSelectEvent(ce.event_id)}
                    className="text-left font-medium text-[#17202C] hover:text-blue-600"
                  >
                    {ce.agent_name ?? ce.event_type} #{ce.sequence} →
                  </button>
                ))
              ) : (
                <span className="text-slate-400">None</span>
              )}
            </div>
          </div>
        </div>

        {/* Collapsible Payload */}
        <div className="space-y-2 border-t border-slate-100 pt-3">
          <button
            type="button"
            onClick={() => setPayloadOpen((v) => !v)}
            className="flex w-full items-center justify-between text-left font-semibold text-[#17202C]"
          >
            <span className="inline-flex items-center gap-1">
              {payloadOpen ? (
                <ChevronDown className="h-3.5 w-3.5" />
              ) : (
                <ChevronRight className="h-3.5 w-3.5" />
              )}
              <span>Payload</span>
            </span>
            <span className="font-mono text-[10px] font-normal text-slate-400">
              input_payload · output_payload
            </span>
          </button>

          {payloadOpen && (
            <div className="space-y-2">
              <JsonView data={event.input_payload} title="input_payload" />
              <JsonView data={event.output_payload} title="output_payload" />
            </div>
          )}
        </div>

        {flagOpen && (
          <form
            onSubmit={handleFlagSubmit}
            className="space-y-2 rounded-lg border border-amber-200 bg-amber-50/70 p-3"
          >
            <input
              type="text"
              value={flagReason}
              onChange={(e) => setFlagReason(e.target.value)}
              placeholder="Reason for flagging this step…"
              className="w-full rounded border border-slate-200 bg-white px-2.5 py-1.5 text-xs focus:outline-none"
            />
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setFlagOpen(false)}
                className="rounded border border-slate-200 bg-white px-2.5 py-1 text-xs"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={flagMutation.isPending || !flagReason.trim()}
                className="rounded bg-[#17202C] px-2.5 py-1 text-xs font-medium text-white disabled:opacity-50"
              >
                Save flag
              </button>
            </div>
          </form>
        )}
      </div>

      {/* Footer Buttons */}
      <div className="flex items-center justify-between gap-2 border-t border-slate-200 bg-white px-4 py-2.5">
        <button
          type="button"
          onClick={() => setFlagOpen((v) => !v)}
          className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-[#17202C] hover:bg-slate-50"
        >
          <Flag className="h-3.5 w-3.5 text-slate-600" />
          <span>Flag as incorrect</span>
        </button>

        <Link
          to="/memory"
          className="rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-[#17202C] hover:bg-slate-50"
        >
          View in memory ledger
        </Link>
      </div>
    </div>
  );
}
