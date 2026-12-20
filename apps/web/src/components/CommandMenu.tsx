import { useEffect, useMemo, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Search, ArrowRight, Command } from 'lucide-react';
import { useRuns } from '../hooks/useRuns';

const STATIC_COMMANDS = [
  { label: 'Go to Overview', path: '/', group: 'Navigation' },
  { label: 'Go to Runs', path: '/runs', group: 'Navigation' },
  { label: 'Go to Live Traces', path: '/live', group: 'Navigation' },
  { label: 'Go to Agent Workflows', path: '/workflows', group: 'Navigation' },
  { label: 'Go to Failure Analysis', path: '/failures', group: 'Debugging' },
  { label: 'Go to Replay Center', path: '/replay', group: 'Debugging' },
  { label: 'Go to Run Comparison', path: '/compare', group: 'Debugging' },
  { label: 'Go to Evaluations', path: '/evaluations', group: 'Quality' },
  { label: 'Go to Test Suites', path: '/suites', group: 'Quality' },
  { label: 'Go to Integrations', path: '/integrations', group: 'Configuration' },
  { label: 'Go to Prompts & Models', path: '/prompts', group: 'Configuration' },
  { label: 'Go to Settings', path: '/settings', group: 'Configuration' },
];

export function CommandMenu({
  open,
  onClose,
}: {
  open: boolean;
  onClose: () => void;
}) {
  const navigate = useNavigate();
  const { data: runs = [] } = useRuns();
  const [query, setQuery] = useState('');

  useEffect(() => {
    if (open) setQuery('');
  }, [open]);

  const items = useMemo(() => {
    const runItems = runs.map((r) => ({
      label: `Run ${r.run_id.slice(0, 8)} — ${r.task}`,
      path: `/runs/${r.run_id}`,
      group: `Runs (${r.status})`,
    }));
    const all = [...STATIC_COMMANDS, ...runItems];
    if (!query.trim()) return all.slice(0, 12);
    const q = query.toLowerCase();
    return all.filter(
      (i) =>
        i.label.toLowerCase().includes(q) || i.group.toLowerCase().includes(q),
    );
  }, [runs, query]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-slate-900/30 pt-20 p-4"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label="Global command menu"
    >
      <div
        className="w-full max-w-xl overflow-hidden rounded-lg border border-slate-200 bg-white shadow-xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center gap-2.5 border-b border-slate-200 px-4 py-3">
          <Search className="h-4 w-4 text-slate-400" aria-hidden="true" />
          <input
            autoFocus
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Jump to a page, run ID, or task…"
            className="flex-1 text-sm text-slate-900 placeholder:text-slate-400 focus:outline-none"
          />
          <kbd className="rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 font-mono text-[10px] text-slate-500">
            ESC
          </kbd>
        </div>

        <div className="max-h-80 overflow-y-auto p-2">
          {items.length === 0 ? (
            <div className="py-8 text-center text-xs text-slate-500">
              No matching commands or runs.
            </div>
          ) : (
            items.map((item) => (
              <button
                key={item.path + item.label}
                type="button"
                onClick={() => {
                  navigate(item.path);
                  onClose();
                }}
                className="flex w-full items-center justify-between rounded-md px-3 py-2 text-left text-xs hover:bg-slate-100"
              >
                <div className="flex items-center gap-2 truncate">
                  <Command className="h-3.5 w-3.5 shrink-0 text-slate-400" />
                  <span className="truncate font-medium text-slate-900">
                    {item.label}
                  </span>
                </div>
                <div className="flex items-center gap-2 shrink-0 text-[11px] text-slate-500">
                  <span>{item.group}</span>
                  <ArrowRight className="h-3 w-3" />
                </div>
              </button>
            ))
          )}
        </div>
      </div>
    </div>
  );
}
