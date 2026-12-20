import { Syringe } from 'lucide-react';

export function InjectedBadge({ label = 'Injected' }: { label?: string }) {
  return (
    <span className="inline-flex items-center gap-1 rounded border border-red-200 bg-red-50 px-1.5 py-0.5 text-[11px] font-medium text-[#A8402A]">
      <Syringe className="h-3 w-3" aria-hidden="true" />
      <span>{label}</span>
    </span>
  );
}
