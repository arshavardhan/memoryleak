import { useState } from 'react';
import { AlertTriangle, RotateCcw, ShieldCheck } from 'lucide-react';
import { useRuns } from '../hooks/useRuns';
import { useReplay } from '../hooks/useReplay';
import { ReplayBar } from '../features/replay/ReplayBar';
import { StatusPill } from '../components/StatusPill';

type ReplayMode = 'recorded' | 'mocked' | 'dry_run' | 'live';

const MODE_OPTIONS: {
  id: ReplayMode;
  label: string;
  desc: string;
  safe: boolean;
}[] = [
  {
    id: 'recorded',
    label: 'Recorded-output replay',
    desc: 'Reuses saved LLM & tool outputs. Deterministic, zero LLM calls.',
    safe: true,
  },
  {
    id: 'mocked',
    label: 'Mocked-tool replay',
    desc: 'Replays state transitions while stubbing external tool calls.',
    safe: true,
  },
  {
    id: 'dry_run',
    label: 'Dry-run replay',
    desc: 'Validates graph edges and state schema without executing side effects.',
    safe: true,
  },
  {
    id: 'live',
    label: 'Explicitly approved live execution',
    desc: 'Re-executes from checkpoint with live LLM/tool side effects.',
    safe: false,
  },
];

export function ReplayCenterPage() {
  const { data: runs = [] } = useRuns();
  const [selectedRunId, setSelectedRunId] = useState<string | undefined>(
    undefined,
  );
  const activeRunId = selectedRunId ?? runs[0]?.run_id;
  const { data: replay } = useReplay(activeRunId);

  const [mode, setMode] = useState<ReplayMode>('recorded');
  const [stepIndex, setStepIndex] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState<1 | 2 | 4>(1);

  const steps = replay?.steps ?? [];

  const getOperationBadge = (eventType: string) => {
    if (mode === 'recorded') return 'Reused';
    if (mode === 'mocked' && eventType === 'tool_call') return 'Mocked';
    if (mode === 'dry_run') return 'Blocked';
    if (mode === 'live') return 'Re-executed';
    return 'Reused';
  };

  return (
    <div className="mx-auto max-w-7xl space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="font-display text-2xl font-bold text-slate-900">
            Replay Center
          </h1>
          <p className="mt-0.5 text-sm text-slate-500">
            Deterministic step-by-step replay from recorded state snapshots with side-effect protection.
          </p>
        </div>

        <select
          aria-label="Select run to replay"
          value={activeRunId ?? ''}
          onChange={(e) => {
            setSelectedRunId(e.target.value);
            setStepIndex(0);
            setPlaying(false);
          }}
          className="h-9 rounded-md border border-slate-200 bg-white px-3 text-xs text-slate-800"
        >
          {runs.map((r) => (
            <option key={r.run_id} value={r.run_id}>
              {r.run_id.slice(0, 8)} — {r.task.slice(0, 52)}
            </option>
          ))}
        </select>
      </div>

      {/* Mode Selector */}
      <div className="grid grid-cols-1 gap-3 md:grid-cols-4">
        {MODE_OPTIONS.map((opt) => (
          <button
            key={opt.id}
            type="button"
            onClick={() => setMode(opt.id)}
            className={`rounded-lg border p-3.5 text-left transition-colors ${
              mode === opt.id
                ? 'border-blue-600 bg-blue-50/40'
                : 'border-slate-200 bg-white hover:bg-slate-50'
            }`}
          >
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold text-slate-900">
                {opt.label}
              </span>
              {opt.safe ? (
                <ShieldCheck className="h-3.5 w-3.5 text-emerald-600" />
              ) : (
                <AlertTriangle className="h-3.5 w-3.5 text-amber-600" />
              )}
            </div>
            <p className="mt-1 text-[11px] text-slate-500">{opt.desc}</p>
          </button>
        ))}
      </div>

      {mode === 'live' && (
        <div
          role="alert"
          className="flex items-center gap-2.5 rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-900"
        >
          <AlertTriangle className="h-4 w-4 shrink-0 text-amber-700" />
          <span>
            <strong>Side-effect warning:</strong> Live re-execution is disabled in read-only replay mode; use Sandbox Fault Injection to start an isolated run.
          </span>
        </div>
      )}

      {/* Interactive Replay Controls */}
      <ReplayBar
        timeline={replay}
        active={true}
        stepIndex={stepIndex}
        playing={playing}
        speed={speed}
        onToggleActive={() => {}}
        onStepChange={setStepIndex}
        onTogglePlay={() => setPlaying((v) => !v)}
        onSpeedChange={setSpeed}
      />

      {/* Checkpoint Table */}
      <div className="overflow-hidden rounded-lg border border-slate-200 bg-white">
        <div className="flex items-center justify-between border-b border-slate-200 bg-slate-50 px-4 py-2.5">
          <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-slate-800">
            <RotateCcw className="h-3.5 w-3.5" />
            Checkpoints ({steps.length})
          </span>
        </div>
        <div className="divide-y divide-slate-100">
          {steps.map((st, idx) => (
            <button
              key={st.event.event_id}
              type="button"
              onClick={() => {
                setPlaying(false);
                setStepIndex(idx);
              }}
              className={`flex w-full items-center justify-between px-4 py-2.5 text-left text-xs ${
                idx === stepIndex
                  ? 'bg-blue-50/60 font-medium'
                  : 'hover:bg-slate-50'
              }`}
            >
              <div className="flex items-center gap-3">
                <span className="w-10 font-mono text-slate-400">
                  Step {idx + 1}
                </span>
                <span className="w-36 font-mono text-slate-900">
                  {st.event.event_type}
                </span>
                <StatusPill status={st.event.status} />
                <span className="text-slate-600">
                  {st.event.agent_name ?? 'system'}
                </span>
              </div>
              <span className="rounded border border-slate-200 bg-slate-50 px-2 py-0.5 font-mono text-[10px] text-slate-700">
                {getOperationBadge(st.event.event_type)}
              </span>
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
