/**
 * Original, stylised device illustrations for the landing page (inline SVG, no product photos,
 * logos or trademarks). Anatomy is schematic: heart in frontal view, patient's left on the right.
 * Shared viewBox 0 0 400 300.
 */

const ART = "#f87171"; // oxygenated / arterial
const VEN = "#60a5fa"; // venous
const DEV = "#e2e8f0"; // device body
const ACC = "#38bdf8"; // device accent

function Defs({ id }: { id: string }) {
  return (
    <defs>
      <radialGradient id={`${id}-myo`} cx="45%" cy="40%" r="70%">
        <stop offset="0%" stopColor="#7f1d1d" />
        <stop offset="100%" stopColor="#3b0d12" />
      </radialGradient>
      <linearGradient id={`${id}-metal`} x1="0" x2="1" y1="0" y2="1">
        <stop offset="0%" stopColor="#f8fafc" />
        <stop offset="100%" stopColor="#94a3b8" />
      </linearGradient>
      <radialGradient id={`${id}-glow`} cx="50%" cy="50%" r="50%">
        <stop offset="0%" stopColor={ACC} stopOpacity="0.35" />
        <stop offset="100%" stopColor={ACC} stopOpacity="0" />
      </radialGradient>
    </defs>
  );
}

/** Great vessels + heart. `ao` draws the arch and descending aorta to the bottom of the frame. */
function Heart({ id, ao = true, pa = true }: { id: string; ao?: boolean; pa?: boolean }) {
  return (
    <g>
      {ao && (
        <path d="M228 120 C226 66 262 42 296 50 C318 56 322 72 322 96 L322 300" fill="none" stroke={ART} strokeOpacity="0.55" strokeWidth="20" strokeLinecap="round" />
      )}
      {pa && <path d="M190 128 C184 92 166 78 140 82" fill="none" stroke={VEN} strokeOpacity="0.5" strokeWidth="15" strokeLinecap="round" />}
      {/* SVC / IVC into the right atrium */}
      <path d="M168 60 L168 128" stroke={VEN} strokeOpacity="0.35" strokeWidth="14" strokeLinecap="round" />
      <path d="M160 215 L160 300" stroke={VEN} strokeOpacity="0.35" strokeWidth="16" strokeLinecap="round" />
      <path
        d="M206 104 C176 88 128 100 124 148 C120 198 168 240 216 268 C258 242 300 204 298 154 C296 112 254 92 226 108 Z"
        fill={`url(#${id}-myo)`}
        stroke="#fca5a5"
        strokeOpacity="0.35"
        strokeWidth="1.5"
      />
      {/* chambers */}
      <ellipse cx="178" cy="176" rx="26" ry="44" transform="rotate(14 178 176)" fill={VEN} fillOpacity="0.28" />
      <ellipse cx="248" cy="182" rx="30" ry="54" transform="rotate(-18 248 182)" fill={ART} fillOpacity="0.3" />
      <path d="M236 108 C246 100 262 104 266 118" fill="none" stroke={ART} strokeOpacity="0.45" strokeWidth="10" strokeLinecap="round" />
    </g>
  );
}

function Label({ x, y, children, anchor = "start" }: { x: number; y: number; children: string; anchor?: "start" | "middle" | "end" }) {
  return (
    <text x={x} y={y} textAnchor={anchor} className="fill-white/60" style={{ font: "500 10px ui-sans-serif, system-ui", letterSpacing: "0.04em" }}>
      {children}
    </text>
  );
}

/** Centrifugal pump head seen from above, impeller spinning. */
function PumpHead({ id, cx, cy, r = 26 }: { id: string; cx: number; cy: number; r?: number }) {
  return (
    <g>
      <circle cx={cx} cy={cy} r={r + 16} fill={`url(#${id}-glow)`} />
      <circle cx={cx} cy={cy} r={r} fill="#0f172a" stroke={`url(#${id}-metal)`} strokeWidth="4" />
      <g className="motion-safe:animate-[spin_1.6s_linear_infinite]" style={{ transformOrigin: `${cx}px ${cy}px` }}>
        {[0, 60, 120, 180, 240, 300].map((a) => (
          <path key={a} d={`M${cx} ${cy} q ${r * 0.35} ${-r * 0.25} ${r * 0.72} ${-r * 0.1}`} stroke={ACC} strokeWidth="2.5" fill="none" strokeLinecap="round" transform={`rotate(${a} ${cx} ${cy})`} />
        ))}
      </g>
      <circle cx={cx} cy={cy} r={r * 0.18} fill={DEV} />
    </g>
  );
}

function Flow({ d, color }: { d: string; color: string }) {
  return (
    <>
      <path d={d} fill="none" stroke={color} strokeWidth="7" strokeLinecap="round" strokeLinejoin="round" strokeOpacity="0.9" />
      <path d={d} fill="none" stroke="#fff" strokeOpacity="0.55" strokeWidth="2" strokeLinecap="round" className="flow-dash" />
    </>
  );
}

