export function Unavailable({ label = 'Unavailable' }: { label?: string }) {
  return (
    <span className="text-xs font-normal italic text-slate-400" title="Not captured in recorded data">
      {label}
    </span>
  );
}
