import { useMemo, useState } from 'react';
import { Search } from 'lucide-react';
import type { Event, EventType } from '../../api/contract-types';
import { StatusPill } from '../../components/StatusPill';
import { InjectedBadge } from '../../components/InjectedBadge';
import { formatDuration, formatTime } from '../../utils/format';

export function ExecutionTimeline({
  events,
  selectedEventId,
  onSelectEvent,
}: {
  events: Event[];
  selectedEventId: string | null;
  onSelectEvent: (eventId: string) => void;
}) {
  const [typeFilter, setTypeFilter] = useState<string>('all');
  const [query, setQuery] = useState('');

  const eventTypes = useMemo(() => {
    const set = new Set<EventType>();
    for (const e of events) set.add(e.event_type);
    return Array.from(set);
  }, [events]);

  const filtered = useMemo(() => {
    return events.filter((e) => {
      if (typeFilter !== 'all' && e.event_type !== typeFilter) return false;
      if (query.trim()) {
        const q = query.toLowerCase();
        const hay = `${e.event_type} ${e.agent_name ?? ''} ${e.tool_name ?? ''} ${e.error_message ?? ''}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [events, typeFilter, query]);

  return (
    <div className="flex h-[560px] flex-col overflow-hidden rounded-lg border border-slate-200 bg-white">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-50/70 px-4 py-2.5">
        <div className="flex items-center gap-2">
          <select
            aria-label="Filter event type"
            value={typeFilter}
            onChange={(e) => setTypeFilter(e.target.value)}
            className="h-7 rounded border border-slate-200 bg-white px-2 text-xs text-slate-700 focus:border-blue-600 focus:outline-none"
          >
            <option value="all">All event types ({events.length})</option>
            {eventTypes.map((t) => (
              <option key={t} value={t}>
                {t}
              </option>
            ))}
          </select>
        </div>

        <div className="relative">
          <Search
            className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400"
            aria-hidden="true"
          />
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Search timeline…"
            aria-label="Search timeline events"
            className="h-7 w-48 rounded border border-slate-200 bg-white pl-8 pr-2.5 text-xs text-slate-800 placeholder:text-slate-400 focus:border-blue-600 focus:outline-none"
          />
        </div>
      </div>

      <div className="flex-1 divide-y divide-slate-100 overflow-y-auto">
        {filtered.map((ev) => {
          const isSelected = ev.event_id === selectedEventId;
          const durationMs =
            ev.started_at && ev.ended_at
              ? Math.max(
                  0,
                  new Date(ev.ended_at).getTime() -
                    new Date(ev.started_at).getTime(),
                )
              : null;

          return (
            <button
              key={ev.event_id}
              type="button"
              onClick={() => onSelectEvent(ev.event_id)}
              className={`flex w-full items-center justify-between gap-4 px-4 py-3 text-left transition-colors ${
                isSelected
                  ? 'bg-blue-50/60 border-l-2 border-l-blue-600'
                  : 'hover:bg-slate-50'
              }`}
            >
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono text-xs font-semibold text-slate-500">
                    #{ev.sequence ?? '—'}
                  </span>
                  <span className="font-mono text-xs font-semibold text-slate-900">
                    {ev.event_type}
                  </span>
                  <StatusPill status={ev.status} />
                  {ev.is_injected && <InjectedBadge />}
                </div>
                <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-slate-500">
                  <span>Agent: {ev.agent_name ?? 'system'}</span>
                  {ev.tool_name && <span>· Tool: {ev.tool_name}</span>}
                  {ev.error_message && (
                    <span className="truncate text-[#A8402A]">
                      · {ev.error_message}
                    </span>
                  )}
                </div>
              </div>

              <div className="shrink-0 text-right font-mono text-[11px] text-slate-500">
                <div>{formatTime(ev.started_at)}</div>
                <div className="text-slate-400">
                  {formatDuration(durationMs) ?? '—'}
                </div>
              </div>
            </button>
          );
        })}

        {filtered.length === 0 && (
          <div className="py-12 text-center text-xs text-slate-500">
            No timeline events match the current filter.
          </div>
        )}
      </div>
    </div>
  );
}