export function EcmoArt() {
  const id = "ecmo";
  return (
    <svg viewBox="0 0 400 300" className="h-full w-full" role="img" aria-label="Illustration of a VA-ECMO circuit: drainage from the venous system, centrifugal pump, membrane oxygenator and arterial return">
      <Defs id={id} />
      <g transform="translate(-90 0)">
        <Heart id={id} pa={false} />
      </g>
      {/* drainage: IVC -> pump */}
      <Flow d="M70 294 C70 268 120 262 190 262 L256 262" color={VEN} />
      {/* pump -> oxygenator */}
      <Flow d="M296 246 C316 240 334 232 338 214" color={VEN} />
      {/* oxygenator -> arterial return into the descending aorta (femoral) */}
      <Flow d="M358 118 C358 70 300 68 290 112 C282 156 268 218 234 240" color={ART} />
      <PumpHead id={id} cx={282} cy={262} />
      {/* oxygenator */}
      <g>
        <rect x="330" y="118" width="56" height="96" rx="12" fill="#0f172a" stroke={`url(#${id}-metal)`} strokeWidth="3" />
        {Array.from({ length: 9 }, (_, i) => (
          <line key={i} x1="338" x2="378" y1={130 + i * 9} y2={130 + i * 9} stroke={i < 4 ? ART : VEN} strokeOpacity={0.35 + 0.05 * i} strokeWidth="3" strokeLinecap="round" />
        ))}
        <path d="M386 140 L398 140" stroke="#a7f3d0" strokeWidth="3" strokeLinecap="round" />
      </g>
      <Label x={398} y={236} anchor="end">oxygenator</Label>
      <Label x={282} y={226} anchor="middle">pump</Label>
      <Label x={104} y={290}>drainage</Label>
      <Label x={236} y={208} anchor="end">return</Label>
    </svg>
  );
}

export function ImpellaArt() {
  const id = "imp";
  return (
    <svg viewBox="0 0 400 300" className="h-full w-full" role="img" aria-label="Illustration of a microaxial pump across the aortic valve, inlet in the left ventricle and outlet in the ascending aorta">
      <Defs id={id} />
      <Heart id={id} />
      {/* catheter from the femoral artery up the descending aorta, round the arch */}
      <path d="M322 300 L322 96 C322 70 300 56 276 56 C246 58 232 80 230 108" fill="none" stroke={DEV} strokeOpacity="0.8" strokeWidth="3" />
      {/* motor + cannula crossing the aortic valve */}
      <rect x="225" y="84" width="11" height="26" rx="4" fill={`url(#${id}-metal)`} transform="rotate(-8 230 97)" />
      <path d="M231 110 L246 196" stroke={ACC} strokeWidth="8" strokeLinecap="round" />
      <path d="M231 110 L246 196" stroke="#0f172a" strokeOpacity="0.4" strokeWidth="2" strokeDasharray="2 6" />
      {/* pigtail */}
      <path d="M246 196 C248 212 262 214 262 204 C262 196 252 196 252 203" fill="none" stroke={DEV} strokeWidth="2.5" strokeLinecap="round" />
      {/* flow arrows: in at the inlet (LV), out at the outlet (aorta) */}
      <path d="M266 184 L252 188" stroke={ART} strokeWidth="2.5" markerEnd={`url(#${id}-arrow)`} />
      <path d="M226 118 C214 106 210 92 214 78" fill="none" stroke={ART} strokeWidth="2.5" className="flow-dash" />
      <defs>
        <marker id={`${id}-arrow`} viewBox="0 0 8 8" refX="6" refY="4" markerWidth="6" markerHeight="6" orient="auto">
          <path d="M0 0 L8 4 L0 8 Z" fill={ART} />
        </marker>
      </defs>
      <circle cx="244" cy="184" r="16" fill={`url(#${id}-glow)`} />
      <Label x={276} y={190}>inlet (LV)</Label>
      <Label x={262} y={24} anchor="middle">outlet (aorta)</Label>
      <Label x={314} y={292} anchor="end">femoral access</Label>
    </svg>
  );
}

export function IabpArt() {
  const id = "iabp";
  return (
    <svg viewBox="0 0 400 300" className="h-full w-full" role="img" aria-label="Illustration of an intra-aortic balloon in the descending thoracic aorta with a diastolic augmentation waveform">
      <Defs id={id} />
      <g transform="translate(-40 0)">
        <Heart id={id} />
        <path d="M322 300 L322 92" stroke={DEV} strokeOpacity="0.8" strokeWidth="3" />
        {/* balloon, breathing with the cardiac cycle */}
        <g className="balloon-pulse" style={{ transformOrigin: "322px 165px" }}>
          <rect x="313" y="104" width="18" height="122" rx="9" fill={ACC} fillOpacity="0.35" stroke={ACC} strokeWidth="2" />
          <line x1="322" x2="322" y1="108" y2="222" stroke="#fff" strokeOpacity="0.5" strokeWidth="1" />
        </g>
        <circle cx="322" cy="96" r="3" fill={DEV} />
      </g>
      <Label x={296} y={120}>balloon</Label>
      {/* augmented arterial waveform inset */}
      <g transform="translate(316 196)">
        <rect x="-4" y="-14" width="86" height="70" rx="10" fill="#0b0d10" stroke="#ffffff" strokeOpacity="0.12" />
        <path d="M2 44 L10 44 L16 14 L24 24 L28 22 L32 4 L44 36 L50 44 L58 44 L64 14 L72 24 L76 22" fill="none" stroke={ART} strokeWidth="2" strokeLinejoin="round" />
        <circle cx="32" cy="4" r="3" fill={ACC} />
        <Label x={39} y={-2} anchor="middle">augmentation</Label>
      </g>
      <Label x={290} y={292} anchor="end">femoral access</Label>
    </svg>
  );
}

