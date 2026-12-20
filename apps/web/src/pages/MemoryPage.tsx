import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowRight, Database, Search } from 'lucide-react';
import { useRuns } from '../hooks/useRuns';
import { useAllRunEvents } from '../hooks/useRunEvents';
import { InjectedBadge } from '../components/InjectedBadge';
import { EmptyState } from '../components/EmptyState';
import { formatRelativeTime } from '../utils/format';

export function MemoryPage() {
  const { data: runs = [] } = useRuns();
  const eventsByRun = useAllRunEvents(runs);
  const [query, setQuery] = useState('');
  const [scopeFilter, setScopeFilter] = useState<'all' | 'baseline' | 'sandbox'>(
    'all',
  );

  const memoryItems = useMemo(() => {
    const items: Array<{
      eventId: string;
      runId: string;
      isSandbox: boolean;
      type: 'memory_save' | 'memory_search';
      agent: string;
      factKey: string;
      version?: number;
      scope: string;
      content: string;
      isInjected: boolean;
      startedAt: string;
    }> = [];

    for (const r of runs) {
      const evts = eventsByRun[r.run_id] ?? [];
      for (const ev of evts) {
        if (ev.event_type !== 'memory_save' && ev.event_type !== 'memory_search') {
          continue;
        }
        const scope =
          (ev.metadata?.scope as string | undefined) ??
          (r.is_sandbox ? `sandbox-${r.run_id.slice(0, 8)}` : 'baseline');

        if (scopeFilter === 'baseline' && r.is_sandbox) continue;
        if (scopeFilter === 'sandbox' && !r.is_sandbox) continue;

        const factKey =
          (ev.metadata?.fact_key as string | undefined) ??
          (ev.input_payload?.fact_key as string | undefined) ??
          (ev.input_payload?.query as string | undefined) ??
          '—';

        const content =
          (ev.output_payload?.content as string | undefined) ??
          (ev.input_payload?.content as string | undefined) ??
          (ev.input_payload?.query as string | undefined) ??
          '—';

        if (query.trim()) {
          const q = query.toLowerCase();
          if (
            !factKey.toLowerCase().includes(q) &&
            !content.toLowerCase().includes(q)
          ) {
            continue;
          }
        }

        items.push({
          eventId: ev.event_id,
          runId: r.run_id,
          isSandbox: r.is_sandbox,
          type: ev.event_type,
          agent: ev.agent_name ?? 'system',
          factKey,
          version: ev.metadata?.version as number | undefined,
          scope,
          content,
          isInjected: ev.is_injected,
          startedAt: ev.started_at,
        });
      }
    }

    return items;
  }, [runs, eventsByRun, query, scopeFilter]);

  return (
    <div className="mx-auto max-w-[1380px] space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="font-display text-2xl font-bold text-[#17202C]">
            Memory Forensics
          </h1>
          <p className="mt-0.5 text-sm text-slate-500">
            Trace every fact write, version, scope isolation, and hybrid search across runs.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <div className="relative">
            <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Filter by fact key or content…"
              className="h-8 w-56 rounded-lg border border-slate-200 bg-white pl-8 pr-3 text-xs text-[#17202C] placeholder:text-slate-400 focus:border-[#17202C] focus:outline-none"
            />
          </div>

          <div className="inline-flex rounded-lg border border-slate-200 bg-white p-0.5 text-xs">
            {(['all', 'baseline', 'sandbox'] as const).map((s) => (
              <button
                key={s}
                type="button"
                onClick={() => setScopeFilter(s)}
                className={`rounded-md px-3 py-1 font-medium capitalize transition-colors ${
                  scopeFilter === s
                    ? 'bg-[#17202C] text-white'
                    : 'text-slate-600 hover:text-[#17202C]'
                }`}
              >
                {s}
              </button>
            ))}
          </div>
        </div>
      </div>

      {memoryItems.length === 0 ? (
        <EmptyState
          icon={<Database className="h-8 w-8" />}
          title="No memory activity found"
          description="Memory writes and searches from recorded runs will appear here."
        />
      ) : (
        <div className="overflow-hidden rounded-xl border border-slate-200 bg-white">
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-slate-200 bg-slate-50/70 font-medium text-slate-500">
                <th className="px-5 py-3">Operation</th>
                <th className="px-4 py-3">Fact Key / Query</th>
                <th className="px-4 py-3">Scope</th>
                <th className="px-4 py-3">Agent</th>
                <th className="px-4 py-3">Content</th>
                <th className="px-4 py-3">Recorded</th>
                <th className="px-5 py-3 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {memoryItems.map((item) => (
                <tr key={item.eventId} className="hover:bg-slate-50">
                  <td className="px-5 py-3.5 whitespace-nowrap">
                    <div className="flex items-center gap-2">
                      <span className="font-mono font-semibold text-[#17202C]">
                        {item.type === 'memory_save' ? 'SAVE' : 'SEARCH'}
                      </span>
                      {item.isInjected && <InjectedBadge />}
                    </div>
                  </td>
                  <td className="px-4 py-3.5 font-mono text-slate-800">
                    {item.factKey}
                    {item.version !== undefined && (
                      <span className="ml-1.5 text-slate-400">v{item.version}</span>
                    )}
                  </td>
                  <td className="px-4 py-3.5 whitespace-nowrap">
                    <span
                      className={`rounded border px-2 py-0.5 font-mono text-[11px] ${
                        item.isSandbox
                          ? 'border-amber-200 bg-amber-50 text-amber-800'
                          : 'border-slate-200 bg-slate-50 text-slate-600'
                      }`}
                    >
                      {item.scope}
                    </span>
                  </td>
                  <td className="px-4 py-3.5 text-slate-600">{item.agent}</td>
                  <td className="max-w-sm truncate px-4 py-3.5 text-slate-700">
                    {item.content}
                  </td>
                  <td className="px-4 py-3.5 whitespace-nowrap text-slate-500">
                    {formatRelativeTime(item.startedAt)}
                  </td>
                  <td className="px-5 py-3.5 text-right whitespace-nowrap">
                    <Link
                      to={`/runs/${item.runId}`}
                      className="inline-flex items-center gap-1 font-medium text-[#17202C] hover:text-blue-600"
                    >
                      <span>Inspect</span>
                      <ArrowRight className="h-3.5 w-3.5" />
                    </Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
