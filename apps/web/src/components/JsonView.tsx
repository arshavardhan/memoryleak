import { useMemo, useState } from 'react';
import { ChevronDown, ChevronRight, Lock, Search } from 'lucide-react';
import { CopyButton } from './CopyButton';

const REDACTED_KEYS = /(api_key|authorization|password|secret|token|cookie)/i;

function hasRedactedContent(value: unknown): boolean {
  if (typeof value === 'string') return value.includes('[REDACTED]');
  if (Array.isArray(value)) return value.some(hasRedactedContent);
  if (value && typeof value === 'object') {
    return Object.entries(value).some(
      ([k, v]) => REDACTED_KEYS.test(k) || hasRedactedContent(v),
    );
  }
  return false;
}

function highlightLine(line: string, query: string): React.ReactNode {
  // Tokenize JSON key/string/number/boolean/null for clean light-theme syntax highlighting
  const tokenRegex =
    /("(?:\\.|[^"\\])*")(\s*:)?|\b(true|false|null)\b|(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)/g;
  const parts: React.ReactNode[] = [];
  let lastIndex = 0;
  let match: RegExpExecArray | null;

  while ((match = tokenRegex.exec(line)) !== null) {
    if (match.index > lastIndex) {
      parts.push(line.slice(lastIndex, match.index));
    }
    const [full, str, colon, boolOrNull, num] = match;
    let cls = 'text-slate-800';
    if (str && colon) {
      cls = 'text-slate-900 font-medium';
    } else if (str) {
      cls = full.includes('[REDACTED]') ? 'text-amber-700 font-medium' : 'text-emerald-700';
    } else if (boolOrNull) {
      cls = 'text-blue-700 font-medium';
    } else if (num) {
      cls = 'text-cyan-700';
    }

    const isMatch =
      query.trim().length > 0 &&
      full.toLowerCase().includes(query.trim().toLowerCase());

    parts.push(
      <span
        key={match.index}
        className={`${cls} ${isMatch ? 'bg-amber-200/80 rounded px-0.5' : ''}`}
      >
        {full}
      </span>,
    );
    lastIndex = match.index + full.length;
  }

  if (lastIndex < line.length) {
    parts.push(line.slice(lastIndex));
  }
  return parts.length > 0 ? parts : line;
}

export function JsonView({
  data,
  title,
  maxChars = 1400,
  searchable = false,
}: {
  data: unknown;
  title?: string;
  maxChars?: number;
  searchable?: boolean;
}) {
  const [expanded, setExpanded] = useState(false);
  const [query, setQuery] = useState('');

  const formatted = useMemo(() => {
    if (data === null || data === undefined) return null;
    return typeof data === 'string' ? data : JSON.stringify(data, null, 2);
  }, [data]);

  if (formatted === null) {
    return (
      <div className="rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-xs italic text-slate-400">
        Unavailable
      </div>
    );
  }

  const isLong = formatted.length > maxChars;
  const display =
    isLong && !expanded ? `${formatted.slice(0, maxChars)}\n…` : formatted;
  const lines = display.split('\n');
  const redacted = hasRedactedContent(data);

  return (
    <div className="overflow-hidden rounded-md border border-slate-200 bg-slate-50/70">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-white px-3 py-1.5">
        <div className="flex items-center gap-2">
          {title && (
            <span className="text-xs font-medium text-slate-700">{title}</span>
          )}
          {redacted && (
            <span className="inline-flex items-center gap-1 rounded border border-amber-200 bg-amber-50 px-1.5 py-0.5 text-[10px] font-medium text-amber-800">
              <Lock className="h-2.5 w-2.5" aria-hidden="true" />
              Redacted
            </span>
          )}
        </div>

        <div className="flex items-center gap-2">
          {searchable && (
            <div className="relative">
              <Search
                className="pointer-events-none absolute left-2 top-1/2 h-3 w-3 -translate-y-1/2 text-slate-400"
                aria-hidden="true"
              />
              <input
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Search JSON…"
                aria-label="Search within JSON"
                className="h-6 w-32 rounded border border-slate-200 bg-slate-50 pl-6 pr-2 text-[11px] text-slate-800 placeholder:text-slate-400 focus:border-blue-600 focus:bg-white focus:outline-none"
              />
            </div>
          )}

          {isLong && (
            <button
              type="button"
              onClick={() => setExpanded((v) => !v)}
              className="inline-flex items-center gap-1 text-xs font-medium text-slate-600 hover:text-slate-900"
            >
              {expanded ? (
                <>
                  <ChevronDown className="h-3.5 w-3.5" /> Collapse
                </>
              ) : (
                <>
                  <ChevronRight className="h-3.5 w-3.5" /> Expand ({formatted.length} chars)
                </>
              )}
            </button>
          )}
          <CopyButton text={formatted} label="Copy JSON" />
        </div>
      </div>

      <div className="max-h-96 overflow-auto font-mono text-xs leading-relaxed">
        <table className="w-full border-collapse">
          <tbody>
            {lines.map((line, idx) => (
              <tr key={idx} className="hover:bg-slate-100/70">
                <td className="w-9 select-none border-r border-slate-200/80 px-2 py-0.5 text-right text-[10px] text-slate-400">
                  {idx + 1}
                </td>
                <td className="whitespace-pre-wrap break-words px-3 py-0.5 text-slate-800">
                  {highlightLine(line, query)}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
