import { CheckCircle2, AlertCircle, Clock, Flag } from 'lucide-react';

export type StatusType = 'running' | 'started' | 'succeeded' | 'failed' | 'flagged';

const STATUS_MAP: Record<
  StatusType,
  { label: string; className: string; Icon: typeof CheckCircle2 }
> = {
  running: {
    label: 'Running',
    className: 'bg-blue-50 text-blue-700 border-blue-200',
    Icon: Clock,
  },
  started: {
    label: 'Started',
    className: 'bg-blue-50 text-blue-700 border-blue-200',
    Icon: Clock,
  },
  succeeded: {
    label: 'Succeeded',
    className: 'bg-emerald-50 text-emerald-700 border-emerald-200',
    Icon: CheckCircle2,
  },
  failed: {
    label: 'Failed',
    className: 'bg-red-50 text-[#A8402A] border-red-200',
    Icon: AlertCircle,
  },
  flagged: {
    label: 'Flagged',
    className: 'bg-amber-50 text-amber-800 border-amber-200',
    Icon: Flag,
  },
};

export function StatusPill({ status }: { status: StatusType }) {
  const cfg = STATUS_MAP[status] ?? STATUS_MAP.started;
  const { Icon } = cfg;
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium ${cfg.className}`}
    >
      <Icon className="h-3 w-3 shrink-0" aria-hidden="true" />
      <span>{cfg.label}</span>
    </span>
  );
}