export function TemporaryVadArt() {
  const id = "tvad";
  return (
    <svg viewBox="0 0 400 300" className="h-full w-full" role="img" aria-label="Illustration of a temporary centrifugal VAD: inflow from the left atrium, extracorporeal pump, outflow to the aorta">
      <Defs id={id} />
      <g transform="translate(-50 0)">
        <Heart id={id} ao={false} />
        <path d="M228 120 C226 70 250 52 280 56" fill="none" stroke={ART} strokeOpacity="0.55" strokeWidth="20" strokeLinecap="round" />
      </g>
      {/* inflow: left atrium -> pump */}
      <Flow d="M214 112 C250 100 280 130 300 170 C312 196 314 220 318 232" color={ART} />
      {/* outflow: pump -> ascending aorta */}
      <Flow d="M350 232 C376 180 372 90 330 62 C292 40 252 46 228 62" color={ART} />
      <PumpHead id={id} cx={334} cy={250} r={28} />
      <Label x={334} y={296} anchor="middle">centrifugal pump</Label>
      <Label x={196} y={100} anchor="end">inflow (LA)</Label>
      <Label x={210} y={44} anchor="middle">outflow (aorta)</Label>
      <Label x={20} y={30}>LVAD, RVAD or BiVAD</Label>
    </svg>
  );
}

export function DurableLvadArt() {
  const id = "dlvad";
  return (
    <svg viewBox="0 0 400 300" className="h-full w-full" role="img" aria-label="Illustration of a durable centrifugal LVAD at the LV apex with an outflow graft to the ascending aorta and a driveline to the controller">
      <Defs id={id} />
      <g transform="translate(-40 0)">
        <Heart id={id} ao={false} />
        <path d="M228 120 C226 70 250 52 280 56" fill="none" stroke={ART} strokeOpacity="0.55" strokeWidth="20" strokeLinecap="round" />
        {/* outflow graft (corrugated) from the pump to the ascending aorta */}
        <path d="M290 246 C330 226 330 120 300 84 C284 66 258 60 236 70" fill="none" stroke="#cbd5e1" strokeWidth="9" strokeLinecap="round" />
        <path d="M290 246 C330 226 330 120 300 84 C284 66 258 60 236 70" fill="none" stroke="#64748b" strokeWidth="9" strokeDasharray="1.5 3.5" />
        <path d="M290 246 C330 226 330 120 300 84 C284 66 258 60 236 70" fill="none" stroke={ART} strokeOpacity="0.8" strokeWidth="2" className="flow-dash" />
        {/* pump at the apex */}
        <circle cx="268" cy="250" r="34" fill={`url(#${id}-glow)`} />
        <circle cx="268" cy="250" r="20" fill={`url(#${id}-metal)`} stroke="#475569" strokeWidth="2" />
        <circle cx="268" cy="250" r="11" fill="#0f172a" />
        <g className="motion-safe:animate-[spin_1.2s_linear_infinite]" style={{ transformOrigin: "268px 250px" }}>
          <path d="M268 241 L268 259 M259 250 L277 250" stroke={ACC} strokeWidth="2" strokeLinecap="round" />
        </g>
        {/* driveline to controller and batteries */}
        <path d="M282 266 C300 292 340 286 356 270" fill="none" stroke="#94a3b8" strokeWidth="3" />
      </g>
      <g transform="translate(316 238)">
        <rect x="0" y="0" width="44" height="30" rx="7" fill="#1e293b" stroke="#94a3b8" strokeWidth="1.5" />
        <circle cx="12" cy="15" r="4" fill="#22c55e" />
        <rect x="22" y="9" width="16" height="12" rx="2" fill="#0f172a" />
        <rect x="50" y="2" width="20" height="26" rx="4" fill="#334155" stroke="#94a3b8" strokeWidth="1" />
        <rect x="-26" y="2" width="20" height="26" rx="4" fill="#334155" stroke="#94a3b8" strokeWidth="1" />
      </g>
      <Label x={196} y={292} anchor="middle">pump at the LV apex</Label>
      <Label x={346} y={228} anchor="middle">controller</Label>
      <Label x={300} y={64}>outflow graft</Label>
    </svg>
  );
}
