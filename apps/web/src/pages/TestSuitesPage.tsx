import { useNavigate } from 'react-router-dom';
import { FlaskConical, Play } from 'lucide-react';
import { useStartRun } from '../hooks/useRuns';
import { useToast } from '../components/Toast';
import type { FaultSpec } from '../api/contract-types';

const SUITES: {
  id: string;
  name: string;
  description: string;
  task: string;
  faults: FaultSpec[];
}[] = [
  {
    id: 'baseline-scooter',
    name: 'Bengaluru Commuter Baseline',
    description: 'Clean 4-agent run verifying dataset facts and deterministic validator pass.',
    task: 'Which electric scooter under ₹1.5 lakh should a Bengaluru commuter buy?',
    faults: [],
  },
  {
    id: 'memory-poison-suite',
    name: 'Memory Poisoning Regression',
    description: 'Injects memory_poison on research agent to verify root-cause detection.',
    task: 'Which electric scooter under ₹1.5 lakh should a Bengaluru commuter buy?',
    faults: [{ kind: 'memory_poison', target_agent: 'research' }],
  },
  {
    id: 'tool-error-suite',
    name: 'Tool Timeout Resilience',
    description: 'Injects tool_error on research agent to verify error capture and attribution.',
    task: 'Compare charging speeds for Bengaluru commuter scooters',
    faults: [{ kind: 'tool_error', target_agent: 'research' }],
  },
];

export function TestSuitesPage() {
  const navigate = useNavigate();
  const { notify } = useToast();
  const startRun = useStartRun();

  const handleExecute = async (suite: (typeof SUITES)[number]) => {
    const res = await startRun.mutateAsync({
      task: suite.task,
      faults: suite.faults,
    });
    notify(`Executed suite: ${suite.name}`, 'success');
    navigate(`/runs/${res.run_id}`);
  };

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div>
        <h1 className="font-display text-2xl font-bold text-slate-900">
          Test Suites
        </h1>
        <p className="mt-0.5 text-sm text-slate-500">
          Repeatable sandbox scenarios for regression testing and fault-injection verification.
        </p>
      </div>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
        {SUITES.map((s) => (
          <div
            key={s.id}
            className="flex flex-col justify-between rounded-lg border border-slate-200 bg-white p-5"
          >
            <div>
              <div className="flex items-center gap-2 text-slate-900">
                <FlaskConical className="h-4 w-4 text-blue-600" />
                <h2 className="font-display text-sm font-semibold">{s.name}</h2>
              </div>
              <p className="mt-2 text-xs text-slate-600">{s.description}</p>
              <div className="mt-3 rounded border border-slate-100 bg-slate-50 p-2 font-mono text-[11px] text-slate-700">
                Faults: {s.faults.length > 0 ? s.faults.map((f) => f.kind).join(', ') : 'None (baseline)'}
              </div>
            </div>

            <button
              type="button"
              onClick={() => handleExecute(s)}
              disabled={startRun.isPending}
              className="mt-4 inline-flex items-center justify-center gap-1.5 rounded-md bg-slate-900 px-3.5 py-2 text-xs font-medium text-white hover:bg-slate-800 disabled:opacity-50"
            >
              <Play className="h-3.5 w-3.5" />
              <span>Run suite</span>
            </button>
          </div>
        ))}
      </div>
    </div>
  );
}
