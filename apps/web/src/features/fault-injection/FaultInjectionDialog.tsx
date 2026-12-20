import { useState } from 'react';
import { Syringe, X } from 'lucide-react';
import type { AgentName, FaultKind, FaultSpec } from '../../api/contract-types';

const FAULT_OPTIONS: { kind: FaultKind; label: string; description: string }[] = [
  {
    kind: 'memory_poison',
    label: 'Memory poison',
    description: 'Alters a fact written to memory so downstream agents read false data.',
  },
  {
    kind: 'tool_error',
    label: 'Tool error',
    description: 'Raises a deterministic exception before the target agent tool executes.',
  },
  {
    kind: 'wrong_output',
    label: 'Wrong output',
    description: 'Replaces the target agent output payload with an incorrect result.',
  },
  {
    kind: 'corrupt_state',
    label: 'Corrupt state',
    description: 'Mutates the state update dictionary returned by the target node.',
  },
  {
    kind: 'validation_failure',
    label: 'Validation failure',
    description: 'Forces the validator node to reject claims and fail the run.',
  },
];

const AGENTS: AgentName[] = ['planner', 'research', 'analysis', 'validator'];

export function FaultInjectionDialog({
  open,
  onClose,
  onSubmit,
  isSubmitting,
  defaultTask = 'Which electric scooter under ₹1.5 lakh should a Bengaluru commuter buy?',
  showTaskInput = false,
}: {
  open: boolean;
  onClose: () => void;
  onSubmit: (faults: FaultSpec[], task?: string) => void;
  isSubmitting?: boolean;
  defaultTask?: string;
  showTaskInput?: boolean;
}) {
  const [targetAgent, setTargetAgent] = useState<AgentName>('research');
  const [kind, setKind] = useState<FaultKind>('memory_poison');
  const [task, setTask] = useState(defaultTask);
  const [paramValue, setParamValue] = useState('');

  if (!open) return null;

  const selectedFault = FAULT_OPTIONS.find((f) => f.kind === kind)!;

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const spec: FaultSpec = {
      kind,
      target_agent: targetAgent,
      params: paramValue.trim() ? { override: paramValue.trim() } : {},
    };
    onSubmit([spec], showTaskInput ? task : undefined);
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/30 p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="inject-dialog-title"
    >
      <div className="w-full max-w-lg rounded-lg border border-slate-200 bg-white shadow-lg">
        <div className="flex items-center justify-between border-b border-slate-200 px-5 py-4">
          <div className="flex items-center gap-2">
            <Syringe className="h-4 w-4 text-[#A8402A]" aria-hidden="true" />
            <h2
              id="inject-dialog-title"
              className="font-display text-base font-semibold text-slate-900"
            >
              Inject controlled failure
            </h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close dialog"
            className="rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4 p-5">
          <div className="rounded-md border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-xs text-slate-700">
            Starts a <span className="font-semibold">new sandbox run</span> with an isolated
            memory scope. Recorded history is never modified.
          </div>

          {showTaskInput && (
            <div>
              <label
                htmlFor="fault-task"
                className="block text-xs font-medium text-slate-700"
              >
                Task prompt
              </label>
              <input
                id="fault-task"
                type="text"
                value={task}
                onChange={(e) => setTask(e.target.value)}
                className="mt-1 w-full rounded-md border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
              />
            </div>
          )}

          <div>
            <label
              htmlFor="fault-agent"
              className="block text-xs font-medium text-slate-700"
            >
              Target agent
            </label>
            <select
              id="fault-agent"
              value={targetAgent}
              onChange={(e) => setTargetAgent(e.target.value as AgentName)}
              className="mt-1 w-full rounded-md border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 focus:border-slate-900 focus:outline-none"
            >
              {AGENTS.map((a) => (
                <option key={a} value={a}>
                  {a}
                </option>
              ))}
            </select>
          </div>

          <div>
            <span className="block text-xs font-medium text-slate-700">
              Fault kind
            </span>
            <div className="mt-1.5 space-y-2">
              {FAULT_OPTIONS.map((opt) => (
                <label
                  key={opt.kind}
                  className={`flex cursor-pointer items-start gap-2.5 rounded-md border p-2.5 transition-colors ${
                    kind === opt.kind
                      ? 'border-slate-900 bg-slate-50'
                      : 'border-slate-200 bg-white hover:bg-slate-50'
                  }`}
                >
                  <input
                    type="radio"
                    name="fault-kind"
                    value={opt.kind}
                    checked={kind === opt.kind}
                    onChange={() => setKind(opt.kind)}
                    className="mt-0.5"
                  />
                  <div>
                    <div className="text-xs font-semibold text-slate-900">
                      {opt.label}
                    </div>
                    <div className="text-xs text-slate-500">{opt.description}</div>
                  </div>
                </label>
              ))}
            </div>
          </div>

          <div>
            <label
              htmlFor="fault-params"
              className="block text-xs font-medium text-slate-700"
            >
              Optional override value ({selectedFault.label})
            </label>
            <input
              id="fault-params"
              type="text"
              value={paramValue}
              onChange={(e) => setParamValue(e.target.value)}
              placeholder="Leave blank for default scenario payload"
              className="mt-1 w-full rounded-md border border-slate-200 bg-white px-3 py-2 text-xs text-slate-900 placeholder:text-slate-400 focus:border-slate-900 focus:outline-none"
            />
          </div>

          <div className="flex items-center justify-end gap-2 border-t border-slate-200 pt-4">
            <button
              type="button"
              onClick={onClose}
              className="rounded-md border border-slate-200 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isSubmitting}
              className="inline-flex items-center gap-1.5 rounded-md bg-[#A8402A] px-4 py-2 text-xs font-medium text-white hover:bg-[#8F3522] disabled:opacity-50"
            >
              <Syringe className="h-3.5 w-3.5" aria-hidden="true" />
              {isSubmitting ? 'Starting sandbox…' : 'Start sandbox run'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
