import type { Arrow, DeviceArt } from "@/lib/deviceArt";

const FLOW = "#fde047";
const M = 300; // margin on each side of the image for the labels
const TONE = { flow: FLOW, device: "#ffffff", anatomy: "rgba(255,255,255,0.72)" };

/** Realistic anatomy with the device in place, blood flow, and a second view of the access route or tip position. Labels become a numbered list on phones. */
export default function DeviceIllustration({ id, art }: { id: string; art: DeviceArt }) {
  const arrows = (list: Arrow[], size: string) =>
    list.map((a) => {
      const d = `M${a.from}Q${a.via} ${a.to}`;
      return (
        <g key={d} fill="none" strokeLinecap="round">
          <path d={d} stroke="rgba(0,0,0,0.55)" strokeWidth="13" />
          <path d={d} stroke={FLOW} strokeWidth="7" markerEnd={`url(#${id}-${size})`} />
        </g>
      );
    });
  const images = (
    <>
      <image href={art.image} width="1000" height="1000" />
      {art.pulse && <image href={art.pulse.image} width="1000" height="1000" className="device-diastole" />}
    </>
  );
  const overlay = (size: string) => (
    <>
      <defs>
        <marker id={`${id}-${size}`} viewBox="0 0 10 10" refX="5" refY="5" markerWidth="4.2" markerHeight="4.2" orient="auto-start-reverse"><path d="M0,0L10,5L0,10z" fill={FLOW} stroke="rgba(0,0,0,0.55)" strokeWidth="0.8" /></marker>
      </defs>
      {arrows(art.arrows, size)}
      {art.flow.map((line) => (
        <path key={String(line[0])} d={line.map(([x, y], i) => `${i ? "L" : "M"}${x},${y}`).join("")} fill="none" stroke={FLOW} strokeWidth="7" strokeLinecap="round" strokeDasharray="2 26" className="device-flow" />
      ))}
      {art.pulse && [art.pulse.on, art.pulse.off].map((p, i) => (
        <g key={p.title} className={i ? "device-systole" : "device-diastole"}>
          {arrows(p.arrows, size)}
        </g>
      ))}
      {art.chambers.map((c) => (
        <text key={c.text} x={c.at[0]} y={c.at[1]} textAnchor="middle" fontSize="30" fontWeight="600" fill="#fff" stroke="rgba(0,0,0,0.6)" strokeWidth="6" paintOrder="stroke">{c.text}</text>
      ))}
    </>
  );
  return (
    <figure className="mt-6 overflow-hidden rounded-2xl border border-white/10 bg-[radial-gradient(circle_at_40%_45%,#1d2531,#0c0f14_75%)]">
      <div className="grid lg:grid-cols-[minmax(0,1fr)_230px]">
        <div>
          <svg viewBox={`${-M} 0 ${1000 + 2 * M} 1000`} className="hidden h-auto w-full sm:block" role="img" aria-label={art.alt}>
            {images}
            {overlay("wide")}
            {art.labels.map((l) => {
              const left = l.side === "left";
              const x = left ? -20 : 1020;
              const color = TONE[l.tone ?? "anatomy"];
              const title = wrap(l.text, 15);
              return (
                <g key={l.text}>
                  <path d={`M${x + (left ? 8 : -8)},${l.y - 8}L${l.at}`} stroke="rgba(0,0,0,0.6)" strokeWidth="6" />
                  <path d={`M${x + (left ? 8 : -8)},${l.y - 8}L${l.at}`} stroke={color} strokeWidth="2.5" />
                  <circle cx={l.at[0]} cy={l.at[1]} r="7" fill={color} stroke="rgba(0,0,0,0.7)" strokeWidth="2.5" />
                  {title.map((t, i) => <text key={t} x={x} y={l.y + i * 34} textAnchor={left ? "end" : "start"} fontSize="32" fontWeight="600" fill={color}>{t}</text>)}
                  {l.sub && wrap(l.sub).map((t, i) => <text key={t} x={x} y={l.y + title.length * 34 - 2 + i * 28} textAnchor={left ? "end" : "start"} fontSize="24" fill="rgba(255,255,255,0.65)">{t}</text>)}
                </g>
              );
            })}
          </svg>
          <div className="sm:hidden">
            <svg viewBox="0 0 1000 1000" className="h-auto w-full" role="img" aria-label={art.alt}>
              {images}
              {overlay("phone")}
              {art.labels.map((l, i) => (
                <g key={l.text}>
                  <circle cx={l.at[0]} cy={l.at[1]} r="27" fill="#0c0f14" stroke={TONE[l.tone ?? "anatomy"]} strokeWidth="4" />
                  <text x={l.at[0]} y={l.at[1] + 12} textAnchor="middle" fontSize="34" fontWeight="700" fill="#fff">{i + 1}</text>
                </g>
              ))}
            </svg>
            <ol className="grid gap-1.5 px-4 pb-4 text-sm">
              {art.labels.map((l, i) => (
                <li key={l.text} className="text-white/70"><strong className="text-white">{i + 1}. {l.text}</strong>{l.sub && `: ${l.sub}`}</li>
              ))}
            </ol>
          </div>
        </div>
        <div className="flex items-center gap-4 border-t border-white/10 p-4 lg:flex-col lg:items-stretch lg:justify-center lg:border-l lg:border-t-0">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={art.detail.image} alt={art.detail.alt} width={840} height={1080} className="h-auto w-32 shrink-0 sm:w-44 lg:w-full" />
          <p className="text-sm leading-relaxed text-white/70"><strong className="block text-white">{art.detail.title}</strong>{art.detail.caption}</p>
        </div>
      </div>
      <figcaption className="border-t border-white/10 px-5 py-3 text-sm leading-relaxed text-white/80">
        <strong className="text-white">Main function.</strong> {art.fn}
        {art.pulse && (
          <span className="mt-2 grid max-w-md grid-cols-2 gap-2" aria-label="The picture alternates between these two phases">
            {[art.pulse.on, art.pulse.off].map((p, i) => (
              <span key={p.title} className={`rounded-lg border border-white/15 px-3 py-1.5 ${i ? "device-systole-tag" : "device-diastole-tag"}`}><strong className="text-white">{p.title}:</strong> {p.text}</span>
            ))}
          </span>
        )}
        <span className="mt-1 block text-xs text-white/45">
          <span style={{ color: FLOW }}>Yellow</span> shows which way blood moves. You are facing the patient, so the patient&apos;s left is on your right.
        </span>
      </figcaption>
    </figure>
  );
}

function wrap(text: string, max = 19) {
  return text.split(" ").reduce<string[]>((lines, w) => {
    const last = lines[lines.length - 1];
    if (last !== undefined && `${last} ${w}`.length <= max) lines[lines.length - 1] = `${last} ${w}`;
    else lines.push(w);
    return lines;
  }, []);
}
