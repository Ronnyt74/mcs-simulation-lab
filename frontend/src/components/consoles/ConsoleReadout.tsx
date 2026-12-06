/** Labelled numeric tile shared by the device consoles. */
export default function ConsoleReadout({
  label,
  value,
  unit,
  sub,
  tone = "text-white",
  size = "text-2xl",
}: {
  label: string;
  value: string;
  unit?: string;
  sub?: string;
  tone?: string;
  size?: string;
}) {
  return (
    <div className="rounded border border-white/10 bg-black/40 px-2 py-1.5">
      <div className="text-[10px] font-semibold uppercase tracking-wider text-white/50">{label}</div>
      <div className={`font-mono leading-tight tabular-nums ${size} ${tone}`}>
        {value}
        {unit && <span className="ml-1 text-xs text-white/50">{unit}</span>}
      </div>
      {sub && <div className="font-mono text-[11px] text-white/60">{sub}</div>}
    </div>
  );
}
