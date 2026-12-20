import { useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import {
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  Code2,
  Download,
  X,
} from 'lucide-react';
import { useRun } from '../hooks/useRun';
import { useRunEvents } from '../hooks/useRunEvents';
import { useGraph } from '../hooks/useGraph';
import { useReplay } from '../hooks/useReplay';
import { useAnalytics } from '../hooks/useAnalytics';
import { useRunSocket } from '../hooks/useRunSocket';
import { Unavailable } from '../components/Unavailable';
import { Skeleton } from '../components/Skeleton';
import { ErrorState } from '../components/ErrorState';
import { JsonView } from '../components/JsonView';
import { useToast } from '../components/Toast';
import { ExecutionGraph } from '../features/run-graph/ExecutionGraph';
import { ExecutionTimeline } from '../features/run-graph/ExecutionTimeline';
import { EventInspector } from '../features/inspector/EventInspector';
import { ReplayBar } from '../features/replay/ReplayBar';
import { AnalyticsTab } from '../features/analytics/AnalyticsTab';
import { MemoryTab } from '../features/memory/MemoryTab';
import { formatCost, formatDuration, formatTokens } from '../utils/format';

type BottomTab =
  | 'timeline'
  | 'state_changes'
  | 'lineage'
  | 'failure_impact'
  | 'analytics'
  | 'memory';

export function RunPage() {
  const { runId } = useParams<{ runId: string }>();
  const { notify } = useToast();

  const { data: run, isLoading: runLoading, error: runError, refetch } = useRun(runId);
  const { data: events = [] } = useRunEvents(runId);
  const { data: graph } = useGraph(runId);
  const { data: replay } = useReplay(runId);
  const { data: analytics } = useAnalytics(runId);

  useRunSocket(runId, Boolean(runId));

  const [selectedEventId, setSelectedEventId] = useState<string | null>(null);
  const [focusEventId, setFocusEventId] = useState<string | null>(null);
  const [bottomTab, setBottomTab] = useState<BottomTab>('failure_impact');
  const [rawTraceOpen, setRawTraceOpen] = useState(false);

  const [replayActive, setReplayActive] = useState(false);
  const [replayIndex, setReplayIndex] = useState(0);
  const [replayPlaying, setReplayPlaying] = useState(false);
  const [replaySpeed, setReplaySpeed] = useState<1 | 2 | 4>(1);

  const activeReplayStep = replayActive ? replay?.steps[replayIndex] : undefined;
  const effectiveSelectedId = activeReplayStep
    ? activeReplayStep.event.event_id
    : selectedEventId ?? run?.root_cause_event_id ?? events[0]?.event_id ?? null;

  const selectedEvent =
    events.find((e) => e.event_id === effectiveSelectedId) ?? null;

  const handleSelectRootCause = (eventId: string) => {
    setReplayActive(false);
    setReplayPlaying(false);
    setSelectedEventId(eventId);
    setFocusEventId(eventId);
  };

  const handleExportTrace = () => {
    if (!run) return;
    const blob = new Blob([JSON.stringify({ run, events }, null, 2)], {
      type: 'application/json',
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `memoryleak-trace-${run.run_id.slice(0, 8)}.json`;
    a.click();
    URL.revokeObjectURL(url);
    notify('Exported trace JSON', 'success');
  };

  if (runLoading) {
    return (
      <div className="mx-auto max-w-[1380px] space-y-4">
        <Skeleton className="h-12 w-96" />
        <Skeleton className="h-24 w-full" />
        <Skeleton className="h-[480px] w-full" />
      </div>
    );
  }

  if (runError || !run) {
    return (
      <div className="mx-auto max-w-3xl">
        <ErrorState
          title="Could not load run"
          message={(runError as Error)?.message ?? 'Run not found'}
          onRetry={() => refetch()}
        />
      </div>
    );
  }

  const rootCause = run.root_cause;
  const hasRootCause = rootCause && rootCause.confidence !== 'none';

  return (
    <div className="mx-auto max-w-[1380px] space-y-5">
      {/* Top Breadcrumb + Header */}
      <div className="space-y-2">
        <Link
          to="/runs"
          className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-500 hover:text-[#17202C]"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          <span>Runs</span>
        </Link>

        <div className="flex flex-wrap items-center justify-between gap-4">
          <div className="space-y-1.5">
            <h1 className="font-display text-2xl font-bold text-[#17202C]">
              {run.task}
            </h1>
            <div className="flex flex-wrap items-center gap-2 text-[11px]">
              <span
                className={`rounded px-2 py-0.5 font-semibold uppercase ${
                  run.status === 'failed'
                    ? 'bg-red-50 text-[#B43C28]'
                    : run.status === 'succeeded'
                      ? 'bg-emerald-50 text-emerald-700'
                      : 'bg-blue-50 text-blue-700'
                }`}
              >
                {run.status}
              </span>
              <span className="rounded bg-slate-100 px-2 py-0.5 font-semibold uppercase text-slate-700">
                {run.is_sandbox ? 'SANDBOX' : 'BASELINE'}
              </span>
              <span className="font-mono text-slate-500">
                run_{run.run_id.slice(0, 6)}
              </span>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-6">
            <div className="flex items-center gap-6 text-right">
              <div>
                <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                  Duration
                </div>
                <div className="font-display text-base font-bold text-[#17202C] tabular-nums">
                  {formatDuration(run.duration_ms) ?? <Unavailable />}
                </div>
              </div>
              <div>
                <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                  Tokens
                </div>
                <div className="font-display text-base font-bold text-[#17202C] tabular-nums">
                  {formatTokens(run.total_tokens) ?? <Unavailable />}
                </div>
              </div>
              <div>
                <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                  Est. Cost
                </div>
                <div className="font-display text-base font-bold text-[#17202C] tabular-nums">
                  {formatCost(run.estimated_cost_usd) ?? <Unavailable />}
                </div>
              </div>
            </div>

            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={handleExportTrace}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-[#17202C] hover:bg-slate-50"
              >
                <Download className="h-3.5 w-3.5" />
                <span>Export JSON</span>
              </button>

              <button
                type="button"
                onClick={() => setRawTraceOpen(true)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-[#17202C] hover:bg-slate-50"
              >
                <Code2 className="h-3.5 w-3.5" />
                <span>Inspect raw trace</span>
              </button>
            </div>
          </div>
        </div>
      </div>

      {/* Root Cause Identified Banner */}
      {hasRootCause ? (
        <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-red-200 bg-red-50/40 px-5 py-4">
          <div className="flex items-start gap-3">
            <AlertTriangle
              className="mt-0.5 h-4 w-4 shrink-0 text-[#B43C28]"
              aria-hidden="true"
            />
            <div className="space-y-1">
              <div className="flex items-center gap-2">
                <span className="text-xs font-semibold text-[#17202C]">
                  Root cause identified
                </span>
                <span className="rounded bg-red-100 px-2 py-0.5 text-[10px] font-bold uppercase text-[#B43C28]">
                  {rootCause.confidence}
                </span>
              </div>
              <div className="text-sm font-bold text-[#17202C]">
                {run.faults[0]?.kind
                  ? run.faults[0].kind.replace('_', ' ')
                  : 'Execution failure'}
              </div>
              <p className="text-xs text-slate-600">{rootCause.reason}</p>
              <div className="text-[11px] text-slate-500">
                {rootCause.affected_event_ids.length} downstream affected steps
              </div>
            </div>
          </div>

          {rootCause.root_cause_event_id && (
            <button
              type="button"
              onClick={() =>
                handleSelectRootCause(rootCause.root_cause_event_id!)
              }
              className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-xs font-medium text-[#17202C] hover:bg-slate-50"
            >
              <span>Show root cause</span>
              <ArrowRight className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      ) : (
        <div className="rounded-xl border border-slate-200 bg-slate-50/60 px-5 py-3 text-xs text-slate-600">
          No failure evidence recorded for this execution.
        </div>
      )}

      {/* Main 2-Column Split: Execution Graph (8 cols) + Event Inspector (4 cols) */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        <div className="lg:col-span-8">
          {graph ? (
            <ExecutionGraph
              graph={graph}
              selectedEventId={effectiveSelectedId}
              focusEventId={focusEventId}
              replayActiveEventId={activeReplayStep?.event.event_id ?? null}
              maxVisibleSequence={
                activeReplayStep ? (activeReplayStep.event.sequence ?? null) : null
              }
              onSelectEvent={(id) => {
                setReplayActive(false);
                setReplayPlaying(false);
                setSelectedEventId(id);
              }}
            />
          ) : (
            <Skeleton className="h-[480px] w-full" />
          )}
        </div>

        <div className="lg:col-span-4">
          <EventInspector
            event={selectedEvent}
            allEvents={events}
            onSelectEvent={(id) => {
              setSelectedEventId(id);
              setFocusEventId(id);
            }}
          />
        </div>
      </div>

      {/* Bottom Tabbed Analysis Panel */}
      <div className="space-y-4 pt-2">
        <div
          className="flex flex-wrap gap-6 border-b border-slate-200"
          role="tablist"
        >
          {(
            [
              { id: 'timeline', label: 'Timeline' },
              { id: 'state_changes', label: 'State Changes (Replay)' },
              { id: 'lineage', label: 'Data Lineage' },
              { id: 'failure_impact', label: 'Failure Impact' },
              { id: 'analytics', label: 'Analytics' },
              { id: 'memory', label: 'Memory' },
            ] as const
          ).map((t) => (
            <button
              key={t.id}
              type="button"
              role="tab"
              aria-selected={bottomTab === t.id}
              onClick={() => setBottomTab(t.id)}
              className={`border-b-2 pb-2.5 text-xs font-semibold transition-colors ${
                bottomTab === t.id
                  ? 'border-[#17202C] text-[#17202C]'
                  : 'border-transparent text-slate-500 hover:text-[#17202C]'
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>

        {bottomTab === 'failure_impact' && (
          <div className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2.5">
                <h3 className="font-display text-sm font-semibold text-[#17202C]">
                  Failure propagation analysis
                </h3>
                {hasRootCause && (
                  <span className="rounded bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-600">
                    1 root cause · {rootCause.affected_event_ids.length} affected steps
                  </span>
                )}
              </div>

              {rootCause?.root_cause_event_id && (
                <button
                  type="button"
                  onClick={() =>
                    handleSelectRootCause(rootCause.root_cause_event_id!)
                  }
                  className="inline-flex items-center gap-1 text-xs font-medium text-[#17202C] hover:text-blue-600"
                >
                  <span>View full impact trace</span>
                  <ArrowRight className="h-3.5 w-3.5" />
                </button>
              )}
            </div>

            {hasRootCause ? (
              <div className="grid grid-cols-1 items-center gap-3 md:grid-cols-3">
                <div className="rounded-xl border border-red-200 bg-red-50/40 p-4">
                  <div className="text-[11px] font-semibold text-[#B43C28]">
                    Root cause
                  </div>
                  <div className="mt-1 text-xs font-bold text-[#17202C]">
                    {run.faults[0]?.target_agent ?? 'Agent'} —{' '}
                    {run.faults[0]?.kind ?? 'Failure'}
                  </div>
                  <div className="mt-1 text-[11px] text-slate-600">
                    {rootCause.evidence[0] ?? rootCause.reason}
                  </div>
                </div>

                <div className="rounded-xl border border-amber-200 bg-amber-50/40 p-4">
                  <div className="text-[11px] font-semibold text-amber-800">
                    Direct impact
                  </div>
                  <div className="mt-1 text-xs font-bold text-[#17202C]">
                    Downstream data propagation
                  </div>
                  <div className="mt-1 text-[11px] text-slate-600">
                    {rootCause.evidence[1] ??
                      `${rootCause.impact_path.length} steps on impact path`}
                  </div>
                </div>

                <div className="rounded-xl border border-red-200 bg-red-50/30 p-4">
                  <div className="text-[11px] font-semibold text-[#B43C28]">
                    Downstream impact
                  </div>
                  <div className="mt-1 text-xs font-bold text-[#17202C]">
                    Final validation failed
                  </div>
                  <div className="mt-1 text-[11px] text-slate-600">
                    {rootCause.evidence[2] ??
                      'Validator flagged mismatch against ground truth'}
                  </div>
                </div>
              </div>
            ) : (
              <div className="rounded-xl border border-slate-200 bg-white p-6 text-center text-xs text-slate-500">
                No failure propagation recorded for this run.
              </div>
            )}
          </div>
        )}

        {bottomTab === 'timeline' && (
          <ExecutionTimeline
            events={events}
            selectedEventId={effectiveSelectedId}
            onSelectEvent={(id) => {
              setSelectedEventId(id);
              setFocusEventId(id);
            }}
          />
        )}

        {bottomTab === 'state_changes' && (
          <ReplayBar
            timeline={replay}
            active={replayActive}
            stepIndex={replayIndex}
            playing={replayPlaying}
            speed={replaySpeed}
            onToggleActive={() => {
              setReplayActive((v) => !v);
              setReplayIndex(0);
              setReplayPlaying(false);
            }}
            onStepChange={(idx) => setReplayIndex(idx)}
            onTogglePlay={() => setReplayPlaying((v) => !v)}
            onSpeedChange={setReplaySpeed}
          />
        )}

        {bottomTab === 'lineage' && (
          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <div className="mb-3 text-xs font-semibold text-[#17202C]">
              Event Provenance & Data Lineage ({events.length} events)
            </div>
            <div className="space-y-2 text-xs">
              {events.map((ev) => (
                <button
                  key={ev.event_id}
                  type="button"
                  onClick={() => {
                    setSelectedEventId(ev.event_id);
                    setFocusEventId(ev.event_id);
                  }}
                  className="flex w-full items-center justify-between rounded-lg border border-slate-100 bg-slate-50/70 px-3 py-2 text-left hover:bg-slate-100"
                >
                  <span className="font-mono font-medium text-[#17202C]">
                    #{ev.sequence} {ev.event_type} ({ev.agent_name ?? 'system'})
                  </span>
                  <span className="font-mono text-[11px] text-slate-500">
                    caused_by: {ev.caused_by_event_ids.length}
                  </span>
                </button>
              ))}
            </div>
          </div>
        )}

        {bottomTab === 'analytics' && <AnalyticsTab analytics={analytics} />}

        {bottomTab === 'memory' && (
          <MemoryTab
            events={events}
            isSandbox={run.is_sandbox}
            runId={run.run_id}
            onSelectEvent={(id) => {
              setSelectedEventId(id);
              setFocusEventId(id);
            }}
          />
        )}
      </div>

      {/* Raw Trace Modal */}
      {rawTraceOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/30 p-4"
          role="dialog"
          aria-modal="true"
          aria-label="Raw Trace JSON"
        >
          <div className="flex max-h-[85vh] w-full max-w-3xl flex-col overflow-hidden rounded-xl border border-slate-200 bg-white shadow-xl">
            <div className="flex items-center justify-between border-b border-slate-200 px-5 py-3.5">
              <span className="font-display text-sm font-semibold text-[#17202C]">
                Raw Trace ({events.length} events)
              </span>
              <button
                type="button"
                onClick={() => setRawTraceOpen(false)}
                aria-label="Close raw trace"
                className="rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="flex-1 overflow-y-auto p-4">
              <JsonView data={{ run, events }} searchable maxChars={5000} />
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
