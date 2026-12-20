import { useEffect } from 'react';
import {
  ChevronLeft,
  ChevronRight,
  Pause,
  Play,
  RotateCcw,
} from 'lucide-react';
import type { ReplayTimeline } from '../../api/contract-types';
import { JsonView } from '../../components/JsonView';

export function ReplayBar({
  timeline,
  active,
  stepIndex,
  playing,
  speed,
  onToggleActive,
  onStepChange,
  onTogglePlay,
  onSpeedChange,
}: {
  timeline: ReplayTimeline | undefined;
  active: boolean;
  stepIndex: number;
  playing: boolean;
  speed: 1 | 2 | 4;
  onToggleActive: () => void;
  onStepChange: (idx: number) => void;
  onTogglePlay: () => void;
  onSpeedChange: (speed: 1 | 2 | 4) => void;
}) {
  const steps = timeline?.steps ?? [];
  const total = steps.length;
  const currentStep = steps[stepIndex];

  useEffect(() => {
    if (!active || !playing || total === 0) return;
    const intervalMs = Math.round(1000 / speed);
    const timer = setInterval(() => {
      onStepChange(stepIndex + 1 >= total ? 0 : stepIndex + 1);
    }, intervalMs);
    return () => clearInterval(timer);
  }, [active, playing, speed, stepIndex, total, onStepChange]);

  useEffect(() => {
    if (!active) return;
    const handleKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement)?.tagName;
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
      if (e.key === 'ArrowRight') {
        e.preventDefault();
        onStepChange(Math.min(total - 1, stepIndex + 1));
      } else if (e.key === 'ArrowLeft') {
        e.preventDefault();
        onStepChange(Math.max(0, stepIndex - 1));
      } else if (e.key === ' ') {
        e.preventDefault();
        onTogglePlay();
      }
    };
    window.addEventListener('keydown', handleKey);
    return () => window.removeEventListener('keydown', handleKey);
  }, [active, stepIndex, total, onStepChange, onTogglePlay]);

  return (
    <div className="rounded-lg border border-slate-200 bg-white p-4">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={onToggleActive}
            className={`inline-flex items-center gap-1.5 rounded-md border px-3 py-1.5 text-xs font-medium transition-colors ${
              active
                ? 'border-slate-900 bg-slate-900 text-white'
                : 'border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
            }`}
          >
            <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{active ? 'Exit replay' : 'Enter replay'}</span>
          </button>

          <span className="rounded border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs font-medium text-slate-700">
            Recorded replay — no LLM calls
          </span>
        </div>

        {active && total > 0 && (
          <div className="flex flex-wrap items-center gap-3">
            <div className="flex items-center gap-1">
              <button
                type="button"
                aria-label="Previous step"
                disabled={stepIndex <= 0}
                onClick={() => onStepChange(Math.max(0, stepIndex - 1))}
                className="rounded border border-slate-200 bg-white p-1.5 text-slate-700 hover:bg-slate-50 disabled:opacity-40"
              >
                <ChevronLeft className="h-4 w-4" />
              </button>

              <button
                type="button"
                aria-label={playing ? 'Pause replay' : 'Play replay'}
                onClick={onTogglePlay}
                className="rounded border border-slate-200 bg-white p-1.5 text-slate-900 hover:bg-slate-50"
              >
                {playing ? (
                  <Pause className="h-4 w-4" />
                ) : (
                  <Play className="h-4 w-4" />
                )}
              </button>

              <button
                type="button"
                aria-label="Next step"
                disabled={stepIndex >= total - 1}
                onClick={() => onStepChange(Math.min(total - 1, stepIndex + 1))}
                className="rounded border border-slate-200 bg-white p-1.5 text-slate-700 hover:bg-slate-50 disabled:opacity-40"
              >
                <ChevronRight className="h-4 w-4" />
              </button>
            </div>

            <input
              type="range"
              aria-label="Replay step slider"
              min={0}
              max={total - 1}
              value={stepIndex}
              onChange={(e) => onStepChange(Number(e.target.value))}
              className="w-40 accent-slate-900"
            />

            <span className="font-mono text-xs text-slate-600">
              Step {stepIndex + 1} / {total}
            </span>

            <div className="flex items-center rounded-md border border-slate-200 bg-slate-50 p-0.5">
              {([1, 2, 4] as const).map((s) => (
                <button
                  key={s}
                  type="button"
                  onClick={() => onSpeedChange(s)}
                  className={`rounded px-2 py-0.5 font-mono text-xs ${
                    speed === s
                      ? 'bg-white font-semibold text-slate-900 shadow-sm'
                      : 'text-slate-600 hover:text-slate-900'
                  }`}
                >
                  {s}x
                </button>
              ))}
            </div>
          </div>
        )}
      </div>

      {active && currentStep && (
        <div className="mt-4 border-t border-slate-200 pt-4">
          <JsonView
            data={currentStep.state_snapshot}
            title={`State snapshot at step ${stepIndex + 1} (#${currentStep.event.sequence ?? stepIndex + 1})`}
            maxChars={400}
          />
        </div>
      )}
    </div>
  );
}
