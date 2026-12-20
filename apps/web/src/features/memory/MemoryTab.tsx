import type { Event } from '../../api/contract-types';
import { InjectedBadge } from '../../components/InjectedBadge';
import { EmptyState } from '../../components/EmptyState';

export function MemoryTab({
  events,
  isSandbox,
  runId,
  onSelectEvent,
}: {
  events: Event[];
  isSandbox: boolean;
  runId: string;
  onSelectEvent: (eventId: string) => void;
}) {
  const memoryEvents = events.filter(
    (e) => e.event_type === 'memory_save' || e.event_type === 'memory_search',
  );

  if (memoryEvents.length === 0) {
    return (
      <EmptyState
        title="No memory activity recorded"
        description="Memory saves and hybrid searches from agents will appear here in chronological order."
      />
    );
  }

  const defaultScope = isSandbox ? `sandbox-${runId.slice(0, 8)}` : 'baseline';

  return (
    <div className="space-y-3">
      {memoryEvents.map((ev) => {
        const isSave = ev.event_type === 'memory_save';
        const factKey =
          (ev.metadata?.fact_key as string | undefined) ??
          (ev.input_payload?.fact_key as string | undefined) ??
          '—';
        const version =
          (ev.metadata?.version as number | undefined) ??
          (ev.output_payload?.version as number | undefined);
        const scope =
          (ev.metadata?.scope as string | undefined) ?? defaultScope;

        const searchHits = (
          ev.output_payload?.hits as
            | Array<{ fact_key?: string; version?: number; content?: string; score?: number }>
            | undefined
        ) ?? [];

        return (
          <button
            key={ev.event_id}
            type="button"
            onClick={() => onSelectEvent(ev.event_id)}
            className="w-full rounded-lg border border-slate-200 bg-white p-4 text-left transition-colors hover:border-slate-300 hover:bg-slate-50"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <span className="font-mono text-xs font-semibold text-slate-900">
                  #{ev.sequence} · {isSave ? 'MEMORY SAVE' : 'MEMORY SEARCH'}
                </span>
                <span className="rounded border border-slate-200 bg-slate-50 px-2 py-0.5 font-mono text-[11px] text-slate-600">
                  {scope}
                </span>
                {ev.is_injected && <InjectedBadge />}
              </div>

              <span className="text-xs text-slate-500">
                Agent: <span className="font-medium text-slate-800">{ev.agent_name ?? 'system'}</span>
              </span>
            </div>

            {isSave ? (
              <div className="mt-2 space-y-1 text-xs">
                <div className="font-mono text-slate-700">
                  Key: <span className="font-semibold text-slate-900">{factKey}</span>
                  {version !== undefined && (
                    <span className="ml-2 text-slate-500">v{version}</span>
                  )}
                </div>
                <div className="text-slate-700">
                  {(ev.output_payload?.content as string | undefined) ??
                    (ev.input_payload?.content as string | undefined) ??
                    '—'}
                </div>
              </div>
            ) : (
              <div className="mt-2 space-y-1.5 text-xs">
                <div className="text-slate-600">
                  Query:{' '}
                  <span className="font-mono text-slate-900">
                    {(ev.input_payload?.query as string | undefined) ?? '—'}
                  </span>
                </div>
                {searchHits.length > 0 && (
                  <div className="space-y-1 rounded border border-slate-200 bg-slate-50 p-2">
                    {searchHits.map((hit, idx) => (
                      <div key={idx} className="font-mono text-[11px] text-slate-700">
                        Returned <span className="font-semibold">{hit.fact_key}</span>
                        {hit.version !== undefined ? ` v${hit.version}` : ''}:{' '}
                        {hit.content}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </button>
        );
      })}
    </div>
  );
}
