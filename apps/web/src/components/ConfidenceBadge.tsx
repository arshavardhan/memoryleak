import { ShieldAlert, ShieldCheck, ShieldQuestion } from 'lucide-react';

export type ConfidenceLevel = 'confirmed' | 'suspected' | 'none';

export function ConfidenceBadge({ confidence }: { confidence: ConfidenceLevel }) {
  if (confidence === 'confirmed') {
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full border border-red-200 bg-red-50 px-2.5 py-0.5 text-xs font-semibold text-[#A8402A]">
        <ShieldAlert className="h-3.5 w-3.5" aria-hidden="true" />
        <span>Confirmed</span>
      </span>
    );
  }
  if (confidence === 'suspected') {
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full border border-amber-200 bg-amber-50 px-2.5 py-0.5 text-xs font-semibold text-amber-800">
        <ShieldQuestion className="h-3.5 w-3.5" aria-hidden="true" />
        <span>Suspected</span>
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full border border-slate-200 bg-slate-50 px-2.5 py-0.5 text-xs font-medium text-slate-600">
      <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
      <span>None</span>
    </span>
  );
}
